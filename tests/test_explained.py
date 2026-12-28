"""The rules that explain a verdict: confidence, failure domain, timeline, and how several causes work. No database is needed."""
from datetime import date, datetime, timezone

import pytest

from faultline.connectors.base import Check, Fact
from faultline.engine.detect import same_weekdays
from faultline.engine.domain import find_domains
from faultline.engine.evidence import EvidenceLog
from faultline.engine.locate import check_step, find_shared
from faultline.engine.story import how_causes_work
from faultline.engine.timeline import timeline
from faultline.engine.verdict import confidence_of
from faultline.formats import (Alone, CauseImpact, CheckResult, Detection, Impact, Investigation, JobError, Location, ReplayOutcome, StepResult, Suspect,
                               Verdict, VerdictType)
from test_report_fixes import impact_of

DAY, NOON = date(2030, 1, 8), datetime(2030, 1, 8, 12, tzinfo=timezone.utc)


def change(name="A", layer="code", target="totals", replayable=True, **more) -> Suspect:
    return Suspect(suspect_id=name, change_ref=f"ref-{name}", summary=f"change {name}", layer=layer, target=target, effective_at=NOON,
                   replayable=replayable, evidence_ids=["EV-0001"], **more)


def a_run(suspects=(), verdict="PROVEN", **more) -> Investigation:
    run = Investigation(incident_id="INC-0001", suspects=list(suspects), location=Location(steps=[StepResult(name="totals", ok=False)]),
                        replay=ReplayOutcome(), detection=Detection(status="incident", metric="m", day=DAY, actual=80.0, evidence_ids=["EV-0001"]), **more)
    run.verdict = Verdict.model_construct(verdict=VerdictType(verdict), cause_ids=[s.suspect_id for s in suspects], causal_chain=[], missing=["?"], finding=None)
    return run


@pytest.mark.parametrize("verdict, suspects, expected", [
    ("PROVEN", [change()], "High"), ("SUPPORTED", [change()], "Medium"), ("INSUFFICIENT_EVIDENCE", [], "Low"),
    ("NOT_CAUSED_BY_KNOWN_CHANGE", [change()], "High"), ("NOT_CAUSED_BY_KNOWN_CHANGE", [], "High"),
    ("NOT_CAUSED_BY_KNOWN_CHANGE", [change(), change("B", "infra", "disks", replayable=False)], "Medium")])
def test_confidence_follows_from_the_verdict(verdict, suspects, expected):
    assert confidence_of(a_run(suspects, verdict), VerdictType(verdict)) == expected


@pytest.mark.parametrize("layer, target, replayable, expected", [
    ("code", "totals", True, "SQL or transformation"), ("code", "totals", False, "SQL or transformation"), ("code", "mobile app", False, "application code"),
    ("schema", "orders.price", True, "schema or contract"), ("permission", "orders", False, "access and connectivity"),
    ("config", "limits.a", True, "infrastructure or configuration"), ("source", "orders", True, "data quality")])
def test_the_domain_of_a_cause(layer, target, replayable, expected):
    assert [d.name for d in find_domains(a_run([change(layer=layer, target=target, replayable=replayable)]))] == [expected]


def test_several_domains_and_none():
    both = a_run([change(), change("B", "config", "limits.a")])
    assert [d.name for d in find_domains(both)] == ["SQL or transformation", "infrastructure or configuration"]
    assert all(d.evidence_ids for d in find_domains(both))
    assert [d.name for d in find_domains(a_run(verdict="INSUFFICIENT_EVIDENCE"))] == ["not known yet"]


@pytest.mark.parametrize("kind, expected", [("denial", "access and connectivity"), ("quota", "cloud service"), ("outage", "API and dependencies"),
                                            ("schema", "schema or contract"), ("other", "pipeline")])
def test_the_domain_of_a_job_that_stopped(kind, expected):
    run = a_run(verdict="INSUFFICIENT_EVIDENCE")
    run.detection.actual, run.detection.job_error = None, JobError(job="load", kind=kind, object="x", account=None, text="stopped")
    assert [d.name for d in find_domains(run)] == [expected]


def test_a_real_event_has_the_domain_that_the_connector_gives():
    run = a_run(verdict="NOT_CAUSED_BY_KNOWN_CHANGE")
    run.verdict.finding = "wrong clock"
    run.checks = [CheckResult(kind="clock", result="supports", text="", finding="wrong clock", domain="data quality", evidence_ids=["EV-0001"])]
    assert [d.name for d in find_domains(run)] == ["data quality"]
    run.checks[0].domain = None
    assert [d.name for d in find_domains(run)] == ["not known yet"]


# --- How several causes work, in words ---

def told(sets, alone=()) -> str:
    run = a_run([change(i) for cause in sets for i in cause])
    run.replay = ReplayOutcome(cause_ids=[i for cause in sets for i in cause], cause_sets=sets, confirmed_both_ways=len(sets) == 1, confirmed_separately=len(sets) > 1)
    run.impact = Impact(day=DAY, available=True, evidence_ids=["EV-0001"],
                        causes=[CauseImpact(cause_ids=sets[0], records=9, run_id="RUN-01", alone=[Alone(suspect_id=i, records=n) for i, n in alone])])
    return how_causes_work(run)


def test_separate_and_combined_causes_are_told_differently():
    assert told([["A"]]) == "One change broke the number. Without it, the number is right."
    assert told([["A", "B"]], [("A", 0), ("B", 0)]).endswith("Neither did any harm alone.")
    assert "alone: 7 records" in told([["A", "B"]], [("A", 7), ("B", 0)])
    assert "harm alone" not in told([["A", "B"]], [("A", None), ("B", 0)])        # not measured, so not said
    assert told([["A"], ["B"]]).startswith("Two separate problems happened at the same time")
    assert told([["A"], ["B", "C"]]).endswith("One of them needs several changes together.")


def test_each_separate_cause_has_its_own_number_of_records(tmp_path):
    impact = impact_of(tmp_path, [["A"], ["B"]], {"AB": ("bad", "bad"), "": ("good", "good"), "A": ("bad", "good"), "B": ("good", "bad")})
    assert [(c.cause_ids, c.records, c.alone) for c in impact.causes] == [(["A"], 1, []), (["B"], 1, [])]


def test_what_each_half_of_a_pair_does_alone(tmp_path):
    impact = impact_of(tmp_path, [["A", "B"]], {"AB": ("bad", "bad"), "": ("good", "good"), "A": ("good", "good"), "B": ("good", "bad")})
    assert [(a.suspect_id, a.records) for a in impact.causes[0].alone] == [("A", 0), ("B", 1)] and impact.causes[0].records == 2


# --- The steps, the shared value and the timeline ---

class Steps:
    def __init__(self, asked):
        self.asked = asked

    def step_checks(self, step, days):
        return self.asked


def test_a_step_without_a_check_is_not_a_gap(tmp_path):
    days, log = same_weekdays(DAY), EvidenceLog(tmp_path)
    nothing = check_step(Steps([]), log, "clean", DAY, days)
    unknown = check_step(Steps([(Fact("x", "y", []), [Check("rows", {}, 1, 1)])]), log, "clean", DAY, days)
    assert (nothing.ok, nothing.has_checks) == (None, False) and (unknown.ok, unknown.has_checks) == (None, True)


def test_a_group_never_explains_more_than_everything():
    """The other groups had fewer bad records than usual, so this one alone holds more than the whole increase."""
    rows = [{"day": day.isoformat(), "field": "f", "value": value, "records": 100, "bad": bad, "priority_bad": 0}
            for day in same_weekdays(DAY) for value, bad in (("x", 5), ("y", 5), ("z", 5))]
    rows += [{"day": DAY.isoformat(), "field": "f", "value": value, "records": 100, "bad": bad, "priority_bad": 0} for value, bad in (("x", 60), ("y", 4), ("z", 4))]
    assert [(s.value, s.explains_pct) for s in find_shared(rows, DAY)[0]] == [("x", 100.0)]


def test_the_timeline_is_in_order_and_every_line_has_evidence(tmp_path):
    log = EvidenceLog(tmp_path)
    run = log.run
    job = lambda name, hour, status="success": {"job": name, "status": status, "started_at": f"2030-01-08T{hour}:00:00+00:00", "finished_at": None}    # noqa: E731
    jobs = log.record(Fact("x", "jobs", [job("a", "02"), job("b", "03"), job("a", "14"), job("b", "15", "failed")]))
    run.detection = Detection(status="incident", metric="m", day=DAY, actual=80.0, jobs_evidence=jobs, evidence_ids=[jobs])
    run.suspects = [change(), change("old", older=True)]
    run.location = Location(first_bad_at=datetime(2030, 1, 8, 13, tzinfo=timezone.utc), first_bad_evidence=jobs)
    log.trace.rule("compare_with_past", metric="m")
    run.verdict = Verdict(verdict="INSUFFICIENT_EVIDENCE", missing=["?"])
    log.trace.rule("decide_verdict")
    events = timeline(run)
    assert [e.kind for e in events] == ["run", "change", "first_bad", "run", "detected", "verdict"]
    assert "b failed" in events[3].text and all(e.evidence_ids for e in events)


# --- A real event and a wrong change at the same time ---

def test_a_real_event_and_a_wrong_change_are_counted_separately(tmp_path):
    """Undoing the change moves the number, but it stays wrong, because one record really was bad."""
    impact = impact_of(tmp_path, [], {"A": ("bad", "bad"), "": ("good", "bad")}, moved=["A"])
    assert impact.available and impact.partly and {g.name: g.records for g in impact.groups if g.records} == {"wrongly_bad": 1, "truly_bad": 1}
    assert "not the whole cause" in impact.summary
    assert not impact_of(tmp_path / "x", [], {"A": ("bad", "bad"), "": ("bad", "bad")}).available       # nothing moved, so nothing is split
