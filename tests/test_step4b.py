"""Step 4b is done when these pass. They reset the Mini FedEx data and need the sandbox."""
import random
import re
from datetime import date, timedelta

import pytest

from faultline.connectors.base import NotAvailable
from faultline.connectors.mini_fedex import MiniFedexConnector
from faultline.engine.detect import same_weekdays
from faultline.engine.evidence import EvidenceLog
from faultline.engine.replay import replay
from faultline.engine.verdict import decide_verdict
from faultline.formats import Detection, ReplayOutcome, Suspect
from faultline.sandbox import Sandbox, SandboxError
from injector import faults
from mini_fedex import pipeline, settings
from test_step2 import CODE
from test_step3 import change, saved_copy
from test_step4 import MATCHED, STILL_BAD, blamed, investigate_and_check, load, saved_answer, supports

TODAY = settings.TODAY
EVENING = settings.day_start(TODAY) + timedelta(hours=20)


# --- The four faults ---

@pytest.mark.parametrize("fault, seed", [
    ("wrong_timezone", 1), ("wrong_timezone", 5), ("renamed_column", 1), ("renamed_column", 4),
    ("resent_batch", 1), ("resent_batch", 5), ("new_scan_code", 1), ("new_scan_code", 5)])
def test_fault_is_proven_with_exactly_the_right_causes(fault, seed, tmp_path):
    load(fault, seed)
    truth = saved_answer()
    run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == truth["verdict"] == "PROVEN"
    assert blamed(run) == truth["causes"]
    if fault == "new_scan_code":        # the percentage alone would have missed it
        assert run.detection.metric != "on_time_pct"
        assert [(d.metric, d.status) for d in run.watched] == [("on_time_pct", "normal")]


def test_seeds_give_different_places():
    columns = ["event_at", "event_type", "received_at", "service", "promise_date"]
    stations = [f"S{n:02d}" for n in range(1, 10)]
    pick = lambda seed, options: random.Random(f"place-{seed}").choice(options)
    assert pick(1, columns) != pick(4, columns) and pick(1, stations) != pick(5, stations)


@pytest.mark.parametrize("half", ["resend_only", "newest_only"])
def test_each_half_alone_is_harmless(half, tmp_path):
    load(half, 5)
    run = investigate_and_check(tmp_path)
    assert run.detection.status == "normal" and all(d.status == "normal" for d in run.watched)
    assert run.verdict is None and run.suspects == []


# --- Never blame, and never guess ---

def test_storm_is_never_blamed_on_a_batch(tmp_path):
    """On the same day a batch is sent twice."""
    load("hub_storm", 5)
    with settings.connect() as conn:
        batch, _ = faults.resend_batch(conn, None, random.Random(1))
        pipeline.run(conn)
    run = investigate_and_check(tmp_path)
    assert (run.verdict.verdict, run.verdict.finding) == ("NOT_CAUSED_BY_KNOWN_CHANGE", "real delay")
    status = {s.change_ref: s.status for s in run.suspects}
    assert status[batch] == "open"              # listed and tested, but not to blame


def test_setting_nobody_logged_and_setting_without_its_old_value(tmp_path):
    load("wrong_timezone", 5)
    station = saved_answer()["places"][0]
    with saved_copy("change_log"):
        change("DELETE FROM change_log WHERE target LIKE 'stations.%'")
        run = investigate_and_check(tmp_path)
        assert run.verdict.verdict == "PROVEN" and blamed(run) == [f"unlogged stations.{station}.timezone"]

        with saved_copy("settings_history"):
            change(f"DELETE FROM settings_history WHERE key = '{station}' AND valid_from < '{TODAY}'")
            run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.verdict.cause_ids == []
    assert any(f"old value of stations.{station}.timezone is no longer known" in text for text in run.verdict.missing)


def test_renamed_column_without_its_old_name(tmp_path):
    """Here timing and comparison both point to the change, but the old name is what we would need."""
    load("renamed_column", 6)
    assert saved_answer()["places"] == ["shipments.service"]
    with saved_copy("change_log"):
        change("UPDATE change_log SET before_ref = NULL WHERE layer = 'schema'")
        run = investigate_and_check(tmp_path)
        assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.verdict.cause_ids == []
        assert any("column of shipments is not recorded" in text for text in run.verdict.missing)
        suspect = next(s for s in run.suspects if s.layer == "schema")
        assert len({c.kind for c in run.checks if c.suspect_id == suspect.suspect_id and c.result == "supports"}) == 2

        change("DELETE FROM change_log WHERE layer = 'schema'")     # nobody logged it at all
        run = investigate_and_check(tmp_path)
        assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE"


def test_unknown_code_is_not_guessed(tmp_path):
    """The parcels lack two normal scan types, so the new code could stand for either."""
    load("new_scan_code", 1)
    change("DELETE FROM raw_scans WHERE event_type = 'OUT_FOR_DELIVERY' AND tracking_no IN "
           "(SELECT tracking_no FROM raw_scans WHERE event_type = 'DLV')", rerun=True)
    run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
    assert any("cannot tell which scan type" in text for text in run.verdict.missing)


# --- On healthy data ---

@pytest.fixture(scope="module")
def healthy():
    load(None)


def test_tracking_numbers_stay_hidden_when_their_column_is_renamed(healthy):
    days = same_weekdays(TODAY) + [TODAY]
    change("ALTER TABLE raw_scans RENAME COLUMN tracking_no TO awb")
    try:
        with MiniFedexConnector() as connector, Sandbox() as sandbox:       # nobody logged it: copy nothing
            with pytest.raises(NotAvailable, match="not safe to copy"):
                sandbox.load(connector, ["raw_scans"], days)
        with saved_copy("change_log"):
            with settings.connect() as conn:
                faults._log(conn, "CHG-001", "schema", "raw_scans", "Column renamed", EVENING, "tracking_no", "awb")
            with MiniFedexConnector() as connector, Sandbox() as sandbox:
                sandbox.load(connector, ["shipments", "raw_scans"], days)
                total, fake = sandbox.conn.execute(
                    f"SELECT count(*), count(*) FILTER (WHERE awb ~ '^P[0-9a-f]{{32}}$') "
                    f"FROM {sandbox.inputs}.raw_scans").fetchone()
                assert total == fake == 54000
    finally:
        change("ALTER TABLE raw_scans RENAME COLUMN awb TO tracking_no")


def test_unlogged_promise_change_is_proven(healthy, tmp_path):
    key = "S02/PRIORITY_OVERNIGHT"
    with saved_copy("settings_history"), saved_copy("delivery_promise"):
        with settings.connect() as conn:
            pipeline.change_setting(conn, "delivery_promise", key, "promised_time", "09:00",
                                    settings.day_start(TODAY) + timedelta(hours=5))
            pipeline.run(conn)
        run = investigate_and_check(tmp_path)
    change(rerun=True)
    assert run.verdict.verdict == "PROVEN"
    assert blamed(run) == [f"unlogged delivery_promise.{key}.promised_time"]


def test_changed_column_type_is_proven(healthy, tmp_path):
    with saved_copy("change_log"):
        with settings.connect() as conn:
            conn.execute("ALTER TABLE raw_scans ALTER COLUMN event_at TYPE text USING event_at::text")
            faults._log(conn, "CHG-001", "schema", "raw_scans", "Column type changed", EVENING,
                        "event_at timestamptz", "event_at text")
            pipeline.run(conn)
        try:
            run = investigate_and_check(tmp_path)
        finally:
            change("ALTER TABLE raw_scans ALTER COLUMN event_at TYPE timestamptz USING event_at::timestamptz",
                   rerun=True)
    assert run.verdict.verdict == "PROVEN" and blamed(run) == ["CHG-001"]


def test_quiet_day_is_not_an_incident(healthy, tmp_path):
    """Half the shipments, but all of them are counted. Runs last, because it removes data."""
    change(f"DELETE FROM shipments WHERE promise_date = '{TODAY}' AND right(tracking_no, 1) IN ('1','3','5','7','9')",
           rerun=True)
    run = investigate_and_check(tmp_path)
    assert run.detection.status == "normal" and all(d.status == "normal" for d in run.watched)


# --- Replay rules, without a database ---

DAY = date(2030, 1, 8)
GOOD = dict.fromkeys(same_weekdays(DAY), 96.0) | {DAY: 96.0}
BAD = GOOD | {DAY: 80.0}


def replay_one(tmp_path, run, detection, others=None):
    suspects = [Suspect(suspect_id="A", change_ref="r", summary="", layer="source", target="t",
                        effective_at="2030-01-08T00:00:00Z", feeds_metric=True, replayable=True,
                        evidence_ids=["EV-0001"])]
    return replay(suspects, run, Detection(day=DAY, evidence_ids=["EV-0001"], **detection),
                  EvidenceLog(tmp_path), others)


WRONG = {"status": "incident", "metric": "rate", "actual": 80.0, "expected": 96.0, "change": -16.0}
COUNT = Detection(status="normal", metric="count", day=DAY, actual=96.0, expected=96.0, change=0.0,
                  evidence_ids=["EV-0001"])


@pytest.mark.parametrize("count_after_undo, proven", [(GOOD, True), (BAD, False)])
def test_a_fix_that_loses_records_is_not_a_fix(count_after_undo, proven, tmp_path):
    outcome = replay_one(tmp_path, lambda on: {"rate": BAD, "count": GOOD} if on else
                         {"rate": GOOD, "count": count_after_undo}, WRONG, [COUNT])
    assert outcome.proven is proven


@pytest.mark.parametrize("step, error, proven", [
    ("load", "ERROR: no column x", True), ("load", "ERROR: no column y", False), ("other", "ERROR: no column x", False)])
def test_only_the_same_failure_counts(step, error, proven, tmp_path):
    def run(on):
        if on:
            raise SandboxError("failed", step, error)
        return GOOD
    outcome = replay_one(tmp_path, run, {"status": "incident", "metric": "rate", "actual": None,
                                         "failed_step": "load", "failed_error": "ERROR: no column x"})
    assert outcome.proven is proven


def test_verdict_rules_added_in_this_step():
    both = supports("A", "timing", "comparison")
    assert decide_verdict(ReplayOutcome(), both)[0] == "SUPPORTED"
    assert decide_verdict(ReplayOutcome(lost_old_version=["A"]), both)[0] == "INSUFFICIENT_EVIDENCE"
    # A failed job cannot be a real delay. Something changed that we do not know about.
    assert decide_verdict(ReplayOutcome(**STILL_BAD, no_live_number=True), [])[0] == "INSUFFICIENT_EVIDENCE"
    assert decide_verdict(ReplayOutcome(**MATCHED, cause_ids=["A"], confirmed_both_ways=True, no_live_number=True),
                          [])[0] == "PROVEN"


def test_faultline_does_not_know_the_new_faults():
    words = [r"\bDLV\b", r"\bPOD\b", "DELIVERED_OK", "scanned_at", "scan_type\\b", "ingested_at", "service_type",
             "due_date", r"\bS\d\d\b", "New_York", "Chicago"]
    for file in CODE.rglob("*.py"):
        for word in words:
            assert not re.search(word, file.read_text(encoding="utf-8")), f"{file} contains {word}"
