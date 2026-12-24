"""When may we say that no known change caused it? These reset the Mini FedEx data and need the sandbox."""
import random
from datetime import timedelta

import pytest

from faultline.engine.suspects import could_alter
from faultline.engine.verdict import decide_verdict
from faultline.formats import ReplayOutcome
from injector import faults
from mini_fedex import pipeline, settings
from test_step3 import change, saved_copy
from test_step4 import EXPLAINED, STILL_BAD, investigate_and_check, load, supports

MIDNIGHT = settings.day_start(settings.TODAY)


def log_change(layer: str, target: str, summary: str) -> None:
    with settings.connect() as conn:
        faults._log(conn, "CHG-001", layer, target, summary, MIDNIGHT)


def text_of(run) -> str:
    return "\n".join(claim.text for claim in run.verdict.causal_chain)


@pytest.mark.parametrize("seed", [1, 5])
def test_storm_is_a_real_delay_with_reasons(seed, tmp_path):
    load("hub_storm", seed)
    run = investigate_and_check(tmp_path)
    assert (run.verdict.verdict, run.verdict.finding) == ("NOT_CAUSED_BY_KNOWN_CHANGE", "real delay")
    text = text_of(run)
    assert f"The sandbox gives {run.detection.actual} and the live number is {run.detection.actual}" in text
    assert "These 5 changes were not tested" in text and "The problem appears without them" in text
    assert "No untested change can alter the source data or the calculation" in text
    assert "also left their hub later than usual" in text
    inventory = next(e.evidence_id for e in run.evidence if "FROM components" in e.request)
    assert any(inventory in claim.evidence_ids for claim in run.verdict.causal_chain)


@pytest.fixture(scope="module")
def storm():
    load("hub_storm")


@pytest.mark.parametrize("layer, target, summary", [
    ("source", "raw_scans", "New scanner supplier"),                    # a source table
    ("infra", "platform database", "Moved to faster disks"),            # listed as able to alter the source tables
    ("config", "label printer", "Harmless text change, no effect"),     # not listed. The summary must not count
    ("code", "scan gateway", "Comment fixed"),                          # not listed, and dropped as a suspect
])
def test_storm_with_a_change_that_is_not_ruled_out(layer, target, summary, storm, tmp_path):
    with saved_copy("change_log"):
        log_change(layer, target, summary)
        run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
    assert run.verdict.finding is None and run.verdict.cause_ids == []
    late = next(c.text for c in run.checks if c.result == "supports" and c.suspect_id is None)
    assert f"{late}, but 1 change to {target} was not ruled out" in text_of(run)      # still says what was found
    assert [text for text in run.verdict.missing if "Not ruled out" in text and "CHG-001" in text]


def test_no_inventory_means_no_clear_answer(storm, tmp_path):
    with saved_copy("components"):
        change("TRUNCATE components")
        run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and len(run.replay.not_ruled_out) == 6


def test_drop_that_no_journey_check_explains(tmp_path):
    """Only the last scan is late, so the hub, the clock and the order all look fine."""
    load(None)
    change("UPDATE raw_scans r SET event_at = event_at + interval '3 hours', "
           "received_at = received_at + interval '3 hours' FROM shipments s WHERE s.tracking_no = r.tracking_no "
           f"AND s.promise_date = '{settings.TODAY}' AND r.station_code = 'S03' AND r.event_type = 'DELIVERED'", rerun=True)
    run = investigate_and_check(tmp_path)
    assert run.detection.status == "incident" and run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
    assert any("Checked: future scan, scan order, hub departure" in text for text in run.verdict.missing)
    assert "This does not explain it: 0 of" in text_of(run)


def test_changes_that_moved_the_number_are_named(tmp_path):
    """The station merge breaks the number on the day of a storm. Undoing it helps, but the storm remains."""
    load("station_merge")
    with settings.connect() as conn:
        faults.hub_storm(conn, None, random.Random(1))
        pipeline.run(conn)
    run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.verdict.cause_ids == []
    pair = [s.suspect_id for s in run.suspects if s.replayable]
    assert [m.suspect_ids for m in run.replay.moved] == [[pair[0]], [pair[1]], pair]
    for item in run.replay.moved:
        assert item.before == run.detection.actual and item.after - item.before > 2
        assert (f"moved on_time_pct by {item.after - item.before:+.1f} points, from {item.before} to {item.after}, "
                "but did not fix it") in text_of(run)
    assert "not the full cause" in text_of(run) and "also left their hub later than usual, but" in text_of(run)
    assert not any(s.status in ("cause", "cleared") for s in run.suspects)


# --- The rules, without a database ---

@pytest.mark.parametrize("extra, checks, expected", [
    ({}, EXPLAINED, "NOT_CAUSED_BY_KNOWN_CHANGE"),
    ({}, [], "INSUFFICIENT_EVIDENCE"),
    ({"not_ruled_out": ["A"]}, EXPLAINED, "INSUFFICIENT_EVIDENCE"),
    ({"undone_matches_live": False}, EXPLAINED, "INSUFFICIENT_EVIDENCE"),
    ({"not_ruled_out": ["A"]}, supports("A", "timing", "audit"), "INSUFFICIENT_EVIDENCE"),      # not SUPPORTED
    ({"no_live_number": True}, supports("A", "timing", "audit"), "SUPPORTED"),                  # there was no number
])
def test_all_three_conditions_are_needed(extra, checks, expected):
    assert decide_verdict(ReplayOutcome(**STILL_BAD | extra), checks)[0] == expected


@pytest.mark.parametrize("target, ran, expected", [
    ("orders", None, True), ("orders.price", None, True), ("totals", None, True), ("totals", False, False),
    ("chart", None, False), ("runner", None, False), ("server", None, True), ("nobody knows", None, True),
    ("report", None, False), ("odd", None, True)])
def test_could_alter_uses_the_target_and_the_lineage(target, ran, expected):
    listed = {"runner": ["totals"], "server": ["orders", "totals"], "chart": [], "odd": ["a table we do not know"]}
    change_row = {"target": target, "ran": ran, "summary": "harmless"}
    assert could_alter(change_row, {"orders"}, {"totals"}, {"report"}, listed)[0] is expected
