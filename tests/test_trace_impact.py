"""The reasoning trace and the impact count. These reset the Mini FedEx data and need the sandbox."""
import json
import re
from collections import Counter

import pytest

from faultline.connectors.mini_fedex import READER_URL, MiniFedexConnector
from faultline.engine.impact import CannotCompare, compare_records
from faultline.investigate import investigate
from mini_fedex import settings
from test_step3 import METRIC
from test_step4 import investigate_and_check, load

WORDS = {"records": "parcels", "good": "on time", "bad": "late"}


def platform_results() -> dict[str, tuple[str, str]]:
    """Every parcel due today, read straight from the platform's own tables: {number: (priority, result)}."""
    with settings.connect() as conn:
        return {number: (priority, {None: "missing", True: "good", False: "bad"}[on_time])
                for number, priority, on_time in conn.execute(
                    "SELECT s.tracking_no, s.priority, f.on_time FROM shipments s LEFT JOIN fct_on_time f "
                    "ON f.tracking_no = s.tracking_no WHERE s.promise_date = %s", (settings.TODAY,))}


def groups_of(run) -> dict[str, tuple[int, dict]]:
    return {g.name: (g.records, g.by_priority) for g in run.impact.groups}


def check_trace(run) -> None:
    items = run.trace.items
    assert [s.step_id for s in items] == list(range(1, len(items) + 1))
    assert all(a.at <= b.at for a, b in zip(items, items[1:]))
    assert items[0].name == "detecting" and items[-1].name == "verdict_ready"
    # Every fact, and every replay run, has exactly one step that fetched it, in the same order.
    assert [i for s in items for i in s.saved_as] == [e.evidence_id for e in run.evidence]
    runs = [s for s in items if s.name == "replay_run"]
    assert [s.detail["run_id"] for s in runs] == [r.run_id for r in run.replay.runs]
    assert [s.saved_as for s in runs] == [[r.evidence_id] for r in run.replay.runs]
    verdicts = [s for s in items if s.name == "decide_verdict"]
    assert [s.detail["result"] for s in verdicts] == [run.verdict.verdict]
    asked = {s.detail["suspect_id"] for s in items if s.name == "drop_suspect"}
    assert asked == {s.suspect_id for s in run.suspects}
    totals = run.trace.totals
    assert totals.tool_calls == sum(s.kind == "tool_call" for s in items) and totals.replay_runs == len(runs)
    assert totals.llm_calls == totals.tokens_in == totals.tokens_out == 0
    assert not re.search(r"T\d{13}|postgresql://|password", run.trace.model_dump_json())


@pytest.mark.parametrize("fault, seed", [("station_merge", 1), ("new_scan_code", 1), ("new_scan_code", 5)])
def test_impact_matches_the_platform_parcel_by_parcel(fault, seed, tmp_path):
    load(None, seed)
    healthy = platform_results()
    load(fault, seed)
    broken = platform_results()
    run = investigate_and_check(tmp_path)
    check_trace(run)

    def count(before, *after):
        found = Counter(p for number, (p, result) in broken.items()
                        if result == before and healthy[number][1] in after)
        return sum(found.values()), dict(found)
    groups = groups_of(run)
    assert run.impact.available and run.impact.due == len(broken) == 2000
    assert groups["wrongly_bad"] == count("bad", "good")
    assert groups["wrongly_good"] == count("good", "bad")
    assert groups["missing"] == count("missing", "good", "bad")
    assert groups["truly_bad"] == count("bad", "bad")
    assert groups["correct"] == count("good", "good")
    assert sum(records for records, _ in groups.values()) == 2000
    missing = next(g for g in run.impact.groups if g.name == "missing")
    assert missing.truly_bad == count("missing", "bad")[0]
    assert groups["wrongly_bad" if fault == "station_merge" else "missing"][0] > 100


def test_failed_job_has_no_made_up_counts(tmp_path):
    load("renamed_column")
    run = investigate_and_check(tmp_path)
    check_trace(run)
    assert run.verdict.verdict == "PROVEN"
    assert not run.impact.available and run.impact.groups == [] and run.impact.due == 2000
    assert run.impact.reasons == ["Today's number is missing. 2000 parcels were due"]
    assert sum(run.impact.due_by_priority.values()) == 2000 and run.impact.due_by_priority["healthcare"] > 0


def test_storm_has_no_impact_without_a_proven_cause(tmp_path):
    load("hub_storm")
    run = investigate_and_check(tmp_path)
    check_trace(run)
    assert not run.impact.available and run.impact.groups == []
    assert "no cause was proven (verdict: NOT_CAUSED_BY_KNOWN_CHANGE)" in run.impact.reasons[0]


def test_crash_is_saved_as_failed(tmp_path, monkeypatch):
    def crash(*_):
        raise RuntimeError("lost it, password: hunter2")
    monkeypatch.setattr(MiniFedexConnector, "job_runs", crash)
    with MiniFedexConnector(READER_URL) as connector, pytest.raises(RuntimeError):
        investigate(connector, METRIC, tmp_path)       # the storm from the test above
    text = (tmp_path / "INC-0001.json").read_text(encoding="utf-8")
    saved = json.loads(text)
    call, last = saved["trace"]["items"][-2:]
    assert not saved["complete"] and last["name"] == "failed"
    assert call["name"] == "job_runs" and "RuntimeError" in call["detail"]["error"] and "hunter2" not in text


def test_normal_day_closes_without_impact(tmp_path):
    load(None)
    run = investigate_and_check(tmp_path)
    assert run.impact is None and run.trace.items[-1].name == "closed_false_alarm"


# --- The comparison alone, without a database ---

def rows(*results, priority="a"):
    return [(f"r{n}", priority, result) for n, result in enumerate(results)]


def test_every_pair_of_results_has_its_group():
    pairs = {("bad", "good"): "wrongly_bad", ("good", "bad"): "wrongly_good", ("missing", "good"): "missing",
             ("missing", "bad"): "missing", ("bad", "bad"): "truly_bad", ("good", "good"): "correct",
             ("missing", "missing"): "missing_in_both", ("good", "missing"): "only_in_bad_run",
             ("bad", "missing"): "only_in_bad_run"}
    found = compare_records(rows(*(a for a, _ in pairs)), rows(*(b for _, b in pairs)), WORDS)
    assert {g.name: g.records for g in found} == Counter(pairs.values())
    assert next(g for g in found if g.name == "missing").truly_bad == 1


def test_priorities_are_counted_separately():
    broken = rows("bad", "bad", priority="low") + [("x", "high", "bad")]
    fixed = rows("good", "bad", priority="low") + [("x", "high", "good")]
    found = {g.name: g.by_priority for g in compare_records(broken, fixed, WORDS)}
    assert found["wrongly_bad"] == {"high": 1, "low": 1} and found["truly_bad"] == {"low": 1}


@pytest.mark.parametrize("broken, fixed, why", [
    (None, rows("good"), "did not give a result"),
    (rows("bad"), rows("good", "good"), "same records"),
    (rows("bad"), rows("good", priority="b"), "same records"),
    (rows("bad") * 2, rows("good"), "counted twice"),
    (rows("unknown"), rows("good"), "no clear result"),
])
def test_no_count_when_the_runs_cannot_be_compared(broken, fixed, why):
    with pytest.raises(CannotCompare, match=why):
        compare_records(broken, fixed, WORDS)
