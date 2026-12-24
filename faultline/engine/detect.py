"""Decide whether the latest number is a real incident. Plain maths, no platform knowledge."""
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from faultline.formats import Detection, DetectionStatus

WEEKS = 8
MIN_PAST_VALUES = 4
MAX_SCORE = 4
MIN_CHANGE = 2.0        # percentage points
MIN_SPREAD = 0.5        # percentage points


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
            floor: float = MIN_SPREAD) -> Comparison:
    """How unusual is today? The median ignores a few odd days in the past."""
    if len(past) < MIN_PAST_VALUES:
        return Comparison(None)
    expected = median(past)
    spread = max(1.4826 * median(abs(v - expected) for v in past), floor)
    change = today - expected
    score = abs(change) / spread
    # Rounding stops 1.9999999 from being treated differently from 2.
    abnormal = round(score, 6) > MAX_SCORE and round(abs(change), 6) >= min_change
    return Comparison(abnormal, expected, change, score)


def detect(connector, log, metric: str) -> Detection:
    fact = connector.metric_history(metric, WEEKS * 7 + 1)
    evidence_id = log.record(fact)
    if not fact.result:
        raise ValueError(f"No values found for {metric}")
    day = max(date.fromisoformat(r["day"]) for r in fact.result)
    history = {date.fromisoformat(r["day"]): r["value"] for r in fact.result if r["value"] is not None}
    past = [history[d] for d in same_weekdays(day) if d in history]
    if day not in history:      # a missing number is a problem itself, so never use an older one instead
        log.trace.rule("missing_number", metric=metric, day=day, result=DetectionStatus.INCIDENT)
        return Detection(status=DetectionStatus.INCIDENT, metric=metric, day=day, actual=None,
                         expected=rounded(median(past)) if past else None, evidence_ids=[evidence_id])
    result = compare(history[day], past)
    status = {None: DetectionStatus.UNCERTAIN, True: DetectionStatus.INCIDENT,
              False: DetectionStatus.NORMAL}[result.abnormal]
    log.trace.rule("compare_with_past", metric=metric, day=day, actual=history[day], expected=rounded(result.expected),
                   change=rounded(result.change), score=rounded(result.score),
                   limits={"score": MAX_SCORE, "change": MIN_CHANGE}, result=status)
    return Detection(status=status, metric=metric, day=day, actual=history[day],
                     expected=rounded(result.expected), change=rounded(result.change),
                     score=rounded(result.score), evidence_ids=[evidence_id])


def rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def severity(affected_pct: float, priority_bad: int | None, priority_limit: int | None = None) -> str:
    """The connector sets the limit for priority records. priority_bad is None when they could not be counted."""
    many_priority = None not in (priority_bad, priority_limit) and priority_bad >= priority_limit
    if affected_pct >= 20 or many_priority:
        return "S1"
    return "S2" if affected_pct >= 5 else "S3"
