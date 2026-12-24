"""Count what the incident did to each record, by comparing two sandbox runs. Nothing is estimated."""
from collections import Counter

from faultline.connectors.base import Fact
from faultline.formats import Impact, ImpactGroup

# (result in the bad run, result with the causes undone) -> group. The connector supplies the words.
GROUPS = {
    ("bad", "good"): "wrongly_bad",
    ("good", "bad"): "wrongly_good",
    ("missing", "good"): "missing",
    ("missing", "bad"): "missing",
    ("bad", "bad"): "truly_bad",
    ("good", "good"): "correct",
    ("missing", "missing"): "missing_in_both",
    ("good", "missing"): "only_in_bad_run",
    ("bad", "missing"): "only_in_bad_run",
}


class CannotCompare(ValueError):
    """The two runs do not describe the same records."""


def measure_impact(connector, log, results: dict[frozenset, list[tuple] | None]) -> Impact:
    """results holds the records of each replay run: (record, priority, result)."""
    run, words = log.run, connector.record_words
    day, reasons, ids = run.detection.day, [], []
    due, replayed = None, [r.evidence_id for r in run.replay.runs] if run.replay else []
    proven = run.replay is not None and run.replay.proven
    if run.detection.actual is None or proven:
        fact = connector.records_due(day)
        ids.append(log.record(fact))
        due = {row["priority"]: row["records"] for row in fact.result} or None
    if run.detection.actual is None:
        reasons.append("Today's number is missing. " + (f"{sum(due.values())} {words['records']} were due" if due else
                                                        f"How many {words['records']} were due is not known"))
    if not proven:
        reasons.append(f"Impact is not available, because no cause was proven (verdict: {run.verdict.verdict})")
    impact = Impact(day=day, available=False, due=sum(due.values()) if due else None, due_by_priority=due or {},
                    reasons=reasons, evidence_ids=ids or run.detection.evidence_ids + replayed)
    if reasons:
        return impact

    everything = [s.suspect_id for s in run.suspects if s.replayable]
    fixed = [i for i in everything if i not in run.replay.cause_ids]
    pair = [next(r for r in run.replay.runs if r.changes_on == on) for on in (everything, fixed)]
    try:
        groups = compare_records(results.get(frozenset(everything)), results.get(frozenset(fixed)), words)
        if sum((Counter(g.by_priority) for g in groups), Counter()) != Counter(due or {}):
            raise CannotCompare(f"the groups do not add up to the {impact.due} {words['records']} that were due")
    except CannotCompare as problem:
        impact.reasons.append(f"Impact is not available, because {problem}")
        impact.evidence_ids += [r.evidence_id for r in pair]
        return impact
    impact.available, impact.groups = True, groups
    impact.compared_runs = [r.run_id for r in pair]
    counted = log.record(Fact("sandbox", f"Compare every record of {day} in {pair[0].run_id} and {pair[1].run_id}",
                              [g.model_dump() for g in groups]))
    impact.evidence_ids += [r.evidence_id for r in pair] + [counted]
    return impact


def compare_records(broken: list[tuple] | None, fixed: list[tuple] | None, words: dict[str, str]) -> list[ImpactGroup]:
    """Put every record in exactly one group."""
    if broken is None or fixed is None:
        raise CannotCompare("a run did not give a result for each record")
    before, after = ({record: (priority, result) for record, priority, result in rows} for rows in (broken, fixed))
    if len(before) != len(broken) or len(after) != len(fixed):
        raise CannotCompare("a record was counted twice")
    if {r: p for r, (p, _) in before.items()} != {r: p for r, (p, _) in after.items()}:
        raise CannotCompare("the two runs do not hold the same records")
    counts, missing_bad = {name: Counter() for name in GROUPS.values()}, 0
    for record, (priority, result) in before.items():
        pair = (result, after[record][1])
        if pair not in GROUPS:
            raise CannotCompare("a record has no clear result")
        counts[GROUPS[pair]][priority] += 1
        missing_bad += pair == ("missing", "bad")
    labels = {"wrongly_bad": f"wrongly marked {words['bad']}", "wrongly_good": f"wrongly marked {words['good']}",
              "missing": "missing from the count" + (f", {missing_bad} of them really {words['bad']}" if counts["missing"] else ""),
              "truly_bad": f"genuinely {words['bad']} in both runs",
              "correct": f"{words['good']} in both runs", "missing_in_both": "missing in both runs",
              "only_in_bad_run": "counted only in the bad run"}
    return [ImpactGroup(name=name, label=labels[name], records=sum(found.values()), by_priority=dict(sorted(found.items())),
                        truly_bad=missing_bad if name == "missing" else None) for name, found in counts.items()]
