"""Changes that slept for more than a week, and changes that were logged late. These reset the Mini FedEx data."""
import random
from datetime import timedelta

import pytest

from faultline.engine import replay as replay_module
from faultline.engine.evidence import EvidenceLog
from faultline.engine.replay import replay
from faultline.formats import Detection, Suspect
from faultline.sandbox import SandboxError
from faultline.engine.detect import same_weekdays
from injector import faults
from mini_fedex import generate, pipeline, settings
from test_step3 import DAY, refs, run_it

TODAY = settings.day_start(settings.TODAY)
PICK = random.Random(1)


def broken_day(*more, clean_up_days_ago: float = 0) -> None:
    """Both teams' changes, with the clean-up some days ago. more: SQL that runs before the pipeline."""
    with settings.connect() as conn:
        generate.generate(conn)
        pipeline.deploy_all(conn)
        faults.clean_up_sql(conn, "CHG-501", PICK, TODAY - timedelta(days=clean_up_days_ago) if clean_up_days_ago else None)
        faults.merge_stations(conn, "CHG-502", PICK)
        for statement in more:
            conn.execute(statement)
        pipeline.run(conn)


def story(run) -> str:
    return " ".join(claim.text for claim in run.verdict.causal_chain)


def older(run) -> dict:
    return {s.change_ref: s for s in run.suspects if s.older}


def test_a_change_that_slept_for_12_days_is_blamed_with_the_one_that_woke_it(tmp_path):
    broken_day(clean_up_days_ago=12)
    run = run_it(tmp_path)
    assert (run.verdict.verdict, refs(run)) == ("PROVEN", ["CHG-501", "CHG-502"])
    assert "harmless when it was made" in story(run) and "harmful since 12 January 2027" in story(run)
    assert "not in the change log" not in story(run) and run.verdict.missing == []
    assert run.impact.available and {ref: s.status for ref, s in older(run).items()} == {
        "CHG-501": "cause", "unlogged stations.MEM.timezone": "cleared"}        # the data always holds this old harmless one


def test_a_sleeping_change_is_found_when_nobody_logged_what_woke_it(tmp_path):
    broken_day("DELETE FROM change_log WHERE change_id = 'CHG-502'", clean_up_days_ago=12)
    run = run_it(tmp_path)
    assert (run.verdict.verdict, refs(run)) == ("PROVEN", ["CHG-501"])
    assert "not in the change log may also have changed" in story(run)


def test_a_cause_that_was_logged_after_the_run_is_still_blamed(tmp_path):
    broken_day("UPDATE change_log SET effective_at = effective_at + interval '23 hours 40 minutes' WHERE change_id = 'CHG-502'")
    run = run_it(tmp_path)
    assert (run.verdict.verdict, refs(run)) == ("PROVEN", ["CHG-501", "CHG-502"])


def test_harmless_changes_logged_late_or_long_ago_leave_a_correct_proof_as_it_was(tmp_path):
    broken_day()
    before = run_it(tmp_path)
    late, old = TODAY + timedelta(hours=23, minutes=40), TODAY - timedelta(days=10)
    with settings.connect() as conn:
        # One with a value that is already in earlier scans, so it is tested. One with a value that no scan has yet, so it is dropped.
        conn.execute("INSERT INTO change_log VALUES ('CHG-601', 'network', 'raw_scans.station_code', 'Station S03 got a new sign', 'S03', 'S03', %s), "
                     "('CHG-602', 'network', 'raw_scans.station_code', 'Station S99 will open', 'S98', 'S99', %s)", (late, late))
        same = conn.execute("SELECT sql_text FROM deployed_models WHERE model = 'on_time_daily' AND version = 1").fetchone()[0]
        version = pipeline.deploy(conn, "on_time_daily", "-- tidier\n" + same, old)
        conn.execute("INSERT INTO change_log VALUES ('CHG-603', 'code', 'on_time_daily', 'Added a comment', 'v1', %s, %s), "
                     "('CHG-604', 'infra', 'pipeline runner', 'More memory', NULL, NULL, %s)", (f"v{version}", old, old))
        pipeline.run(conn)
    run = run_it(tmp_path)
    status = {s.change_ref: s.status for s in run.suspects}
    assert run.verdict.verdict == before.verdict.verdict == "PROVEN"
    assert refs(run) == refs(before) == ["CHG-501", "CHG-502"]
    assert (status["CHG-601"], status["CHG-602"], status["CHG-603"]) == ("cleared", "dropped", "cleared")
    assert "CHG-604" not in status          # it does not touch the number's steps, so it is not tested again


# --- The search alone, with a pretend pipeline ---

def search(tmp_path, broken_by, recent=3, asleep=2, replayable=True, fails=lambda on: False):
    calls = []

    def run(on):
        calls.append(frozenset(on))
        if fails(on):
            raise SandboxError("failed")
        bad = any(needed <= on for needed in broken_by)
        return dict.fromkeys(same_weekdays(DAY), 96.0) | {DAY: 80.0 if bad else 96.0}

    names = [f"R{n}" for n in range(recent)] + [f"O{n}" for n in range(asleep)]
    suspects = [Suspect(suspect_id=name, change_ref=name, summary="", layer="code", target="t", effective_at="2030-01-08T00:00:00Z",
                        feeds_metric=True, older=name[0] == "O", replayable=replayable or name[0] == "R", reason=None if replayable else "Lost",
                        evidence_ids=["EV-0001"]) for name in names]
    detection = Detection(status="incident", metric="m", day=DAY, actual=80.0, expected=96.0, change=-16.0, evidence_ids=["EV-0001"])
    outcome = replay(suspects, run, detection, EvidenceLog(tmp_path))
    assert len(calls) == len(set(calls)) == len(outcome.runs)
    return outcome, {s.suspect_id: s for s in suspects}


@pytest.mark.parametrize("cause", [{"R1", "O0"}, {"O1"}, {"O0", "O1"}, {"R0", "R2", "O1"}, {"R2"}, {"R0", "R1"}])
def test_the_exact_set_is_found_whatever_its_age(cause, tmp_path):
    outcome, suspects = search(tmp_path, [cause])
    assert set(outcome.cause_ids) == cause and outcome.confirmed_both_ways and not outcome.missing
    assert {name for name, s in suspects.items() if s.status == "cleared"} == set(suspects) - cause


def test_older_changes_cost_one_run_when_they_do_not_matter(tmp_path):
    with_older, without = search(tmp_path, [{"R0"}])[0], search(tmp_path, [{"R0"}], asleep=0)[0]
    assert with_older.cause_ids == without.cause_ids == ["R0"]
    assert len(with_older.runs) == len(without.runs) + 1
    assert [r.changes_on for r in with_older.runs[:-1]] == [r.changes_on for r in without.runs]
    assert all(r.older_on == ["O0", "O1"] for r in with_older.runs[:-1]) and with_older.runs[-1].older_on == []


def test_a_failed_test_of_the_older_changes_is_said_and_keeps_the_proof(tmp_path):
    outcome, suspects = search(tmp_path, [{"R0"}], fails=lambda on: not any(name[0] == "O" for name in on))
    assert outcome.proven and outcome.cause_ids == ["R0"] and outcome.older_not_tested == ["O0", "O1"]
    assert "not tested" in suspects["O0"].reason


def test_an_older_change_that_cannot_be_undone_is_named(tmp_path):
    outcome, suspects = search(tmp_path, [{"R0"}], replayable=False)
    assert outcome.proven and outcome.cause_ids == ["R0"] and outcome.older_not_tested == ["O0", "O1"]
    assert "not tested" in suspects["O0"].reason


def test_a_limit_in_the_middle_of_a_needed_search_gives_no_proof(tmp_path, monkeypatch):
    needed = len(search(tmp_path, [{"R1", "O0"}])[0].runs)
    monkeypatch.setattr(replay_module, "MAX_RUNS", needed - 2)
    outcome, _ = search(tmp_path, [{"R1", "O0"}])
    assert not outcome.proven and any("Stopped" in text for text in outcome.missing)
