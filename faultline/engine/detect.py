"""Decide whether the latest number is a real incident. Plain maths, no platform knowledge."""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from faultline.connectors.base import Fact
from faultline.engine.measure import PERCENT, day_text, how_far, measure_of, show
from faultline.engine.newest import Runs, earlier_reports, why_unknown
from faultline.engine.seen import FirstSeen
from faultline.engine.story import title_in
from faultline.formats import ChangedDay, Detection, DetectionStatus, Measure

WEEKS = 8
MORE_WEEKS = 26         # how far back we look when some of the eight weeks were wrong themselves
MIN_PAST_VALUES = 4
MIN_BEFORE_A_STEP = 3   # values before the number moved to another level and stayed there
MAX_SCORE = 4
MANY_DAYS = 7           # so many past days that moved far are an incident, although the newest day looks normal
MIN_CHANGE = PERCENT.min_change         # percentage points, for rates that FAULTLINE counts itself
MIN_SPREAD = PERCENT.min_spread


@dataclass
class Comparison:
    abnormal: bool | None       # None when there is too little history
    expected: float | None = None
    change: float | None = None
    score: float | None = None


def same_weekdays(day: date) -> list[date]:
    """The same weekday in each of the past eight weeks, oldest first."""
    return [day - timedelta(weeks=n) for n in range(WEEKS, 0, -1)]


def compare(today: float, past: list[float], min_change: float = MIN_CHANGE,
            floor: float = MIN_SPREAD, needed: int = MIN_PAST_VALUES) -> Comparison:
    """How unusual is today? The median ignores a few odd days in the past."""
    if len(past) < needed:
        return Comparison(None)
    expected = median(past)
    spread = max(1.4826 * median(abs(v - expected) for v in past), floor)
    change = today - expected
    score = abs(change) / spread
    # Rounding stops 1.9999999 from being treated differently from 2.
    abnormal = round(score, 6) > MAX_SCORE and round(abs(change), 6) >= min_change
    return Comparison(abnormal, expected, change, score)


def compare_days(found: Detection) -> list[date]:
    """The days that count as normal for this number, oldest first."""
    return found.compare_days or same_weekdays(found.day)


def values_needed(found: Detection) -> int:
    """A problem that has lasted for weeks leaves fewer normal weeks to compare with."""
    return MIN_BEFORE_A_STEP if found.since else MIN_PAST_VALUES


def compare_with(found: Detection, value: float, past: dict[date, float]) -> Comparison:
    """Judge another value of the same number, such as one from the sandbox, exactly as the live one was judged."""
    if found.moved_from is not None:
        return compare(value, [found.moved_from], found.measure.min_change, found.measure.min_spread, 1)
    return compare(value, [past[d] for d in compare_days(found) if past.get(d) is not None], found.measure.min_change, found.measure.min_spread, values_needed(found))


def wrong_days_of(folder: Path, platform: str) -> dict[str, set[date]]:
    """For each metric, the days that already had an incident. They are not normal days.

    A number that only looked better, and that nobody proved to be wrong, may be a real improvement, so its day still counts."""
    return wrong_days_in(earlier_reports(folder, platform))


def wrong_days_in(reports: list[dict]) -> dict[str, set[date]]:
    found: dict[str, set[date]] = {}
    for report in reports:
        for number in report["numbers"]:
            if number.get("status") == "incident" and (report["proven"] or not number.get("looks_better")):
                found.setdefault(number["metric"], set()).add(date.fromisoformat(number["day"]))
    return found


def detect(connector, log, metric: str, wrong_days=(), runs: Runs | None = None, seen: FirstSeen | None = None) -> Detection:
    """wrong_days are past days that had an incident of their own. runs tells which day should have a number by now.

    seen: the numbers as FAULTLINE first saw them, for a company that keeps none."""
    fact = connector.metric_history(metric, WEEKS * 7 + 1)
    evidence_ids = [log.record(fact)]
    if not fact.result:
        raise ValueError(f"No values found for {metric}")
    day = max(date.fromisoformat(r["day"]) for r in fact.result)
    history, last, newest = values_of(fact), day, None
    if runs:
        newest = runs.judge(metric, history, day)
        day = newest.day
    first_numbers = (seen or FirstSeen()).look(metric, history, wrong_days)
    published = first_published(connector, log, metric, day, first_numbers, history)
    evidence_ids += published.pop("evidence_ids")
    if newest and newest.fact:
        evidence_ids.append(log.record(newest.fact))
        log.trace.rule("newest_day", metric=metric, newest_number=last, expected=day, stopped=newest.stopped, may_be_missing=newest.may_miss)
    # A new calculation rebuilds the past days as well, so today is compared with what was first published.
    known = history | published["past"]
    normal_days = days = same_weekdays(day)
    wrong = sorted(d for d in wrong_days if d < day)

    def look_back(until: date) -> list[date]:
        """The newest eight weekdays before `until` that were not wrong. Older values are read only when they are needed."""
        more = connector.metric_history(metric, MORE_WEEKS * 7 + 1)
        evidence_ids.append(log.record(more))
        for past_day, value in values_of(more).items():
            known.setdefault(past_day, value)
        usable = [day - timedelta(weeks=n) for n in range(MORE_WEEKS, 0, -1)]
        return [d for d in usable if d in known and d < until and d not in wrong][-WEEKS:]

    if set(wrong) & set(days):
        evidence_ids.append(log.record(Fact("FAULTLINE", f"Read the days of earlier incidents of {metric}. They are not used as normal days", [d.isoformat() for d in wrong])))
        normal_days = look_back(day)
    past = [known[d] for d in normal_days if d in known]

    def missing() -> Detection:
        """A missing number is a problem itself, so an older one never stands in for it."""
        measure = measure_of(connector, metric, median(past) if past else None)
        log.trace.rule("missing_number", metric=metric, day=day, result=DetectionStatus.INCIDENT)
        return Detection(status=DetectionStatus.INCIDENT, metric=metric, day=day, actual=None, shown=rounded(history.get(day), measure), measure=measure, wrong_days=wrong,
                         compare_days=normal_days if normal_days != days else [],
                         expected=rounded(median(past), measure) if past else None, evidence_ids=evidence_ids, **published)

    if day not in history:
        return missing()
    measure = measure_of(connector, metric, median(past) if past else history[day])
    result, warning, since = compare(history[day], past, measure.min_change, measure.min_spread), None, None
    status = {None: DetectionStatus.UNCERTAIN, True: DetectionStatus.INCIDENT, False: DetectionStatus.NORMAL}[result.abnormal]
    if status == DetectionStatus.NORMAL:
        dated = [(d, known[d]) for d in normal_days if d in known] + [(day, history[day])]
        kind, before, since = slow_or_lasting(dated, measure)
        if kind == "slow":
            warning = f"Slow change: {title_in(connector, metric)} was {show(rounded(before, measure), measure)} in the oldest weeks and is {show(rounded(history[day], measure), measure)} now. Each week alone looked normal"
        elif kind == "lasting" and (history[day] > before) == (measure.bad_when == "lower") and measure.bad_when:
            warning, since = f"{title_in(connector, metric)} has been better since {day_text(since)}, so this level is accepted as normal", None
        elif kind == "lasting":
            normal_days = look_back(since) or [d for d, _ in dated if d < since]
            past = [known[d] for d in normal_days]
            result = compare(history[day], past, measure.min_change, measure.min_spread, MIN_BEFORE_A_STEP)
            if result.abnormal:
                status, warning = DetectionStatus.INCIDENT, f"This has lasted since {day_text(since)}. The weeks after that are not used as normal"
            else:
                since, normal_days = None, days
    if newest and newest.stopped and status != DetectionStatus.INCIDENT:
        return missing()        # the newest run failed, so this number may be from the run before
    why = None
    if status == DetectionStatus.NORMAL and newest and newest.may_miss:
        status, why = DetectionStatus.UNCERTAIN, why_unknown(last, newest.may_miss, runs.newest.at)
    elif status == DetectionStatus.UNCERTAIN:
        first = day + timedelta(weeks=MIN_PAST_VALUES - len(past))
        why = (f"There {'is' if len(past) == 1 else 'are'} only {len(past)} earlier value{'' if len(past) == 1 else 's'} for the same weekday that can be used, and {MIN_PAST_VALUES} are needed. "
               f"If every week brings one, FAULTLINE can judge this number from {day_text(first)} on")
    log.trace.rule("compare_with_past", metric=metric, day=day, actual=history[day], expected=rounded(result.expected, measure),
                   change=rounded(result.change, measure), score=rounded(result.score),
                   limits={"score": MAX_SCORE, "change": measure.min_change}, result=status,
                   past="as first published" if published["past"] else "as it is now", **({"warning": warning} if warning else {}))
    better = None if not measure.bad_when or not result.change else (result.change > 0) == (measure.bad_when == "lower")
    found = Detection(status=status, metric=metric, day=day, actual=history[day], measure=measure, looks_better=better, why=why, may_miss=newest.may_miss if newest and why else None, warning=warning,
                     since=since, compare_days=normal_days if normal_days != days else [], wrong_days=wrong,
                     expected=rounded(result.expected, measure), change=rounded(result.change, measure),
                     seen={} if published["past"] else {d: known[d] for d in normal_days if d in known},
                     score=rounded(result.score), evidence_ids=evidence_ids, **published)
    return look_at_moves(found, first_numbers, history, seen or FirstSeen(), log)


def look_at_moves(found: Detection, first: dict[date, float], history: dict[date, float], seen: FirstSeen, log) -> Detection:
    """The number looks normal beside its past. But did this day, or its past, show something else before?"""
    if found.status == DetectionStatus.INCIDENT:
        return found
    changed, about = {d.day: d for d in found.changed_days}, seen.about.get(found.metric)
    first = first | {d.day: d.first for d in found.changed_days}
    moves = {d: judge_move(found, history[d], first[d]) for d in {found.day, *changed, *([about] if about else [])} if d in first and d in history}
    far = [d for d, result in moves.items() if result.abnormal]
    unknown = [d for d in far if d != found.day and abs(history[d] - seen.reported.get((found.metric, d), first[d])) >= found.measure.past_change]
    day = about if about in far else found.day if found.day in far else max(unknown) if len(unknown) >= MANY_DAYS and not seen.one_day else None
    if about and day is None:           # the incident was about this older day, and it is right again
        return found.model_copy(update={"day": about, "actual": history.get(about), "expected": rounded(first.get(about), found.measure), "change": 0.0, "score": 0.0})
    if day is None:
        if changed:
            text = f"Past days have changed. {found.past_check}. {how_far(found.changed_days, found.measure)}"
            found.warning = f"{found.warning}. {text}" if found.warning else text
        return found
    result = moves[day]
    log.trace.rule("moved_since_first_seen", metric=found.metric, day=day, first=first[day], now=history[day], past_days_moved_far=len(far), result=DetectionStatus.INCIDENT)
    text = f"This day showed {show(rounded(first[day], found.measure), found.measure)} when FAULTLINE first saw it"
    return found.model_copy(update={
        "status": DetectionStatus.INCIDENT, "day": day, "actual": history[day], "expected": rounded(first[day], found.measure), "moved_from": first[day], "change": rounded(result.change, found.measure),
        "score": rounded(result.score), "why": None, "may_miss": None, "since": None, "compare_days": [], "seen": {},
        "looks_better": None if not found.measure.bad_when else (result.change > 0) == (found.measure.bad_when == "lower"),
        "warning": text + (f". {found.past_check}. {how_far(found.changed_days, found.measure)}" if found.changed_days else "")})


def judge_move(found: Detection, now: float, first: float) -> Comparison:
    return compare(now, [first], found.measure.min_change, found.measure.min_spread, 1)


def values_of(fact: Fact) -> dict[date, float]:
    return {date.fromisoformat(r["day"]): r["value"] for r in fact.result if r["value"] is not None}


def slow_or_lasting(dated: list[tuple[date, float]], measure: Measure) -> tuple[str | None, float | None, date | None]:
    """Has the number moved away from its oldest weeks, although today looks normal? Returns the kind, the old level, and from when a step lasts.

    A step has one level before and another one after it. A slow change goes on every week. Whichever fits the values better wins."""
    values = [value for _, value in dated]
    if len(values) < 2 * MIN_BEFORE_A_STEP + 1:
        return None, None, None
    before = median(values[:MIN_BEFORE_A_STEP])
    weekly = [b - a for a, b in zip(values, values[1:])]
    usual = median(weekly)
    spread = max(1.4826 * median(abs(w - usual) for w in weekly), measure.min_spread)
    change = values[-1] - before
    if round(abs(change), 6) < measure.min_change or round(abs(change) / spread, 6) <= MAX_SCORE:
        return None, None, None

    def off(part: list[float]) -> float:
        return sum(abs(value - median(part)) for value in part)
    places = range(MIN_BEFORE_A_STEP, len(values) - 1)          # at least two values after the step, today and one before
    step = min(places, key=lambda n: off(values[:n]) + off(values[n:]))
    after_line = [value - n * change / (len(values) - 2) for n, value in enumerate(values)]
    if off(values[:step]) + off(values[step:]) < off(after_line):
        return "lasting", median(values[:step]), dated[step][0]
    same_way = sum((w > 0) == (change > 0) for w in weekly if w)
    return ("slow", before, None) if same_way >= 0.75 * len(weekly) else (None, None, None)


def first_published(connector, log, metric: str, day: date, seen: dict[date, float], history: dict[date, float]) -> dict:
    """The past values as they were first published, and the days that have another number now. When the company keeps none: as FAULTLINE first saw them."""
    ask = getattr(connector, "published_history", None)     # a platform without such a record has no function for it
    fact = ask(metric, WEEKS * 7 + 1) if ask else None
    ids = [log.record(fact)] if fact else []
    rows = [row for row in fact.result if date.fromisoformat(row["day"]) < day] if fact else []
    own = not ask and any(d < day for d in seen)
    if own:
        rows = [{"day": d.isoformat(), "first": first, "now": history[d], "runs": 2} for d, first in sorted(seen.items()) if d < day]
    measure = measure_of(connector, metric, median(row["first"] for row in rows) if rows else None)
    changed = [ChangedDay(day=row["day"], first=rounded(row["first"], measure), now=rounded(row["now"], measure)) for row in rows
               if row["now"] is None or round(abs(row["now"] - row["first"]), 6) >= measure.past_change]
    if not rows:
        text = "Not possible: the platform keeps no record of the numbers it published earlier"
    elif not changed and max(row["runs"] for row in rows) < 2:
        text = "Not possible: only one run has published these days, so there is nothing earlier to compare with"
    else:
        text = f"{len(changed)} of {len(rows)} past days have another number than when {'FAULTLINE first saw them' if own else 'they were first published'}"
    if own and changed:
        ids.append(log.record(FirstSeen().fact(metric, seen, history)))
    if own and not changed:         # then the past is simply what the platform shows
        rows = []
    log.trace.rule("compare_past_days", metric=metric, limit=measure.past_change, days=len(seen) if own else len(rows), result=text)
    return {"past": {date.fromisoformat(row["day"]): row["first"] for row in rows}, "changed_days": changed, "past_check": text,
            "evidence_ids": ids}


def rounded(value: float | None, measure: Measure = PERCENT) -> float | None:
    return None if value is None else round(value, measure.digits)


def severity_share(change: float, expected: float | None, measure: Measure) -> float:
    """How big the change is on a scale from 0 to 100, so that one rule fits every kind of number."""
    if measure.kind == "percent":
        return abs(change)
    if measure.kind == "rate":
        return 100 * abs(change)
    return 100 * abs(change / expected) if expected else 100.0


def severity(affected_pct: float, priority_bad: int | None, priority_limit: int | None = None) -> str:
    """The connector sets the limit for priority records. priority_bad is None when they could not be counted."""
    many_priority = None not in (priority_bad, priority_limit) and priority_bad >= priority_limit
    if affected_pct >= 20 or many_priority:
        return "S1"
    return "S2" if affected_pct >= 5 else "S3"
