"""Changes that slept for more than a week, changes that were logged late, and past days that were first published with another number."""
from datetime import timedelta

import psycopg
import pytest

import fleet
from faultline.engine.detect import detect, same_weekdays
from faultline.engine.evidence import EvidenceLog
from fleet import DAYS, MIDNIGHT, READER_URL, STEPS, TODAY, Fleet
from fleet_faults import merge_harbours, no_lookup
from kit import METRIC, FakeConnector, answer_of, blamed, change, load, look, story


def broken_day(*more, days_ago: int = 0) -> None:
    """Both teams' changes, with the new SQL some days ago. more: SQL that runs before the pipeline."""
    with fleet.connect() as conn:
        fleet.build(conn)
        no_lookup(days_ago)(conn, "FC-501", None)
        merge_harbours(conn, "FC-502", None)
        for statement in more:
            conn.execute(statement)
        fleet.run(conn)


def test_a_change_that_slept_for_12_days_is_blamed_with_the_one_that_woke_it(tmp_path):
    broken_day(days_ago=12)
    run = look(tmp_path)
    assert answer_of(run) == ("PROVEN", None) and blamed(run) == ["FC-501", "FC-502"]
    assert "harmless when it was made" in story(run) and "harmful since 12 March 2030" in story(run)
    assert "not in the change log" not in story(run) and run.verdict.missing == []
    assert run.impact.available and {s.change_ref: s.status for s in run.suspects if s.older} == {
        "FC-501": "cause", "unlogged settings.H6.allowed": "cleared"}           # the data always holds this old harmless one


def test_a_sleeping_change_is_found_when_nobody_logged_what_woke_it(tmp_path):
    broken_day("DELETE FROM fleet_ops.change_log WHERE ref = 'FC-502'", days_ago=12)
    run = look(tmp_path)
    assert answer_of(run) == ("PROVEN", None) and blamed(run) == ["FC-501"]
    assert "not in the change log may also have changed" in story(run)


def test_a_cause_that_was_logged_after_the_run_is_still_blamed(tmp_path):
    broken_day("UPDATE fleet_ops.change_log SET effective_at = effective_at + interval '23 hours 40 minutes' WHERE ref = 'FC-502'")
    run = look(tmp_path)
    assert answer_of(run) == ("PROVEN", None) and blamed(run) == ["FC-501", "FC-502"]


def test_harmless_changes_logged_late_or_long_ago_leave_a_correct_proof_as_it_was(tmp_path):
    broken_day()
    before = look(tmp_path)
    late, old = MIDNIGHT + timedelta(hours=23, minutes=40), MIDNIGHT - timedelta(days=10)
    with fleet.connect() as conn:
        fleet.log(conn, "FC-601", "network", "fleet_ops.calls.harbour", "Harbour H2 got a new sign", late, "H2", "H2")
        version = fleet.deploy(conn, "daily", "-- tidier\n" + STEPS["daily"], old)
        fleet.log(conn, "FC-603", "code", "daily", "Added a comment", old, "v1", f"v{version}")
        fleet.log(conn, "FC-604", "infra", "pipeline runner", "More memory", old)
        fleet.run(conn)
    run = look(tmp_path)
    status = {s.change_ref: s.status for s in run.suspects}
    assert run.verdict.verdict == before.verdict.verdict == "PROVEN"
    assert blamed(run) == blamed(before) == ["FC-501", "FC-502"]
    assert (status["FC-601"], status["FC-603"]) == ("cleared", "cleared")
    assert "FC-604" not in status           # it does not touch the number's steps, so it is not tested again


# --- Past days ---

@pytest.mark.parametrize("seed", [1, 6])
def test_sql_that_shifts_every_day_is_proven(seed, tmp_path):
    truth = load("every_day", seed, yesterday=True)
    run = look(tmp_path)
    assert answer_of(run) == ("PROVEN", None) and blamed(run) == truth.causes
    # Today looks normal beside the rebuilt past days, so only the first published numbers show the drop.
    assert max(d.now for d in run.detection.changed_days) < min(d.first for d in run.detection.changed_days) - 5
    # The rebuilt steps look the same on every day, and this company keeps no older measurements of them. So only the sandbox can show the step: the one whose SQL was changed.
    step = next(s for s in run.location.steps if s.name == "arrivals")
    assert run.location.first_bad_step == "arrivals" and "The sandbox showed it" in step.finding and step.evidence_ids
    days = run.impact.past_days
    assert len(days) == DAYS - 1 and all(d.now < d.first for d in days)
    again = {d.day: d for d in days if d.undone is not None}
    assert set(again) == set(same_weekdays(TODAY)) and all(d.undone == d.first for d in again.values())
    assert any("56 of 56 past days" in claim.text for claim in run.verdict.causal_chain)


def test_sql_that_shifts_nothing_is_normal(tmp_path):
    load("same_sum", yesterday=True)
    run = look(tmp_path)
    assert run.verdict is None and run.suspects == []
    assert run.detection.past_check.startswith("0 of 56") and run.detection.changed_days == []


def test_a_fault_of_today_leaves_the_past_alone(tmp_path):
    truth = load("two_changes", yesterday=True)
    run = look(tmp_path)
    assert run.verdict.verdict == "PROVEN" and blamed(run) == truth.causes
    assert run.detection.changed_days == [] and run.impact.past_days == [] and run.impact.past_summary.startswith("0 of 56")


def test_a_setting_rewritten_for_all_time_is_noticed_but_not_blamed_on_anyone(tmp_path):
    """Its history was changed too, so no record shows what happened, and every past day changed in the same way."""
    load(None, yesterday=True)
    change("UPDATE fleet_ops.settings SET value = '-30' WHERE harbour = 'H5' AND name = 'allowed'", rerun=True)
    run = look(tmp_path)
    assert run.detection.status == "incident" and len(run.detection.changed_days) == 56
    assert any("Past days changed too" in text for text in run.location.missing)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.verdict.cause_ids == []


def test_without_a_record_it_says_the_check_was_not_possible(tmp_path):
    found = detect(FakeConnector([96.0] * 9), EvidenceLog(tmp_path), "x")
    assert found.status == "normal" and found.past == {} and found.past_check.startswith("Not possible")
    load(None)                              # one run only, so nothing earlier exists
    with Fleet(READER_URL) as connector:
        assert "only one run" in detect(connector, EvidenceLog(tmp_path), METRIC).past_check


def test_the_reader_cannot_change_a_published_number():
    with psycopg.connect(READER_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("DELETE FROM fleet_dwh.published")
