"""Count what the incident did to each record, by comparing two sandbox runs. Nothing is estimated."""
from collections import Counter

from faultline.connectors.base import Fact
from faultline.engine.chains import with_later
from faultline.engine.detect import PAST_CHANGE
from faultline.engine.verdict import how_far
from faultline.formats import Alone, CauseImpact, Impact, ImpactGroup, ImpactResult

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
WRONG = {"wrongly_bad", "wrongly_good", "missing", "only_in_bad_run"}       # groups whose records have a wrong result


class CannotCompare(ValueError):
    """The two runs do not describe the same records."""


def measure_impact(connector, log, results: dict[frozenset, list[tuple] | None],
                   histories: dict[frozenset, dict] | None = None, due: tuple[Fact, str] | None = None) -> Impact:
    """results holds the records of each replay run: (record, priority, result). histories holds its numbers by day.
    due is how many records were due and its evidence ID, if that was read already."""
    impact = count_records(connector, log, results, due)
    add_past_days(log, impact, histories or {})
    return impact


def add_past_days(log, impact: Impact, histories: dict[frozenset, dict]) -> None:
    """Say which past days changed since they were first published, and what undoing the causes gives for them."""
    run = log.run
    found = next((n for n in [run.detection] + run.watched if n.changed_days), run.detection)
    impact.past_summary = found.past_check
    if not found.changed_days:
        return
    impact.past_days = [day.model_copy() for day in found.changed_days]
    impact.past_summary = f"{found.metric}: {found.past_check}. {how_far(found.changed_days)}"
    impact.evidence_ids = list(dict.fromkeys(impact.evidence_ids + found.evidence_ids[1:2]))
    if not (run.replay and run.replay.proven):
        return
    fixed = frozenset(s.suspect_id for s in run.suspects if s.replayable) - set(with_later(run.suspects, run.replay.cause_ids))
    history = histories.get(fixed, {}).get(found.metric, {})
    again = [day for day in impact.past_days if day.day in history]
    for day in again:
        day.undone = round(history[day.day], 2)
    if again:
        back = sum(abs(day.undone - day.first) < PAST_CHANGE for day in again)
        impact.past_summary += (f". The sandbox re-ran {len(again)} of them with every cause undone, and {back} show the "
                                "first published number again")
        impact.evidence_ids.append(log.record(Fact(
            "sandbox", f"Read {found.metric} for past days in the run with every cause undone",
            [{"day": day.day.isoformat(), "first": day.first, "now": day.now, "undone": day.undone} for day in again])))


def count_records(connector, log, results: dict[frozenset, list[tuple] | None], known: tuple[Fact, str] | None = None) -> Impact:
    run, words = log.run, connector.record_words
    day, reasons, ids = run.detection.day, [], []
    due, replayed = None, [r.evidence_id for r in run.replay.runs] if run.replay else []
    proven = run.replay is not None and run.replay.proven
    if known or run.detection.actual is None or proven:
        fact, evidence_id = known or (connector.records_due(day), None)
        ids.append(evidence_id or log.record(fact))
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
    names = {s.suspect_id: f"{s.change_ref} ({s.summary})" for s in run.suspects}
    runs = {frozenset(r.changes_on + r.older_on): r for r in run.replay.runs}
    bad_run = runs[frozenset(everything)]
    problems = []
    for undone, label in comparisons(run.replay.cause_sets or [run.replay.cause_ids], names):
        on = frozenset(everything) - set(with_later(run.suspects, undone))
        try:
            if on not in runs:
                raise CannotCompare("replay has no such run")
            groups = compare_records(results.get(frozenset(everything)), results.get(on), words)
            if sum((Counter(g.by_priority) for g in groups), Counter()) != Counter(due or {}):
                raise CannotCompare(f"the groups do not add up to the {impact.due} {words['records']} that were due")
        except CannotCompare as problem:
            problems.append(str(problem))
            impact.not_compared.append(f"Not compared: {label}, because {problem}")
            continue
        impact.results.append(ImpactResult(undone=undone, label=label, run_id=runs[on].run_id, groups=groups))
    impact.evidence_ids += [bad_run.evidence_id] + [runs[frozenset(everything) - set(with_later(run.suspects, r.undone))].evidence_id
                                                    for r in impact.results]
    if not impact.results:
        impact.reasons.append(f"Impact is not available, because {problems[0]}")
        return impact
    impact.available, impact.compared_runs = True, [bad_run.run_id] + [r.run_id for r in impact.results]
    impact.causes = each_cause(run, results, runs, everything, words)
    impact.evidence_ids.append(log.record(Fact(
        "sandbox", f"Compare every record of {day} in {bad_run.run_id} with {', '.join(impact.compared_runs[1:])}",
        [r.model_dump() for r in impact.results] + [c.model_dump() for c in impact.causes])))
    summarise(impact, words)
    return impact


def each_cause(run, results: dict, runs: dict, everything: list[str], words: dict[str, str]) -> list[CauseImpact]:
    """How many records each cause made wrong by itself: the run with only that cause, against the run without any cause."""
    causes = run.replay.cause_sets or [run.replay.cause_ids]
    without = lambda ids: frozenset(everything) - set(with_later(run.suspects, ids))       # noqa: E731
    healed = without([i for cause in causes for i in cause])

    def wrong(on: frozenset) -> int | None:
        if on not in runs or healed not in runs:
            return None
        try:
            return sum(g.records for g in compare_records(results.get(on), results.get(healed), words) if g.name in WRONG)
        except CannotCompare:
            return None

    found = []
    for cause in causes:
        others = [i for other in causes if other is not cause for i in other]
        on = without(others)
        if (records := wrong(on)) is None:
            continue
        alone = [Alone(suspect_id=i, records=wrong(without(others + [j for j in cause if j != i]))) for i in cause] if len(cause) > 1 else []
        found.append(CauseImpact(cause_ids=cause, records=records, run_id=runs[on].run_id, alone=alone))
    return found


def comparisons(causes: list[list[str]], names: dict[str, str]) -> list[tuple[list[str], str]]:
    """What to undo: every cause, and then one change at a time, in case another change was intended.

    Separate causes each break the number, so while one is tested the others stay undone."""
    everything = [i for cause in causes for i in cause]
    pairs = [(everything, "undoing every cause" if len(everything) > 1 else f"undoing {names[everything[0]]}")]
    for cause in causes:
        others = [i for other in causes if other is not cause for i in other]
        for change in cause:
            if len(cause) > 1:      # otherwise this is the same as undoing every cause
                pairs.append((others + [change], f"undoing only {names[change]}"
                              + (", with the other separate causes also undone" if others else "")))
    return pairs


def summarise(impact: Impact, words: dict[str, str]) -> None:
    """One result when they all agree. Otherwise a range, because we do not know which change was intended."""
    if len(impact.results) == 1:
        impact.groups = impact.results[0].groups
        if impact.not_compared:
            impact.summary = f"Only one comparison was possible: {impact.results[0].label}"
        else:
            impact.results = []
        return
    totals = {g.name: [next(x.records for x in r.groups if x.name == g.name) for r in impact.results]
              for g in impact.results[0].groups}
    if all([g.model_dump() for g in r.groups] == [g.model_dump() for g in impact.results[0].groups] for r in impact.results):
        impact.groups = impact.results[0].groups
        impact.summary = ("The count is the same in every run that could be compared" if impact.not_compared
                          else "The count is the same whichever change is undone")
        return
    labels = group_labels(words)
    ranges = [f"between {min(found)} and {max(found)} {words['records']} {labels[name]}"
              for name, found in totals.items() if min(found) != max(found) and name != "correct"]
    text = ", ".join(ranges) or "the same totals, but another split"
    impact.summary = f"{text[0].upper()}{text[1:]}, depending on which change was intended"


def group_labels(words: dict[str, str]) -> dict[str, str]:
    return {"wrongly_bad": f"wrongly marked {words['bad']}", "wrongly_good": f"wrongly marked {words['good']}",
            "missing": "missing from the count", "truly_bad": f"genuinely {words['bad']} in both runs",
            "correct": f"{words['good']} in both runs", "missing_in_both": "missing in both runs",
            "only_in_bad_run": "counted only in the bad run"}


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
    labels = group_labels(words)
    if counts["missing"]:
        labels["missing"] += f", {missing_bad} of them really {words['bad']}"
    return [ImpactGroup(name=name, label=labels[name], records=sum(found.values()), by_priority=dict(sorted(found.items())),
                        truly_bad=missing_bad if name == "missing" else None) for name, found in counts.items()]
