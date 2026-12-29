"""The rules alone, without a database: when is a number wrong, what does a replay prove, which verdict follows, and what is counted."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from faultline.assistant import match
from faultline.again import pointed_to
from faultline.api import worker as worker_module
from faultline.connectors.base import Fact, Undo
from faultline.connectors.postgres import PostgresConnector
from faultline.engine import replay as replay_module
from faultline.engine.checks import audit, comparison, timing
from faultline.engine.detect import detect, same_weekdays, severity
from faultline.engine.evidence import EvidenceLog, UnknownEvidence, reject_unknown_ids
from faultline.engine.impact import CannotCompare, compare_records, measure_impact
from faultline.engine.locate import all_priority_bad, find_shared
from faultline.engine.replay import Runner, replay
from faultline.engine.suspects import could_alter
from faultline.engine.verdict import decide_verdict, what_we_know
from faultline.formats import CheckResult, Claim, Detection, Moved, ReplayOutcome, ReplayRun, Suspect, Verdict
from faultline.sandbox import SandboxError, pipeline_with
from faultline.security.masking import mask
from kit import DAY, FakeConnector, search

TODAY = date(2027, 1, 12)

# --- When is a number wrong? ---


@pytest.mark.parametrize("values, expected", [
    ([96.0] * 8 + [94.1], "normal"),            # score 3.8
    ([96.0] * 8 + [93.0], "incident"),
    ([90, 94, 98, 91, 99, 92, 97, 95, 88], "normal"),   # a big change, but the past is just as noisy
    ([96.0] * 3 + [50.0], "uncertain"),         # too little history
])
def test_detect_rules(values, expected, tmp_path):
    assert detect(FakeConnector(values), EvidenceLog(tmp_path), "x").status == expected


def test_severity_rules():
    assert [severity(p, 0) for p in (20, 19.9, 5, 4.9)] == ["S1", "S2", "S2", "S3"]
    assert [severity(1, n, 10) for n in (9, 10)] == ["S3", "S1"]
    assert severity(9, None) == "S2"


def test_nothing_shared_when_every_group_gets_worse():
    today = date(2030, 1, 8)
    rows = [{"day": (today - timedelta(weeks=w)).isoformat(), "field": "f", "value": v,
             "records": 100, "bad": 30 if w == 0 else 3, "priority_bad": 0}
            for w in range(9) for v in "abcd"]
    assert find_shared(rows, today) == ([], None)

# --- The search for the exact cause ---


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


def test_separate_causes_are_confirmed_one_by_one(tmp_path):
    outcome, suspects = search(tmp_path, 6, [{"C1"}, {"C2", "C5"}])
    assert outcome.confirmed_separately
    bad = {frozenset(r.changes_on): r.is_bad for r in outcome.runs}
    everything = {f"C{n}" for n in range(6)}
    assert bad[frozenset({"C1"})] and bad[frozenset({"C2", "C5"})]                  # each breaks it alone
    assert bad[frozenset(everything - {"C2", "C5"})] is True                        # the other undone: still bad
    assert bad[frozenset(everything - {"C2", "C5", "C1"})] is False                 # both undone: fixed
    assert bad[frozenset(everything - {"C1", "C2"})] is False and bad[frozenset(everything - {"C1", "C5"})] is False
    assert {s.suspect_id for s in suspects if s.status == "cause"} == {"C1", "C2", "C5"}


def test_three_separate_causes(tmp_path):
    outcome, _ = search(tmp_path, 7, [{"C0"}, {"C3"}, {"C4", "C6"}])
    assert outcome.confirmed_separately and outcome.cause_ids == ["C0", "C3", "C4", "C6"]


def test_causes_that_share_a_change_are_not_proven(tmp_path):
    outcome, suspects = search(tmp_path, 5, [{"C1", "C2"}, {"C1", "C3"}])
    assert not outcome.proven and set(outcome.cause_ids) == {"C1", "C2", "C3"}
    assert all(s.status == "open" for s in suspects)
    assert decide_verdict(outcome, [])[0] == "INSUFFICIENT_EVIDENCE"


def test_separate_causes_need_every_run(tmp_path):
    """One failed confirmation run is enough to lose the proof."""
    outcome, _ = search(tmp_path, 4, [{"C0"}, {"C1"}], fails=lambda on: on == {"C2", "C3"})
    assert not outcome.proven

# --- What counts as a fix ---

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

# --- Changes that slept ---


def search_with_older(tmp_path, broken_by, recent=3, asleep=2, replayable=True, fails=lambda on: False):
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
    outcome, suspects = search_with_older(tmp_path, [cause])
    assert set(outcome.cause_ids) == cause and outcome.confirmed_both_ways and not outcome.missing
    assert {name for name, s in suspects.items() if s.status == "cleared"} == set(suspects) - cause


def test_older_changes_cost_one_run_when_they_do_not_matter(tmp_path):
    with_older, without = search_with_older(tmp_path, [{"R0"}])[0], search_with_older(tmp_path, [{"R0"}], asleep=0)[0]
    assert with_older.cause_ids == without.cause_ids == ["R0"]
    assert len(with_older.runs) == len(without.runs) + 1
    assert [r.changes_on for r in with_older.runs[:-1]] == [r.changes_on for r in without.runs]
    assert all(r.older_on == ["O0", "O1"] for r in with_older.runs[:-1]) and with_older.runs[-1].older_on == []


def test_a_failed_test_of_the_older_changes_is_said_and_keeps_the_proof(tmp_path):
    outcome, suspects = search_with_older(tmp_path, [{"R0"}], fails=lambda on: not any(name[0] == "O" for name in on))
    assert outcome.proven and outcome.cause_ids == ["R0"] and outcome.older_not_tested == ["O0", "O1"]
    assert "not tested" in suspects["O0"].reason


def test_an_older_change_that_cannot_be_undone_is_named(tmp_path):
    outcome, suspects = search_with_older(tmp_path, [{"R0"}], replayable=False)
    assert outcome.proven and outcome.cause_ids == ["R0"] and outcome.older_not_tested == ["O0", "O1"]
    assert "not tested" in suspects["O0"].reason


def test_a_limit_in_the_middle_of_a_needed_search_gives_no_proof(tmp_path, monkeypatch):
    needed = len(search_with_older(tmp_path, [{"R1", "O0"}])[0].runs)
    monkeypatch.setattr(replay_module, "MAX_RUNS", needed - 2)
    outcome, _ = search_with_older(tmp_path, [{"R1", "O0"}])
    assert not outcome.proven and any("Stopped" in text for text in outcome.missing)

# --- The verdict ---


def supports(suspect, *kinds, result="supports"):
    return [CheckResult(kind=k, suspect_id=suspect, result=result, text="", evidence_ids=["EV-0001"]) for k in kinds]

MATCHED = {"ran": True, "reproduced_live": True, "still_bad_with_all_undone": False}
STILL_BAD = MATCHED | {"still_bad_with_all_undone": True}
EXPLAINED = [CheckResult(kind="records", result="supports", text="", finding="a delay", evidence_ids=["EV-0001"])]


@pytest.mark.parametrize("replay, checks, expected", [
    ({"ran": True}, supports("A", "timing", "audit"), ("INSUFFICIENT_EVIDENCE", [])),       # sandbox differs
    (MATCHED | {"cause_ids": ["A"], "confirmed_both_ways": True}, [], ("PROVEN", ["A"])),
    (MATCHED | {"cause_ids": ["A", "B"], "confirmed_separately": True}, [], ("PROVEN", ["A", "B"])),
    (MATCHED | {"cause_ids": ["A", "B"]}, [], ("INSUFFICIENT_EVIDENCE", [])),               # not confirmed
    (STILL_BAD, supports("A", "timing"), ("INSUFFICIENT_EVIDENCE", [])),                    # nothing explains it
    (STILL_BAD, supports("A", "timing") + EXPLAINED, ("NOT_CAUSED_BY_KNOWN_CHANGE", [])),
    (STILL_BAD | {"could_not_undo": ["A"]}, [], ("INSUFFICIENT_EVIDENCE", [])),             # A may be the cause
    ({}, supports("A", "timing", "audit"), ("SUPPORTED", ["A"])),
    ({}, supports("A", "timing", "timing"), ("INSUFFICIENT_EVIDENCE", [])),                 # one kind twice
    ({}, supports("A", "timing") + supports("B", "audit"), ("INSUFFICIENT_EVIDENCE", [])),  # different changes
    ({}, supports("A", "timing", "audit") + supports("A", "comparison", result="contradicts"),
     ("INSUFFICIENT_EVIDENCE", [])),
    ({}, supports("A", "timing", "audit") + supports("B", "timing", "audit"), ("INSUFFICIENT_EVIDENCE", [])),
    ({}, supports("A", "timing", "audit", "comparison") + supports("B", "timing", "audit"), ("SUPPORTED", ["A"])),
    ({}, supports(None, "timing", "audit"), ("INSUFFICIENT_EVIDENCE", [])),                 # not about a change
    ({}, [], ("INSUFFICIENT_EVIDENCE", [])),
])
def test_verdict_rules(replay, checks, expected):
    assert decide_verdict(ReplayOutcome(**replay), checks) == expected

NIGHT = datetime(2030, 1, 8, 23, tzinfo=timezone.utc)


def suspect(hours_before=2.0, **values):
    return Suspect(**{"suspect_id": "A", "change_ref": "r", "summary": "Access to prices removed from runner",
                      "layer": "permission", "target": "prices", "replayable": False, "evidence_ids": ["EV-0001"],
                      "effective_at": NIGHT - timedelta(hours=hours_before)} | values)


def job(status, thing=None, account="runner"):
    error = {"kind": "denial", "object": thing, "account": account, "text": ""} if thing else None
    return {"status": status, "started_at": NIGHT.isoformat(), "error": error}


def test_timing_check():
    results = [timing(suspect(h), NIGHT)[0] for h in (2, 24, 25, -0.5, -2)]
    assert results == ["supports", "supports", "unknown", "unknown", "contradicts"]
    assert timing(suspect(), None)[0] == "unknown"


def test_audit_check():
    assert audit(suspect(), {"load": job("failed", "prices")})[0] == "supports"
    assert audit(suspect(), {"load": job("failed", "orders")})[0] == "unknown"              # another object
    assert audit(suspect(), {"load": job("failed", "prices", "someone")})[0] == "unknown"   # another account
    assert audit(suspect(-1), {"load": job("failed", "prices")})[0] == "unknown"            # it failed before
    assert audit(suspect(), {"load": job("success")})[0] == "unknown"


def test_comparison_check():
    good, bad = job("success"), job("failed", "prices")
    assert comparison(suspect(), {"a"}, {"a": bad, "b": good})[0] == "supports"
    assert comparison(suspect(), {"a"}, {"a": good, "b": bad})[0] == "contradicts"
    assert comparison(suspect(layer="code"), {"a"}, {"a": good, "b": bad})[0] == "unknown"  # may harm a later step
    assert comparison(suspect(), {"a"}, {"a": bad, "b": bad})[0] == "unknown"
    assert comparison(suspect(), {"a"}, {"a": bad})[0] == "unknown"                         # nothing to compare
    assert comparison(suspect(), {"a"}, {"a": good, "b": good})[0] == "unknown"
    assert comparison(suspect(), set(), {"a": bad, "b": good})[0] == "unknown"


def test_missing_number_is_never_replaced_by_an_older_one(tmp_path):
    found = detect(FakeConnector([96.0] * 8 + [None]), EvidenceLog(tmp_path), "x")
    assert found.status == "incident" and found.actual is None and found.expected == 96.0


def test_unknown_evidence_is_rejected(tmp_path):
    log = EvidenceLog(tmp_path)
    log.run.verdict = Verdict(verdict="NOT_CAUSED_BY_KNOWN_CHANGE",
                              causal_chain=[Claim(text="Trust me", evidence_ids=["EV-0099"])])
    with pytest.raises(UnknownEvidence, match="EV-0099"):
        reject_unknown_ids(log.run)


@pytest.mark.parametrize("code, expected", [
    ("SELECT now()", True), ("SELECT NOW ( )", True), ("WHERE d < current_date", True),
    ("SELECT CURRENT_TIMESTAMP", True), ("SELECT localtime", True), ("SELECT clock_timestamp()", True),
    ("SELECT 'today'::date", True), ("SELECT age(d)", True), ("SELECT '--', now()", True),
    ("SELECT 1 -- now()", False), ("SELECT 1 /* current_date */", False), ("SELECT known(x), current_date_x", False),
    ("SELECT age(a, b)", False), ("SELECT average(x)", False),
])
def test_finds_the_current_time(code, expected):
    assert PostgresConnector.uses_current_time(None, code) is expected


def test_verdict_rules_added_in_this_step():
    both = supports("A", "timing", "comparison")
    assert decide_verdict(ReplayOutcome(), both)[0] == "SUPPORTED"
    assert decide_verdict(ReplayOutcome(lost_old_version=["A"]), both)[0] == "INSUFFICIENT_EVIDENCE"
    # A failed job cannot be a real delay. Something changed that we do not know about.
    assert decide_verdict(ReplayOutcome(**STILL_BAD, no_live_number=True), [])[0] == "INSUFFICIENT_EVIDENCE"
    assert decide_verdict(ReplayOutcome(**MATCHED, cause_ids=["A"], confirmed_both_ways=True, no_live_number=True),
                          [])[0] == "PROVEN"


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

# --- Past days ---


def test_replay_judges_with_the_same_past():
    detection = Detection(status="incident", metric="m", day=TODAY, actual=80, change=-16, evidence_ids=["EV-0001"],
                          past=dict.fromkeys(same_weekdays(TODAY), 96.0))
    history = dict.fromkeys(same_weekdays(TODAY), 80.0) | {TODAY: 80.0}       # every day has shifted
    judge = lambda found: Runner(None, [], found, None, None, []).judge({"m": history})
    assert judge(detection) is True
    assert judge(detection.model_copy(update={"past": {}})) is False

# --- The impact ---

BROKEN, FIXED, HALF = ("bad", "bad"), ("good", "good"), ("good", "bad")


class FakePlatform:
    record_words = {"records": "orders", "good": "right", "bad": "wrong"}

    def records_due(self, day):
        return Fact("fake", "count", [{"priority": "a", "records": 2}])


def impact_of(folder, cause_sets, runs, records=None, moved=(), platform=None):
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
    return measure_impact(platform or FakePlatform(), log, results | (records or {}))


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


@pytest.mark.parametrize("affected, priority, limit, level", [
    (20, 0, 10, "S1"), (19.9, 9, 10, "S2"), (5, 0, 10, "S2"), (4.9, 9, 10, "S3"), (4.9, 10, 10, "S1"),
    (4.9, None, 10, "S3"), (4.9, 3, 3, "S1"), (4.9, 500, None, "S3")])
def test_severity_limits(affected, priority, limit, level):
    assert severity(affected, priority, limit) == level


def test_without_a_shared_group_the_whole_day_counts():
    rows = [{"day": day, "field": field, "value": value, "records": 9, "bad": 9, "priority_bad": bad}
            for day, field, value, bad in [("2030-01-08", "f", "x", 4), ("2030-01-08", "f", "y", 7),
                                           ("2030-01-08", "g", "z", 11), ("2030-01-01", "f", "x", 50)]]
    assert all_priority_bad(rows, date(2030, 1, 8)) == 11
    assert all_priority_bad([], date(2030, 1, 8)) is None

WORDS = {"records": "parcels", "good": "on time", "bad": "late"}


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

# --- Notes and missing runs ---


ROWS = [{"ref": "CHG-111", "target": "fct_a.on_time", "summary": "Tidied", "before_ref": "v1", "after_ref": "v2"},
        {"ref": "CHG-1112", "target": "dashboard", "summary": "Chart label renamed", "before_ref": None, "after_ref": None},
        {"ref": "unlogged places.P05.timezone", "target": "places.P05.timezone", "summary": "places.P05.timezone was changed", "before_ref": "UTC", "after_ref": "CET"}]


@pytest.mark.parametrize("note, found", [
    ("See CHG-1112, please", ["CHG-1112"]), ("fct_a looks odd", ["CHG-111"]), ("the timezone of P05 is wrong", ["unlogged places.P05.timezone"]),
    ("something with a timezone", []), ("label", []), ("chg-111 and fct_a", ["CHG-111"]),
])
def test_what_a_note_points_to(note, found):
    assert [row["ref"] for row in pointed_to(note, ROWS)] == found


@pytest.mark.parametrize("note, found", [
    ("The lookup in totals was removed", ["A"]), ("what is allowed at K7 was changed", ["B"]), ("K7 is closed", []), ("somebody changed what is allowed", []), ("Totally unclear", [])])
def test_a_note_can_name_a_step_without_an_underscore_or_a_place_with_two_characters(note, found):
    """Many companies call a step "totals" and a place "K7"."""
    rows = [{"ref": "A", "target": "totals", "summary": "Tidied", "before_ref": "v1", "after_ref": "v2"}, {"ref": "B", "target": "settings.K7.allowed", "summary": "Changed", "before_ref": "20", "after_ref": "21"}]
    assert [row["ref"] for row in pointed_to(note, rows)] == found


@pytest.mark.parametrize("quote, found", [("Tidied totals, it is simpler now", True), ("totals look fine", False), ("Set allowed of K7 to 21", False), ("It is simpler now", False)])
def test_a_team_note_can_name_a_step_without_an_underscore(quote, found):
    row = {"ref": "A", "target": "totals", "summary": "Tidied the SQL", "before_ref": "v1", "after_ref": "v2", "effective_at": "2030-01-08T05:00:00+00:00"}
    assert bool(match(quote, datetime(2030, 1, 8, 9, tzinfo=timezone.utc), [row])) is found


def test_the_rule_for_a_missing_run():
    at, day, hour = datetime(2030, 1, 8, 6, tzinfo=timezone.utc), timedelta(days=1), timedelta(hours=1)
    late = lambda now, every=day, run=worker_module.LastRun("k", True, at): worker_module.overdue(run, every, hour, lambda: now)
    assert late(at + day + hour) is None and late(at + day + 1.1 * hour)["expected"] == (at + day).isoformat()
    assert late(at + 9 * day, every=None) is None and late(at + 9 * day, run=None) is None and late(None) is None


# --- Is a verdict complete? ---

def test_a_verdict_must_be_honest():
    with pytest.raises(ValidationError):
        Verdict(verdict="PROVEN")                   # without a cause
    with pytest.raises(ValidationError):
        Verdict(verdict="INSUFFICIENT_EVIDENCE")    # without saying what is missing


def test_records_are_not_called_genuinely_bad_when_another_change_still_moves_the_number(tmp_path, monkeypatch):
    """With the cause undone, a smaller mistake is still there. Its records are bad in both runs, and nobody can say that they really were."""
    runs = {"A": BROKEN, "": HALF}
    plain = impact_of(tmp_path / "one", [["A"]], runs)
    assert next(g.label for g in plain.groups if g.name == "truly_bad") == "genuinely wrong in both runs"
    made = ReplayOutcome.__init__
    def with_small_damage(self, **values):
        made(self, **values | {"also_moved": [Moved(suspect_ids=["B"], metric="m", before=1.5, after=2.0, evidence_ids=["EV-0001"])]})
    monkeypatch.setattr(ReplayOutcome, "__init__", with_small_damage)
    small = impact_of(tmp_path / "two", [["A"]], runs)
    label = next(g.label for g in small.groups if g.name == "truly_bad")
    assert "genuinely" not in label and label.startswith("wrong in both runs") and "another change" in label


def test_groups_that_do_not_add_up_are_never_shown(tmp_path):
    """Three records were due, and the runs hold two."""
    class Three(FakePlatform):
        def records_due(self, day):
            return Fact("fake", "count", [{"priority": "a", "records": 3}])
    impact = impact_of(tmp_path, [["A"]], {"A": BROKEN, "": FIXED}, platform=Three())
    assert not impact.available and not impact.groups and "do not add up to the 3 orders" in impact.reasons[0]


@pytest.mark.parametrize("normal, said, never", [(True, "was normal then", "did not fix it"), (False, "did not fix it", "was normal then")])
def test_a_number_that_was_normal_without_a_change_is_not_called_unrepaired(normal, said, never, tmp_path):
    run = EvidenceLog(tmp_path).run
    run.detection = Detection(status="incident", metric="m", day=date(2030, 1, 8), actual=41.95, evidence_ids=["EV-0001"])
    run.replay = ReplayOutcome(ran=True, reproduced_live=True, still_bad_with_all_undone=True,
                               moved=[Moved(suspect_ids=["A"], metric="m", before=41.95, after=29.49, evidence_ids=["EV-0001", "EV-0002"])],
                               runs=[ReplayRun(run_id="RUN-01", purpose="", changes_on=[], is_bad=not normal, duration_ms=1, evidence_id="EV-0002")])
    text = " ".join(claim.text for claim in what_we_know(run)[0])
    assert said in text and never not in text
