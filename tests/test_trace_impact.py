"""The reasoning trace, the impact count, what would settle an unclear case, and severity. These reset the ferry company's data and need the sandbox."""
import json
import re
from collections import Counter

import pytest

from faultline.investigate import investigate

import fleet
from fleet import MIDNIGHT, READER_URL, TODAY, Fleet
from fleet_faults import merge_harbours, no_lookup
from kit import METRIC, NO_SANDBOX, change, load, look, results, saved_copy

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
    assert not re.search(r"F\d{6}-\d|postgresql://|password", run.trace.model_dump_json())


@pytest.mark.parametrize("fault, seed", [("two_changes", 1), ("new_kind", 1), ("new_kind", 6)])
def test_impact_matches_the_platform_crossing_by_crossing(fault, seed, tmp_path):
    load(None, seed)
    healthy = results()
    load(fault, seed)
    broken = results()
    run = look(tmp_path)
    check_trace(run)

    def count(before, *after):
        found = Counter(p for number, (p, result) in broken.items()
                        if result == before and healthy[number][1] in after)
        return sum(found.values()), dict(found)
    groups = groups_of(run)
    assert run.impact.available and run.impact.due == len(broken) == 240
    assert groups["wrongly_bad"] == count("bad", "good")
    assert groups["wrongly_good"] == count("good", "bad")
    assert groups["missing"] == count("missing", "good", "bad")
    assert groups["truly_bad"] == count("bad", "bad")
    assert groups["correct"] == count("good", "good")
    assert sum(records for records, _ in groups.values()) == 240
    missing = next(g for g in run.impact.groups if g.name == "missing")
    assert missing.truly_bad == count("missing", "bad")[0]
    assert groups["wrongly_bad" if fault == "two_changes" else "missing"][0] > 30


def test_failed_job_has_no_made_up_counts(tmp_path):
    load("renamed_column")
    run = look(tmp_path)
    check_trace(run)
    assert run.verdict.verdict == "PROVEN"
    assert not run.impact.available and run.impact.groups == [] and run.impact.due == 240
    assert run.impact.reasons == ["Today's number is missing. 240 crossings were due"]
    assert sum(run.impact.due_by_priority.values()) == 240 and run.impact.due_by_priority["medical"] > 0


def test_storm_has_no_impact_without_a_proven_cause(tmp_path):
    load("storm")
    run = look(tmp_path)
    check_trace(run)
    assert not run.impact.available and run.impact.groups == []
    assert "no cause was proven (verdict: NOT_CAUSED_BY_KNOWN_CHANGE)" in run.impact.reasons[0]


def test_crash_is_saved_as_failed(tmp_path, monkeypatch):
    def crash(*_):
        raise RuntimeError("lost it, password: hunter2")
    monkeypatch.setattr(Fleet, "job_runs", crash)
    with Fleet(READER_URL) as connector, pytest.raises(RuntimeError):
        investigate(connector, METRIC, tmp_path)       # the storm from the test above
    text = (tmp_path / "INC-0001.json").read_text(encoding="utf-8")
    saved = json.loads(text)
    call, last = saved["trace"]["items"][-2:]
    assert not saved["complete"] and last["name"] == "failed"
    assert call["name"] == "job_runs" and "RuntimeError" in call["detail"]["error"] and "hunter2" not in text


def test_normal_day_closes_without_impact(tmp_path):
    load(None)
    run = look(tmp_path)
    assert run.impact is None and run.trace.items[-1].name == "closed_false_alarm"


# --- Impact with two causes ---

def two_limits(*steps) -> dict:
    """H4 has always allowed 5 minutes less than H3. After the merge both follow H3, so the merge matters by itself."""
    with fleet.connect() as conn:
        fleet.build(conn)
        conn.execute("UPDATE fleet_ops.settings SET value = '25' WHERE harbour = 'H4' AND name = 'allowed'")
        for number, step in enumerate(steps, start=1):
            step(conn, f"FC-{number}", None)
        fleet.run(conn)
    return results()


def expected(broken: dict, fixed: dict) -> dict:
    found = Counter((result, fixed[number][1]) for number, (_, result) in broken.items())
    return {"wrongly_bad": found["bad", "good"], "wrongly_good": found["good", "bad"], "truly_bad": found["bad", "bad"]}


def test_different_counts_are_all_shown(tmp_path):
    healthy, only_merge, only_sql = two_limits(), two_limits(merge_harbours), two_limits(no_lookup())
    broken = two_limits(merge_harbours, no_lookup())
    run = look(tmp_path)
    impact = run.impact
    assert run.verdict.verdict == "PROVEN" and impact.available and impact.groups == []
    right = [expected(broken, healthy), expected(broken, only_sql), expected(broken, only_merge)]       # all, merge, SQL undone
    shown = [{g.name: g.records for g in r.groups if g.name in right[0]} for r in impact.results]
    assert shown == right and right[1] != right[2]
    assert [r.label.split(" (")[0] for r in impact.results] == ["undoing every cause", "undoing only FC-1", "undoing only FC-2"]
    late = [r["wrongly_bad"] for r in right]
    assert impact.summary.startswith(f"Between {min(late)} and {max(late)} crossings wrongly marked late")
    assert impact.summary.endswith("depending on which change was intended")
    assert {r.run_id for r in impact.results} <= {r.run_id for r in run.replay.runs} and len(run.replay.runs) == 5
    # The first four test the two changes. The last one clears the harmless change that is two weeks old.
    assert all(r.older_on for r in run.replay.runs[:4]) and run.replay.runs[4].older_on == []


def test_equal_counts_give_one_result(tmp_path):
    load(None)
    healthy = results()
    load("two_changes")
    broken, run = results(), look(tmp_path)
    assert groups_of(run)["wrongly_bad"][0] == expected(broken, healthy)["wrongly_bad"] > 50
    assert run.impact.summary == "The count is the same whichever change is undone" and len(run.impact.results) == 3


# --- Not ruled out is always open, and the report says what would settle it ---

@pytest.fixture(scope="module")
def storm():
    load("storm")


@pytest.mark.parametrize("layer, target, settles", [
    ("source", "fleet_ops.calls", "A copy of fleet_ops.calls from before the change, or the sender's own record"),
    ("code", "route planner", "What route planner can write to, as an entry in the system inventory"),
    ("infra", "fleet database", "What fleet database wrote to"),
])
def test_not_ruled_out_is_open(layer, target, settles, storm, tmp_path, monkeypatch):
    listed = Fleet.components       # the company's inventory says that its database can write to the calls
    monkeypatch.setattr(Fleet, "components", lambda self: (fact := listed(self), fact.result.append({"name": "fleet database", "can_alter": ["fleet_ops.calls"]}))[0])
    with saved_copy("fleet_ops.change_log"):
        with fleet.connect() as conn:
            fleet.log(conn, "FC-1", layer, target, "Small tidy-up", MIDNIGHT)
        run = look(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and run.verdict.finding is None and run.verdict.cause_ids == [] and run.replay.not_ruled_out
    assert all({s.suspect_id: s for s in run.suspects}[i].status == "open" for i in run.replay.not_ruled_out)
    suspect = next(s for s in run.suspects if s.change_ref == "FC-1")
    assert suspect.suspect_id in run.replay.not_ruled_out
    if layer == "code":        # the others were never dropped, so they keep their own reason
        assert suspect.reason.endswith("but it was not ruled out")
    assert any("FC-1" in text and settles in text for text in run.verdict.would_settle), run.verdict.would_settle
    found = next(c.text for c in run.checks if c.result == "supports" and c.suspect_id is None)       # it still says what was found
    assert any(f"{found}, but 1 change to {target} was not ruled out" in claim.text for claim in run.verdict.causal_chain)


def test_a_storm_is_a_real_delay_with_its_reasons(storm, tmp_path):
    run = look(tmp_path)
    text = "\n".join(claim.text for claim in run.verdict.causal_chain)
    for part in (f"The sandbox gives {run.detection.actual}% and the live number is {run.detection.actual}%", "were not tested", "The problem appears without them",
                 "No untested change can alter the source data or the calculation", "also left later than planned"):
        assert part in text, part


def test_without_the_list_of_what_a_change_can_touch_nothing_is_ruled_out(storm, tmp_path, monkeypatch):
    monkeypatch.setattr(Fleet, "does_not_touch", [])
    run = look(tmp_path)
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE" and len(run.replay.not_ruled_out) >= 4


def test_every_unclear_verdict_says_what_would_settle_it(tmp_path):
    load("two_changes")
    down = look(tmp_path, sandbox_url=NO_SANDBOX)
    with saved_copy("fleet_ops.sql_versions"):
        change("DELETE FROM fleet_ops.sql_versions WHERE step = 'arrivals' AND version = 1")
        no_old_sql = look(tmp_path)
    change(f"DELETE FROM fleet_dwh.daily WHERE due_on = '{TODAY}'")
    late = look(tmp_path)
    for run, text in ((down, "A replay that can run"), (no_old_sql, "What arrivals was before the change (v1)"), (late, "A finished pipeline run")):
        assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
        assert any(text in item for item in run.verdict.would_settle), run.verdict.would_settle


LATE_ARRIVALS = f"""UPDATE fleet_ops.calls k SET called_at = called_at + interval '3 hours', received_at = received_at + interval '3 hours'
FROM fleet_ops.crossings c WHERE c.crossing = k.crossing AND c.due_on = '{TODAY}' AND k.kind = 'arrived' AND """


def test_a_drop_that_nothing_explains_asks_for_independent_records(tmp_path):
    """Only the last call is late, so the departure, the clock and the order all look fine."""
    load(None)
    change(LATE_ARRIVALS + "k.harbour = 'H4'", rerun=True)
    run = look(tmp_path)
    assert run.detection.status == "incident" and run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
    assert run.verdict.would_settle == ["Independent records of what really happened to the affected records"]
    assert any("Checked: future call, call order, departure" in text for text in run.verdict.missing)
    assert any("This does not explain it: 0 of" in claim.text for claim in run.verdict.causal_chain)


def test_an_impossible_order_beats_a_delay(tmp_path):
    """The ships look late and the calls are in an impossible order. The order comes first."""
    truth = load("storm")
    change(f"""UPDATE fleet_ops.calls k SET called_at = called_at + interval '3 hours', received_at = received_at + interval '3 hours' FROM fleet_ops.crossings c
WHERE c.crossing = k.crossing AND c.due_on = '{TODAY}' AND c.pier = '{truth.places[0]}' AND k.kind = 'near'""", rerun=True)
    run = look(tmp_path)
    found = {c.kind for c in run.checks if c.suspect_id is None and c.result == "supports"}
    assert found == {"call order", "departure"} and run.verdict.finding == "bad source data"


# --- Severity ---

@pytest.mark.parametrize("hidden, limit, level", [(3, 3, "S1"), (1, 3, "S3")])
def test_hidden_important_records_count_when_another_number_is_wrong_too(hidden, limit, level, tmp_path, monkeypatch):
    """A small fault: 8 crossings disappear, some of them medical, and 7 others arrive 3 hours late. In this set of data the number varies little, so that is enough."""
    monkeypatch.setattr(Fleet, "priority_limit", limit)
    load(None, 4)
    pick = (f"SELECT crossing FROM fleet_ops.crossings WHERE due_on = '{TODAY}' AND class = '%s' ORDER BY md5(crossing) LIMIT %s OFFSET %s")
    change(*(f"DELETE FROM fleet_ops.calls WHERE kind = 'arrived' AND crossing IN ({pick % chosen})" for chosen in (("medical", hidden, 0), ("passenger", 10 - hidden, 0))),
           LATE_ARRIVALS + f"k.crossing IN ({pick % ('passenger', 7, 100)})", rerun=True)
    run = look(tmp_path)
    assert run.detection.status == "incident" and [n.status for n in run.watched] == ["incident"]
    assert max(abs(n.change) for n in [run.detection] + run.watched) < 5        # by size alone it is S3
    bad = [number for number, (kind, result) in results().items() if kind == "medical" and result != "good"]
    assert run.location.priority_bad == len(bad) and hidden <= len(bad) and run.detection.severity == level
    with Fleet() as connector:              # asking twice about the same number must not count a crossing twice
        once, twice = (connector.priority_bad(metrics, TODAY, None, None).result for metrics in (["counted_pct"], ["counted_pct"] * 2))
    assert once == twice == [{"priority_bad": hidden}]
