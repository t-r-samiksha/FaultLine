"""Past days are compared with what was first published. These reset the Mini FedEx data and need the sandbox."""
import psycopg
import pytest

from faultline.connectors.mini_fedex import READER_URL, MiniFedexConnector
from faultline.engine.detect import detect, same_weekdays
from faultline.engine.evidence import EvidenceLog
from faultline.formats import Detection
from faultline.engine.replay import Runner
from injector import faults
from mini_fedex import generate, pipeline, publish, settings
from test_step2 import FakeConnector
from test_step3 import change
from test_step4 import blamed, investigate_and_check, saved_answer

TODAY = settings.TODAY


def load(fault: str | None, seed: int = 1) -> None:
    """The same steps as manage.py break: a published run as of yesterday, the fault, then today's run."""
    with settings.connect() as conn:
        generate.generate(conn, seed)
        pipeline.deploy_all(conn)
        pipeline.run_yesterday(conn)
        if fault:
            faults.inject(conn, fault, seed)
        pipeline.run(conn)


@pytest.mark.parametrize("seed", [1, 5])
def test_sql_that_shifts_every_day_is_proven(seed, tmp_path):
    load("earlier_promise", seed)
    truth, run = saved_answer(), investigate_and_check(tmp_path)
    assert run.verdict.verdict == truth["verdict"] == "PROVEN" and blamed(run) == truth["causes"]
    # Today looks normal beside the rebuilt past days, so only the first published numbers show the drop.
    assert max(d.now for d in run.detection.changed_days) < min(d.first for d in run.detection.changed_days) - 5
    assert run.location.first_bad_step == "fct_on_time" and run.location.shared_by_affected == []
    days = run.impact.past_days
    assert len(days) == settings.HISTORY_DAYS - 1 and all(d.now < d.first for d in days)
    again = {d.day: d for d in days if d.undone is not None}
    assert set(again) == set(same_weekdays(TODAY)) and all(d.undone == d.first for d in again.values())
    assert any("56 of 56 past days" in claim.text for claim in run.verdict.causal_chain)


def test_sql_that_shifts_nothing_is_normal(tmp_path):
    load("same_sum")
    run = investigate_and_check(tmp_path)
    assert run.verdict is None and run.suspects == []
    assert [d.status for d in [run.detection] + run.watched] == ["normal", "normal"]
    assert all(d.past_check.startswith("0 of 56") and d.changed_days == [] for d in [run.detection] + run.watched)


def test_a_fault_of_today_leaves_the_past_alone(tmp_path):
    load("station_merge")
    run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "PROVEN" and blamed(run) == saved_answer()["causes"]
    assert run.detection.changed_days == [] and run.impact.past_days == []
    assert run.impact.past_summary.startswith("0 of 56")


def test_a_setting_rewritten_for_all_time_is_noticed_but_not_blamed_on_anyone(tmp_path):
    """Its history was changed too, so no record shows what happened. The place is still found."""
    load(None)
    change("UPDATE settings_history SET value = '10:30' WHERE key = 'S05/PRIORITY_OVERNIGHT'", rerun=True)
    run = investigate_and_check(tmp_path)
    assert run.detection.status == "incident" and len(run.detection.changed_days) == 56
    assert ("station_code", "S05") in [(s.field, s.value) for s in run.location.shared_by_affected]
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.verdict.cause_ids == []


def test_the_record_and_the_connector_measure_the_same_thing():
    """The platform wrote these measurements itself. If one definition changed, past and present could not be compared."""
    load(None)
    days = same_weekdays(TODAY)
    with MiniFedexConnector(READER_URL) as connector:
        for step in settings.MODEL_ORDER:
            recorded = connector.step_checks(step, days + [TODAY])
            ask, connector._ask = connector._ask, lambda query, params=(): ask(
                query.replace("published_steps", "no_such_table"), params)
            measured = connector.step_checks(step, days + [TODAY])
            connector._ask = ask
            assert recorded[0][0].result and not measured[0][0].result
            for (_, mine), (_, theirs) in zip(measured[1:], recorded[1:], strict=True):
                assert [c.name for c in mine] == [c.name for c in theirs]
                for a, b in zip(mine, theirs):
                    assert a.values == pytest.approx(b.values, abs=0.001), (step, a.name)


def test_published_numbers_cannot_be_rewritten():
    for table in publish.PUBLISHED:
        for command in (f"UPDATE {table} SET run_no = 9", f"DELETE FROM {table}", f"TRUNCATE {table}"):
            with settings.connect() as conn, pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                conn.execute(command)
        with psycopg.connect(READER_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"DELETE FROM platform.{table}")


def test_a_new_run_only_adds_rows_and_a_failed_run_adds_none():
    read = lambda conn: {tuple(r) for r in conn.execute("SELECT run_no, day, on_time_pct FROM published_results")}
    with settings.connect() as conn:
        before = read(conn)
        pipeline.run(conn)
        after = read(conn)
        assert before < after and len(after) - len(before) == settings.HISTORY_DAYS
        pipeline.deploy(conn, "stg_scans", "SELECT no_such_column FROM raw_scans", settings.day_start(TODAY))
        pipeline.run(conn)
        assert read(conn) == after
        conn.rollback()


def test_without_a_record_it_says_the_check_was_not_possible(tmp_path):
    found = detect(FakeConnector([96.0] * 9), EvidenceLog(tmp_path), "x")
    assert found.status == "normal" and found.past == {} and found.past_check.startswith("Not possible")
    with settings.connect() as conn:            # one run only, so nothing earlier exists
        generate.generate(conn)
        pipeline.deploy_all(conn)
        pipeline.run(conn)
    with MiniFedexConnector(READER_URL) as connector:
        assert "only one run" in detect(connector, EvidenceLog(tmp_path), "on_time_pct").past_check


def test_replay_judges_with_the_same_past():
    detection = Detection(status="incident", metric="m", day=TODAY, actual=80, change=-16, evidence_ids=["EV-0001"],
                          past=dict.fromkeys(same_weekdays(TODAY), 96.0))
    history = dict.fromkeys(same_weekdays(TODAY), 80.0) | {TODAY: 80.0}       # every day has shifted
    judge = lambda found: Runner(None, [], found, None, None, []).judge({"m": history})
    assert judge(detection) is True
    assert judge(detection.model_copy(update={"past": {}})) is False
