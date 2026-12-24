"""Step 3 is done when these pass. They reset the Mini FedEx data and need the sandbox."""
import json
from contextlib import contextmanager
from datetime import date

import pytest

from faultline.connectors.base import Undo
from faultline.connectors.mini_fedex import READER_URL, MiniFedexConnector
from faultline.engine import replay as replay_module
from faultline.engine.detect import same_weekdays
from faultline.engine.evidence import EvidenceLog
from faultline.engine.replay import replay
from faultline.formats import Detection, Suspect
from faultline.investigate import investigate
from faultline.sandbox import Sandbox, SandboxError, pipeline_with
from faultline.security.masking import mask
from injector import faults
from mini_fedex import generate, pipeline, settings
from test_step2 import METRIC, check_evidence

RAW = ["stations", "station_alias", "delivery_promise", "shipments", "raw_scans", "deployed_models",
       "change_log", "job_runs", "stg_scans", "int_journey", "fct_on_time", "on_time_daily"]


def load(fault: str, seed: int = 1) -> None:
    with settings.connect() as conn:
        generate.generate(conn)
        pipeline.deploy_all(conn)
        faults.inject(conn, fault, seed)
        pipeline.run(conn)


def change(*statements: str, rerun: bool = False) -> None:
    with settings.connect() as conn:
        for statement in statements:
            conn.execute(statement)
        if rerun:
            pipeline.run(conn)


def run_it(folder, **options):
    with MiniFedexConnector(READER_URL) as connector:
        return investigate(connector, METRIC, folder, **options)


def refs(run) -> list[str]:
    """The platform's own IDs of the changes we blamed."""
    return sorted(s.change_ref for s in run.suspects if s.suspect_id in run.replay.cause_ids)


def answer() -> list[str]:
    return json.loads((faults.ANSWERS / "latest.json").read_text(encoding="utf-8"))["causes"]


def fingerprint() -> list:
    with settings.connect() as conn:
        return [conn.execute(f"SELECT count(*), sum(hashtextextended(t::text, 0)) FROM {name} t").fetchone()
                for name in RAW]


# --- The real incident ---

@pytest.fixture(scope="module")
def merged():
    """Load the incident once. Tests that change it put it back."""
    load("station_merge", seed=1)
    return answer()


@contextmanager
def saved_copy(table: str):
    """Put a small table back afterwards."""
    change(f"CREATE TABLE keep_{table} AS TABLE {table}")
    try:
        yield
    finally:
        change(f"TRUNCATE {table}", f"INSERT INTO {table} SELECT * FROM keep_{table}", f"DROP TABLE keep_{table}")


def test_finds_both_causes_and_changes_nothing(merged, tmp_path):
    before = fingerprint()
    run = run_it(tmp_path)
    assert fingerprint() == before
    assert refs(run) == merged and len(merged) == 2
    assert run.replay.reproduced_live and run.replay.confirmed_both_ways
    assert run.replay.still_bad_with_all_undone is False
    assert run.replay.missing == []
    assert run.verdict.verdict == "PROVEN"
    assert {s.status for s in run.suspects} == {"cause", "cleared", "dropped"}
    # Both ways, read from the runs themselves.
    bad = {frozenset(r.changes_on): r.is_bad for r in run.replay.runs}
    causes = frozenset(run.replay.cause_ids)
    assert bad[causes] is True and bad[frozenset()] is False
    assert all(bad[causes - {c}] is False for c in causes)
    check_evidence(tmp_path / f"{run.incident_id}.json")


def test_unlogged_sql_change_is_still_found(merged, tmp_path):
    with saved_copy("change_log"):
        change("DELETE FROM change_log WHERE layer = 'code' AND target = 'fct_on_time'")
        run = run_it(tmp_path)
    assert run.replay.confirmed_both_ways
    assert refs(run)[1] == "unlogged fct_on_time v2" and refs(run)[0] in merged


def test_missing_old_version_blames_nobody(merged, tmp_path):
    with saved_copy("deployed_models"):
        change("DELETE FROM deployed_models WHERE model = 'fct_on_time' AND version = 1")
        run = run_it(tmp_path)
    # Undoing only the merge does fix the number, but half of the cause would be hidden.
    assert run.replay.still_bad_with_all_undone is False
    assert run.replay.cause_ids == [] and not run.replay.confirmed_both_ways
    assert any("no longer stored" in text for text in run.replay.missing)
    assert not any(s.status in ("cause", "cleared") for s in run.suspects)


def test_stops_when_the_sandbox_cannot_match_live(merged, tmp_path):
    with saved_copy("on_time_daily"):
        change(f"UPDATE on_time_daily SET on_time_pct = 80 WHERE promise_date = '{settings.TODAY}'")
        run = run_it(tmp_path)
    assert not run.replay.reproduced_live
    assert run.replay.cause_ids == [] and len(run.replay.runs) == 1
    assert "cannot be trusted" in run.replay.missing[0]


def test_sandbox_down_is_reported(merged, tmp_path):
    run = run_it(tmp_path, sandbox_url="postgresql://sandbox:sandbox@127.0.0.1:1/sandbox")
    assert not run.replay.ran and run.replay.cause_ids == []
    assert "Cannot reach the sandbox" in run.replay.missing[0]


def test_secrets_are_not_saved(merged, tmp_path):
    with saved_copy("change_log"):
        change("UPDATE change_log SET summary = 'Rotated, password=Hunter2! ask jo.doe@example.com or +1 901-555-0134' "
               "WHERE layer = 'permission'")
        run = run_it(tmp_path)
    text = (tmp_path / f"{run.incident_id}.json").read_text(encoding="utf-8")
    assert "[SECRET]" in text and "[EMAIL]" in text and "[PHONE]" in text
    for secret in ("Hunter2", "jo.doe", "555-0134"):
        assert secret not in text


def test_no_real_tracking_number_reaches_the_sandbox(merged):
    days = same_weekdays(settings.TODAY) + [settings.TODAY]
    with MiniFedexConnector(READER_URL) as connector, Sandbox() as sandbox:
        fact = sandbox.load(connector, ["shipments", "raw_scans"], days)
        assert {r["table"]: r["rows"] for r in fact.result} == {"shipments": 18000, "raw_scans": 54000}
        for table in ("shipments", "raw_scans"):
            total, fake, different = sandbox.conn.execute(
                f"SELECT count(*), count(*) FILTER (WHERE tracking_no ~ '^P[0-9a-f]{{32}}$'), "
                f"count(DISTINCT tracking_no) FROM {sandbox.inputs}.{table}").fetchone()
            assert total == fake and different == 18000


def test_same_incident_with_another_code(merged, tmp_path):
    swap = ["UPDATE stations SET station_code = '{1}' WHERE station_code = '{0}'",
            "UPDATE station_alias SET new_code = '{1}' WHERE new_code = '{0}'",
            "UPDATE raw_scans SET station_code = '{1}' WHERE station_code = '{0}'",
            "UPDATE change_log SET after_ref = '{1}' WHERE after_ref = '{0}'"]
    change(*(s.format("S70", "Q12") for s in swap), rerun=True)
    try:
        run = run_it(tmp_path)
    finally:
        change(*(s.format("Q12", "S70") for s in swap), rerun=True)
    assert refs(run) == merged and run.replay.confirmed_both_ways and run.verdict.verdict == "PROVEN"


def test_another_seed(tmp_path):
    load("station_merge", seed=17)
    run = run_it(tmp_path)
    assert refs(run) == answer() and run.replay.confirmed_both_ways and run.verdict.verdict == "PROVEN"


def test_real_delay_is_not_blamed_on_a_change(tmp_path):
    """One hub leaves 90 minutes late on the day of a harmless merge."""
    load("merge_only")
    change("UPDATE raw_scans r SET event_at = event_at + interval '90 minutes', "
           "received_at = received_at + interval '90 minutes' FROM shipments s "
           f"WHERE s.tracking_no = r.tracking_no AND s.promise_date = '{settings.TODAY}' AND s.origin_hub = 'MEM'",
           rerun=True)
    run = run_it(tmp_path)
    assert run.detection.status == "incident"
    assert [(s.field, s.value) for s in run.location.shared_by_affected] == [("origin_hub", "MEM")]
    assert run.replay.reproduced_live and run.replay.still_bad_with_all_undone
    assert run.replay.cause_ids == []
    assert not any(s.status == "cause" for s in run.suspects)
    assert (run.verdict.verdict, run.verdict.finding) == ("NOT_CAUSED_BY_KNOWN_CHANGE", "real delay")


# --- The search alone, with a pretend pipeline ---

DAY = date(2030, 1, 8)


def search(tmp_path, count, broken_by, fails=lambda on: False):
    """broken_by lists the sets that each break the number."""
    calls = []

    def run(on):
        calls.append(frozenset(on))
        if fails(on):
            raise SandboxError("failed")
        bad = any(needed <= on for needed in broken_by)
        return dict.fromkeys(same_weekdays(DAY), 96.0) | {DAY: 80.0 if bad else 96.0}

    suspects = [Suspect(suspect_id=f"C{n}", change_ref=f"r{n}", summary="", layer="code", target="t",
                        effective_at="2030-01-08T00:00:00Z", feeds_metric=True, replayable=True,
                        evidence_ids=["EV-0001"]) for n in range(count)]
    detection = Detection(status="incident", metric="m", day=DAY, actual=80.0, expected=96.0, change=-16.0,
                          evidence_ids=["EV-0001"])
    outcome = replay(suspects, run, detection, EvidenceLog(tmp_path))
    assert len(calls) == len(set(calls)) == len(outcome.runs)       # no set is run twice
    return outcome, suspects


@pytest.mark.parametrize("cause", [{"C3"}, {"C0", "C7"}, {"C1", "C4", "C6"}])
def test_search_finds_the_exact_set(cause, tmp_path):
    outcome, suspects = search(tmp_path, 8, [cause])
    assert set(outcome.cause_ids) == cause and outcome.confirmed_both_ways
    assert {s.suspect_id for s in suspects if s.status == "cause"} == cause
    assert {s.suspect_id for s in suspects if s.status == "cleared"} == {f"C{n}" for n in range(8)} - cause


def test_two_separate_causes_are_both_reported_but_not_confirmed(tmp_path):
    outcome, _ = search(tmp_path, 6, [{"C1"}, {"C2", "C5"}])
    assert set(outcome.cause_ids) == {"C1", "C2", "C5"}
    assert not outcome.confirmed_both_ways and outcome.missing


def test_still_bad_with_everything_undone(tmp_path):
    outcome, suspects = search(tmp_path, 4, [set()])
    assert outcome.still_bad_with_all_undone and outcome.cause_ids == [] and len(outcome.runs) == 2
    assert all(s.status == "open" for s in suspects)


def test_a_failed_run_is_never_proof(tmp_path):
    outcome, _ = search(tmp_path, 2, [{"C0", "C1"}], fails=lambda on: on == {"C0"})
    assert not outcome.confirmed_both_ways
    assert [r.is_bad for r in outcome.runs if r.changes_on == ["C0"]] == [None]


def test_run_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(replay_module, "MAX_RUNS", 5)
    outcome, _ = search(tmp_path, 8, [{"C0", "C7"}])
    assert len(outcome.runs) == 5 and outcome.cause_ids == []
    assert any("Stopped after 5" in text for text in outcome.missing)
    assert replay_module.MAX_SECONDS == 600


def test_newest_edit_of_a_step_wins():
    undos = {"A": Undo("", "step", "v1", 2), "B": Undo("", "step", "v2", 3)}
    pick = lambda on: pipeline_with(["step"], {"step": "v3"}, undos, on)[0][0][1]
    assert [pick(on) for on in ({"A", "B"}, {"A"}, set(), {"B"})] == ["v3", "v2", "v1", "v3"]


def test_mask_keeps_ordinary_text():
    for text in ("2027-01-12T01:10:00+00:00", "Service account key rotated", "20270112-S70", "2027-01-12, 96.4"):
        assert mask(text) == text
    assert mask("postgresql://me:pw@host/db") == "[SECRET]"
