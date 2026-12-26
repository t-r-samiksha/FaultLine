"""Phase 6: the second platform. Builds Demo Courier once for each seed and gives every test its own copy.

They need Demo Courier's database and the sandbox. At the end Demo Courier is healthy again."""
import inspect
import json
from datetime import timedelta

import psycopg
import pytest

from demo_courier import generate, pipeline, settings
from faultline.api import worker as worker_module
from faultline.api.app import create_app
from demo_connectors.demo_courier import DemoCourierConnector
from faultline.connectors.base import NotAvailable, PlatformBusy, PlatformError, PlatformUnavailable
from faultline.investigate import investigate
from faultline.investigate import main as investigate_command
from injector import demo_courier_faults as faults
from test_api import Api
from test_step2 import check_evidence

READER = "postgresql://faultline_reader:reader@127.0.0.1:5436/"
OWNER = settings.OWNER_URL.rsplit("/", 1)[0] + "/"
COPY = "faultline_test_copy"
METRIC = "first_visit_pct"


@pytest.fixture(scope="module", params=[1, 2])
def seed(request):
    """Eight weeks of history made with this seed, with today loaded but not run."""
    with settings.connect() as conn:
        generate.generate(conn, request.param)
    yield request.param
    if request.param != 1:
        with settings.connect() as conn:
            generate.generate(conn)
            pipeline.run(conn)


class Copy:
    """A copy of the whole platform, which a test may break."""
    url = READER + COPY

    def open(self):
        return psycopg.connect(OWNER + COPY, options="-c search_path=courier")

    def break_it(self, fault: str | None, seed: int) -> dict:
        with self.open() as conn:
            if fault:
                faults.inject(conn, fault, seed)
            pipeline.run(conn)
        return json.loads(faults.ANSWER.read_text(encoding="utf-8")) if fault else {"causes": [], "verdict": None}

    def change(self, *statements: str) -> None:
        with self.open() as conn:
            for statement in statements:
                conn.execute(statement)

    def contents(self) -> dict:
        with self.open() as conn:
            names = [n for n, in conn.execute("SELECT relname FROM pg_class WHERE relkind = 'r' "
                                              "AND relnamespace = 'courier'::regnamespace ORDER BY 1")]
            return {n: conn.execute(f'SELECT count(*), sum(hashtextextended(t::text, 0)) FROM "{n}" t').fetchone() for n in names}


@pytest.fixture
def copy(seed, tmp_path, monkeypatch):
    monkeypatch.setattr(faults, "ANSWER", tmp_path / "answer.json")
    with psycopg.connect(OWNER + "postgres", autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {COPY} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {COPY} TEMPLATE courier")
        yield Copy()
        conn.execute(f"DROP DATABASE {COPY} WITH (FORCE)")


def look(copy, folder, **options):
    with DemoCourierConnector(copy.url) as connector:
        run = investigate(connector, METRIC, folder, **options)
    check_evidence(folder / f"{run.incident_id}.json")
    return run


def blamed(run) -> list[str]:
    return sorted(s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids)


@pytest.mark.parametrize("fault", [None, *sorted(faults.FAULTS)])
def test_every_fault(copy, seed, tmp_path, fault):
    truth = copy.break_it(fault, seed)
    before = copy.contents()
    run = look(copy, tmp_path / "runs")
    assert copy.contents() == before and len(before) > 10
    assert run.platform == "demo_courier"
    if not truth["causes"]:
        assert run.detection.status == "normal" and run.verdict is None
        return
    assert run.verdict.verdict == "PROVEN" and blamed(run) == truth["causes"]
    assert run.replay.confirmed_both_ways and run.impact.available
    assert sum(group.records for group in run.impact.groups) == run.impact.due == settings.PARCELS_PER_DAY
    assert bool(run.detection.changed_days) == truth["past_days_shifted"]
    assert (len(run.impact.past_days) > 50) == truth["past_days_shifted"]


def test_refuses_a_login_that_can_write(copy):
    with pytest.raises(PlatformError, match="can write"):
        DemoCourierConnector(OWNER + COPY)


def test_changes_that_nobody_logged_are_found(copy, seed, tmp_path):
    truth = copy.break_it("double_tap", seed)
    copy.change(f"DELETE FROM releases WHERE release_no IN ('{truth['causes'][0]}', '{truth['causes'][1]}')")
    run = look(copy, tmp_path / "runs")
    assert run.verdict.verdict == "PROVEN"
    names = blamed(run)
    assert len(names) == 2 and all(name.startswith("unlogged ") for name in names)


def test_a_change_we_cannot_undo_is_never_proven(copy, seed, tmp_path):
    """The access of the pipeline's own account is taken away, and a release says so."""
    at = settings.midnight(settings.TODAY) + timedelta(hours=1)
    copy.change("REVOKE SELECT ON rule_history FROM courier_job",
                f"INSERT INTO releases VALUES ('REL-1', 'access', 'rule_history', 'Access review of courier_job', 'read', 'none', '{at}')")
    copy.break_it(None, seed)
    run = look(copy, tmp_path / "runs")
    assert run.detection.actual is None and "permission denied for table rule_history" in run.detection.jobs
    assert {check.kind for check in run.checks if check.result == "supports"} == {"timing", "audit", "comparison"}
    suspect = next(s for s in run.suspects if s.change_ref == "REL-1")
    assert not suspect.replayable and "cannot be undone" in json.dumps(run.model_dump(mode="json"))
    assert run.verdict.verdict == "SUPPORTED" and blamed(run) == ["REL-1"]


def test_an_earlier_build_that_is_gone_is_reported(copy, seed, tmp_path):
    copy.break_it("neighbour_sql", seed)
    copy.change("DELETE FROM sql_library s USING (SELECT step, min(live_from) AS first FROM sql_library GROUP BY 1) f "
                "WHERE s.step = f.step AND s.step = 'visit_results' AND s.live_from = f.first")
    run = look(copy, tmp_path / "runs")
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and "no longer stored" in json.dumps(run.model_dump(mode="json"))


def test_parcel_numbers_are_replaced_or_not_copied(copy, seed):
    copy.break_it(None, seed)
    with DemoCourierConnector(copy.url) as connector:
        columns, rows = connector.copy_table("bookings", [settings.TODAY])
        copied = b"".join(rows).decode()
    assert len(copied.splitlines()) == settings.PARCELS_PER_DAY and "DC2027" not in copied
    copy.change("ALTER TABLE van_taps RENAME COLUMN parcel_ref TO parcel")
    with DemoCourierConnector(copy.url) as connector, pytest.raises(NotAvailable, match="not safe to copy"):
        connector.copy_table("van_taps", [settings.TODAY])


def test_the_watcher_waits_and_notices_new_runs(copy, seed):
    copy.break_it(None, seed)
    first = DemoCourierConnector.newest_run(copy.url)
    assert first.finished and first == DemoCourierConnector.newest_run(copy.url)
    copy.break_it(None, seed)
    assert DemoCourierConnector.newest_run(copy.url).key != first.key
    with copy.open() as conn:
        conn.execute("LOCK TABLE run_log IN ACCESS EXCLUSIVE MODE")
        with pytest.raises(PlatformBusy):
            DemoCourierConnector.newest_run(copy.url)
    with pytest.raises(PlatformUnavailable):
        DemoCourierConnector.newest_run("postgresql://nobody@127.0.0.1:1/none")


def test_the_api_can_watch_this_platform(copy, seed, tmp_path):
    copy.break_it("locker_rule", seed)
    app = create_app(tmp_path / "runs", "token", copy.url, every=0.2, connector=DemoCourierConnector)
    with Api(tmp_path / "runs", app=app) as api:
        row = api.finished(1)[0]
        assert (row["metric"], row["verdict"]) == (METRIC, "PROVEN")
        assert api.get("/health")["platform_name"] == "demo_courier"
        assert api.get(f"/incidents/{row['incident_id']}")["platform"] == "demo_courier"


def test_no_company_is_the_default(monkeypatch, capsys):
    """A missing or unknown connector is refused before anything is read. tests/test_package.py has the other messages."""
    assert all(inspect.signature(made).parameters["connector"].default is inspect.Parameter.empty for made in (create_app, worker_module.Worker))
    monkeypatch.setattr("faultline.investigate.load_env", lambda: None)
    monkeypatch.delenv("FAULTLINE_CONNECTOR", raising=False)
    for words, said in ([], "No connector is set"), (["--connector", "another:Connector"], "There is no module another"):
        monkeypatch.setattr("sys.argv", ["investigate", *words])
        with pytest.raises(SystemExit) as ended:
            investigate_command()
        assert said in str(ended.value)
