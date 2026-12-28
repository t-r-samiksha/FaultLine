"""Find the first step where results go wrong, and what the affected records share."""
from collections import defaultdict
from datetime import date
from graphlib import TopologicalSorter
from statistics import median

from faultline.engine.detect import MIN_PAST_VALUES, compare, same_weekdays
from faultline.formats import Location, SharedValue, StepResult

FEW = 0.25                  # of the usual number of records
MIN_EXPLAINED = 0.8     # a shared value must explain most of the extra bad records
MIN_LIFT = 1.5          # and hold more of them than its size alone would give


def locate(connector, log, metric: str, day: date, past_changed: bool = False, past: list[date] | None = None, needed: int = MIN_PAST_VALUES) -> Location:
    """past_changed: past days no longer show what was first published, so rebuilt tables are a poor comparison."""
    past = past or same_weekdays(day)
    fact = connector.lineage()
    location = Location(evidence_ids=[log.record(fact)])

    for name in steps_in_order(fact.result, connector.metric_step(metric)):
        step = check_step(connector, log, name, day, past, needed)
        location.steps.append(step)
        location.evidence_ids += step.evidence_ids
        log.trace.rule("check_step", step=name, ok=step.ok, finding=step.finding)
        if step.ok is None and step.has_checks:
            location.missing.append(f"Step {name} could not be fully checked")
        if step.ok is False and location.first_bad_step is None:
            location.first_bad_step = name
    if location.first_bad_step is None:
        location.missing.append("No step differs from normal, so the first bad step is unknown" + (
            ". Past days changed too, and the platform keeps no earlier measurements of its steps" if past_changed else ""))

    fact = connector.affected_groups(metric, past + [day])
    groups_id = log.record(fact)
    location.evidence_ids.append(groups_id)
    location.few_records = few_records(fact.result, day)
    location.few_records_evidence = location.evidence_ids[-1:] if location.few_records else []
    location.shared_by_affected, location.priority_bad = find_shared(fact.result, day, needed)
    for item in location.shared_by_affected:
        item.evidence_ids = [groups_id]
    log.trace.rule("find_shared_value", result=[f"{s.field} = {s.value}" for s in location.shared_by_affected])
    if not location.shared_by_affected:
        location.priority_bad = all_priority_bad(fact.result, day)
        location.missing.append("The affected records share no single field value, " + (
            "and priority records could not be counted" if location.priority_bad is None
            else "so severity counts every bad priority record of the day"))
    return location


def steps_in_order(pairs: list, last_step: str) -> list[str]:
    """Every step that feeds the metric, inputs first. Raw tables are inputs, not steps."""
    inputs = defaultdict(set)
    for source, step in pairs:
        inputs[step].add(source)
    needed, to_visit = {last_step}, [last_step]
    while to_visit:
        for source in inputs.get(to_visit.pop(), ()):
            if source not in needed:
                needed.add(source)
                to_visit.append(source)
    order = TopologicalSorter({name: sorted(inputs.get(name, ())) for name in sorted(needed)})
    return [name for name in order.static_order() if name in inputs or name == last_step]


def check_step(connector, log, name: str, day: date, past: list[date], needed: int = MIN_PAST_VALUES) -> StepResult:
    findings, notes, evidence_ids = [], [], []
    unknown, tested = False, False
    asked = connector.step_checks(name, past + [day])
    for fact, checks in asked:
        evidence_ids.append(log.record(fact))
        for check in checks:
            earlier = [check.values[d] for d in past if d in check.values]
            if day not in check.values:
                unknown = True
                continue
            today = check.values[day]
            result = compare(today, earlier, check.min_change, check.floor, needed)
            if result.abnormal is None:
                unknown = True
                continue
            text = f"{check.name}: {today:.1f}, normally {result.expected:.1f}"
            if check.is_note:
                if (today == 0) != (result.expected == 0):      # a new or vanished value
                    notes.append(text)
                continue
            tested = True
            if result.abnormal:
                findings.append(text)
    ok = False if findings else (None if unknown or not tested else True)
    return StepResult(name=name, ok=ok, has_checks=bool(asked), finding="; ".join(findings) or None,
                      notes=notes, evidence_ids=evidence_ids)


def all_priority_bad(rows: list[dict], day: date) -> int | None:
    """Every bad priority record of the day. Each field covers all records, so adding up one field is enough."""
    today = [row for row in rows if row["day"] == day.isoformat()]
    return sum(row["priority_bad"] for row in today if row["field"] == today[0]["field"]) if today else None


def few_records(rows: list[dict], day: date) -> str | None:
    """A share of very few records moves by chance. Each field covers every record, so one field is enough to count them."""
    counts = defaultdict(dict)
    for row in rows:
        found = counts[row["field"]]
        found[row["day"]] = found.get(row["day"], 0) + row["records"]
    if not counts:
        return None
    by_day = max(counts.values(), key=lambda found: sum(found.values()))
    today, past = by_day.get(day.isoformat(), 0), [n for d, n in by_day.items() if d != day.isoformat()]
    if len(past) < MIN_PAST_VALUES or today >= FEW * median(past):
        return None
    return (f"{f'Only {today} records' if today else 'No record'} on this day, normally {median(past):.0f}. "
            + ("With so few, a share can move by chance alone" if today else "So there is nothing to calculate the number from"))


def find_shared(rows: list[dict], day: date, needed: int = MIN_PAST_VALUES) -> tuple[list[SharedValue], int | None]:
    """Find values that explain the extra bad records. Smallest group first."""
    groups = defaultdict(dict)          # (field, value) -> day -> row
    totals = defaultdict(dict)          # field -> day -> [records, bad]
    for row in rows:
        when = date.fromisoformat(row["day"])
        groups[row["field"], row["value"]][when] = row
        total = totals[row["field"]].setdefault(when, [0, 0])
        total[0] += row["records"]
        total[1] += row["bad"]

    shared = []
    for (field, value), by_day in groups.items():
        total, group = totals[field], by_day.get(day)
        past_days = [d for d in total if d != day and total[d][0]]
        if group is None or len(past_days) < needed or not total[day][0]:
            continue
        records, bad = total[day]
        usual_rate = median(total[d][1] / total[d][0] for d in past_days)
        extra = bad - records * usual_rate
        # On a normal day the extra is only chance, and any group could seem to explain it.
        past_rates = [100 * total[d][1] / total[d][0] for d in past_days]
        if not compare(100 * bad / records, past_rates, needed=needed).abnormal:
            continue
        # A brand-new value has no history of its own, so use the overall rate.
        own = [r["bad"] / r["records"] for d, r in by_day.items() if d != day and r["records"]]
        own_rate = median(own) if len(own) >= needed else usual_rate
        own_extra = group["bad"] - group["records"] * own_rate
        rest = records - group["records"]
        if extra <= 0 or rest == 0:
            continue
        explained, size = own_extra / extra, group["records"] / records
        if explained < MIN_EXPLAINED or explained < MIN_LIFT * size:
            continue
        rest_past = []
        for d in past_days:
            gone = by_day.get(d, {"records": 0, "bad": 0})
            if total[d][0] > gone["records"]:
                rest_past.append(100 * (total[d][1] - gone["bad"]) / (total[d][0] - gone["records"]))
        if compare(100 * (bad - group["bad"]) / rest, rest_past, needed=needed).abnormal is not False:
            continue
        shared.append((SharedValue(field=field, value=str(value), records=group["records"],
                                   bad=group["bad"], explains_pct=min(100.0, round(100 * explained, 1))),
                       group["priority_bad"]))
    shared.sort(key=lambda item: item[0].records)
    return [item[0] for item in shared], shared[0][1] if shared else None
