"""Impact with several causes, changes that were not ruled out, and severity. These reset the Mini FedEx data."""
import random
from collections import Counter
from datetime import date

import pytest

from faultline.connectors.base import Fact
from demo_connectors.mini_fedex import MiniFedexConnector
from faultline.engine.detect import severity
from faultline.engine.evidence import EvidenceLog
from faultline.engine.impact import measure_impact
from faultline.engine.locate import all_priority_bad
from faultline.formats import Detection, Moved, ReplayOutcome, ReplayRun, Suspect, Verdict
from injector import faults
from mini_fedex import generate, pipeline, settings
from test_step3 import change, saved_copy
from test_step4 import investigate_and_check, load
from test_trace_impact import groups_of, platform_results

MIDNIGHT = settings.day_start(settings.TODAY)


# --- 1. Impact with two or more causes ---

def two_promises(*steps) -> dict:
    """S08 has always promised 11:30 and S07 12:00. After a merge both follow S07, so the merge matters by itself."""
    with settings.connect() as conn:
        generate.generate(conn)
        conn.execute("UPDATE delivery_promise SET promised_time = '11:30' WHERE station_code = 'S08'")
        conn.execute("UPDATE settings_history SET value = '11:30' WHERE key LIKE 'S08/%'")
        pipeline.deploy_all(conn)
        for number, step in enumerate(steps, start=1):
            step(conn, f"CHG-00{number}", random.Random(1))
        pipeline.run(conn)
    return platform_results()


def expected(broken: dict, fixed: dict) -> dict:
    found = Counter((result, fixed[number][1]) for number, (_, result) in broken.items())
    return {"wrongly_bad": found["bad", "good"], "wrongly_good": found["good", "bad"], "truly_bad": found["bad", "bad"]}


def test_different_counts_are_all_shown(tmp_path):
    healthy = two_promises()
    only_merge = two_promises(faults.merge_stations)
    only_sql = two_promises(faults.clean_up_sql)
    broken = two_promises(faults.merge_stations, faults.clean_up_sql)
    run = investigate_and_check(tmp_path)
    impact = run.impact
    assert run.verdict.verdict == "PROVEN" and impact.available and impact.groups == []
    right = [expected(broken, healthy), expected(broken, only_sql), expected(broken, only_merge)]   # all, merge, SQL undone
    shown = [{g.name: g.records for g in r.groups if g.name in right[0]} for r in impact.results]
    assert shown == right and right[1] != right[2]
    assert [r.label.split(" (")[0] for r in impact.results] == \
        ["undoing every cause", "undoing only CHG-001", "undoing only CHG-002"]
    late = [r["wrongly_bad"] for r in right]
    assert impact.summary.startswith(f"Between {min(late)} and {max(late)} parcels wrongly marked late")
    assert impact.summary.endswith("depending on which change was intended")
    assert {r.run_id for r in impact.results} <= {r.run_id for r in run.replay.runs} and len(run.replay.runs) == 5
    # The first four test the two changes. The last one clears the harmless change that is two weeks old.
    assert all(r.older_on for r in run.replay.runs[:4]) and run.replay.runs[4].older_on == []


def test_equal_counts_give_one_result(tmp_path):
    load("station_merge")
    run = investigate_and_check(tmp_path)
    assert groups_of(run)["wrongly_bad"] == (173, {"healthcare": 3, "standard": 170})
    assert run.impact.summary == "The count is the same whichever change is undone" and len(run.impact.results) == 3


class FakePlatform:
    record_words = {"records": "orders", "good": "right", "bad": "wrong"}

    def records_due(self, day):
        return Fact("fake", "count", [{"priority": "a", "records": 2}])


def impact_of(folder, cause_sets, runs, records=None, moved=()):
    """runs maps the changes that are on to the results of two orders."""
    log, ids = EvidenceLog(folder), [i for cause in cause_sets for i in cause] or sorted(set("".join(runs)))
    evidence = log.record(Fact("fake", "run", []))
    run = log.run
    run.detection = Detection(status="incident", metric="m", day=date(2030, 1, 8), actual=1.0, evidence_ids=[evidence])
    run.suspects = [Suspect(suspect_id=i, change_ref=f"ref-{i}", summary=f"change {i}", layer="code", target="t",
                            effective_at="2030-01-08T00:00:00Z", replayable=True, evidence_ids=[evidence]) for i in ids]
    run.replay = ReplayOutcome(ran=True, reproduced_live=True, cause_ids=ids if cause_sets else [], still_bad_with_all_undone=not cause_sets,
                               moved=[Moved(suspect_ids=list(moved), metric="m", before=1.0, after=2.0, evidence_ids=[evidence])] if moved else [], cause_sets=cause_sets,
                               confirmed_both_ways=len(cause_sets) == 1, confirmed_separately=len(cause_sets) > 1,
                               runs=[ReplayRun(run_id=f"RUN-{on or 'none'}", purpose="", changes_on=list(on),
                                               duration_ms=1, evidence_id=evidence) for on in runs])
    run.verdict = Verdict(verdict="NOT_CAUSED_BY_KNOWN_CHANGE")
    results = {frozenset(on): [("r1", "a", first), ("r2", "a", second)] for on, (first, second) in runs.items()}
    return measure_impact(FakePlatform(), log, results | (records or {}))


BROKEN, FIXED, HALF = ("bad", "bad"), ("good", "good"), ("good", "bad")


def test_three_changes_in_one_cause(tmp_path):
    impact = impact_of(tmp_path, [["A", "B", "C"]], {"ABC": BROKEN, "": FIXED, "BC": FIXED, "AC": HALF, "AB": FIXED})
    assert [r.undone for r in impact.results] == [["A", "B", "C"], ["A"], ["B"], ["C"]]
    assert impact.results[2].label == "undoing only ref-B (change B)"
    assert impact.summary == ("Between 1 and 2 orders wrongly marked wrong, between 0 and 1 orders genuinely wrong in "
                              "both runs, depending on which change was intended")


def test_separate_causes_stay_undone_while_one_change_is_tested(tmp_path):
    impact = impact_of(tmp_path, [["A", "B"], ["C"]], {"ABC": BROKEN, "": FIXED, "B": HALF, "A": FIXED})
    assert [set(r.undone) for r in impact.results] == [{"A", "B", "C"}, {"C", "A"}, {"C", "B"}]
    assert "with the other separate causes also undone" in impact.results[1].label


def test_one_cause_has_one_result(tmp_path):
    impact = impact_of(tmp_path, [["A"]], {"A": BROKEN, "": HALF})
    assert {g.name: g.records for g in impact.groups if g.records} == {"wrongly_bad": 1, "truly_bad": 1}
    assert impact.results == impact.not_compared == [] and impact.summary is None


def test_a_missing_run_is_named(tmp_path):
    impact = impact_of(tmp_path, [["A", "B"]], {"AB": BROKEN, "": FIXED, "B": FIXED})
    assert impact.not_compared == ["Not compared: undoing only ref-B (change B), because replay has no such run"]
    assert impact.summary == "The count is the same in every run that could be compared"
    unreadable = impact_of(tmp_path, [["A", "B"]], {"AB": BROKEN, "": FIXED}, {frozenset(): None})
    assert not unreadable.available and unreadable.groups == [] and len(unreadable.not_compared) == 3


# --- 2. Not ruled out is always open, and the report says what would settle it ---

@pytest.fixture(scope="module")
def storm():
    load("hub_storm")


@pytest.mark.parametrize("layer, target, settles", [
    ("source", "raw_scans", "A copy of raw_scans from before the change, or the sender's own record"),
    ("code", "route planner", "What route planner can write to, as an entry in the system inventory"),
    ("infra", "platform database", "What platform database wrote to"),
])
def test_not_ruled_out_is_open(layer, target, settles, storm, tmp_path):
    with saved_copy("change_log"):
        with settings.connect() as conn:
            faults._log(conn, "CHG-001", layer, target, "Small tidy-up", MIDNIGHT)
        run = investigate_and_check(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.replay.not_ruled_out
    status = {s.suspect_id: s for s in run.suspects}
    assert all(status[i].status == "open" for i in run.replay.not_ruled_out)
    suspect = next(s for s in run.suspects if s.change_ref == "CHG-001")
    assert suspect.suspect_id in run.replay.not_ruled_out
    if layer != "infra":        # this one was never dropped, so it keeps its own reason
        assert suspect.reason.endswith("but it was not ruled out")
    assert any("CHG-001" in text and settles in text for text in run.verdict.would_settle)


def test_every_unclear_verdict_says_what_would_settle_it(tmp_path):
    load("station_merge")
    down = investigate_and_check(tmp_path, sandbox_url="postgresql://sandbox:sandbox@127.0.0.1:1/sandbox")
    with saved_copy("deployed_models"):
        change("DELETE FROM deployed_models WHERE model = 'fct_on_time' AND version = 1")
        no_old_sql = investigate_and_check(tmp_path)
    change(f"DELETE FROM on_time_daily WHERE promise_date = '{settings.TODAY}'")
    late = investigate_and_check(tmp_path)
    for run, text in ((down, "A replay that can run"), (no_old_sql, "What fct_on_time was before the change (v1)"),
                      (late, "A finished pipeline run")):
        assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
        assert any(text in item for item in run.verdict.would_settle), run.verdict.would_settle


def test_unexplained_drop_asks_for_independent_records(tmp_path):
    load(None)
    change("UPDATE raw_scans r SET event_at = event_at + interval '3 hours', "
           "received_at = received_at + interval '3 hours' FROM shipments s WHERE s.tracking_no = r.tracking_no "
           f"AND s.promise_date = '{settings.TODAY}' AND r.station_code = 'S04' AND r.event_type = 'DELIVERED'", rerun=True)
    run = investigate_and_check(tmp_path)
    assert run.verdict.would_settle == ["Independent records of what really happened to the affected records"]


# --- 3. Severity ---

@pytest.mark.parametrize("affected, priority, limit, level", [
    (20, 0, 10, "S1"), (19.9, 9, 10, "S2"), (5, 0, 10, "S2"), (4.9, 9, 10, "S3"), (4.9, 10, 10, "S1"),
    (4.9, None, 10, "S3"), (4.9, 3, 3, "S1"), (4.9, 500, None, "S3")])
def test_severity_limits(affected, priority, limit, level):
    assert severity(affected, priority, limit) == level


@pytest.mark.parametrize("hidden, level", [(12, "S1"), (5, "S3")])
def test_hidden_priority_parcels_count_when_on_time_is_wrong_too(hidden, level, tmp_path):
    """A small fault: 44 parcels disappear, some of them healthcare, and 60 others arrive 3 hours late."""
    load(None)
    pick = (f"SELECT tracking_no FROM shipments WHERE promise_date = '{settings.TODAY}' AND priority = '%s' "
            "ORDER BY md5(tracking_no) LIMIT %s OFFSET %s")
    change(*(f"DELETE FROM raw_scans WHERE event_type = 'DELIVERED' AND tracking_no IN ({pick % chosen})"
             for chosen in (("healthcare", hidden, 0), ("standard", 44 - hidden, 0))),
           "UPDATE raw_scans SET event_at = event_at + interval '3 hours', received_at = received_at + interval '3 hours' "
           f"WHERE event_type = 'DELIVERED' AND tracking_no IN ({pick % ('standard', 60, 100)})", rerun=True)
    run = investigate_and_check(tmp_path)
    assert run.detection.metric == "on_time_pct" and [n.status for n in run.watched] == ["incident"]
    assert max(abs(n.change) for n in [run.detection] + run.watched) < 5        # by size alone it is S3
    assert run.location.shared_by_affected == []
    bad = [number for number, (priority, result) in platform_results().items()
           if priority == "healthcare" and result != "good"]
    assert run.location.priority_bad == len(bad) and hidden <= len(bad) < hidden + 5
    assert run.detection.severity == level
    with MiniFedexConnector() as connector:     # asking twice about the same number must not count a parcel twice
        once, twice = (connector.priority_bad(metrics, settings.TODAY, None, None).result
                       for metrics in (["parcels_counted_pct"], ["parcels_counted_pct"] * 2))
    assert once == twice == [{"priority_bad": hidden}]


def test_station_merge_stays_s2(tmp_path):
    load("station_merge")
    run = investigate_and_check(tmp_path)
    assert run.detection.severity == "S2" and run.location.priority_bad == 3


def test_without_a_shared_group_the_whole_day_counts():
    rows = [{"day": day, "field": field, "value": value, "records": 9, "bad": 9, "priority_bad": bad}
            for day, field, value, bad in [("2030-01-08", "f", "x", 4), ("2030-01-08", "f", "y", 7),
                                           ("2030-01-08", "g", "z", 11), ("2030-01-01", "f", "x", 50)]]
    assert all_priority_bad(rows, date(2030, 1, 8)) == 11
    assert all_priority_bad([], date(2030, 1, 8)) is None
