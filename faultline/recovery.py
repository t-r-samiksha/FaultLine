"""Has an incident recovered? FAULTLINE looks at every new pipeline run and does not ask how the company repaired it.

It compares the company's real results with the healed copy: the run in which the causes were undone. Only the results count.
An approved fix has a stricter check of its own, in fixes.py."""
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from faultline.engine.chains import with_later
from faultline.engine.detect import compare_with, values_of
from faultline.engine.measure import day_text, show
from faultline.engine.story import still_wrong, title_in
from faultline.formats import Healed, Investigation

LOOK_AT = 20        # the newest incidents that are not over


class State(BaseModel):
    incident_id: str
    result: Literal["resolved", "partly", "not_recovered"]     # partly: the number is normal, but a smaller mistake is still there
    text: str
    run_key: str                    # the pipeline run that was judged
    at: datetime
    shown: str                      # the number now, for the day of the incident
    right: str | None = None        # the number on the healed copy
    records_compared: bool = False


def healed(run: Investigation, results: dict, histories: dict) -> Healed | None:
    """What the pipeline gives with the causes undone and everything else in place. Only totals, no records."""
    if not run.verdict or run.verdict.verdict != "PROVEN" or not results:
        return None
    key = max(results, key=len) - set(with_later(run.suspects, run.verdict.cause_ids))
    small = [i for harm in run.replay.also_harm for i in harm] or [i for item in run.replay.also_moved for i in item.suspect_ids] if run.replay else []
    found = totals(run, key, results, histories)
    if found and small:
        rest = key - set(with_later(run.suspects, small))       # when several small changes were only undone one by one, use the run without any change
        found.without_small = totals(run, rest if rest in results else min(results, key=len), results, histories)
    return found


def totals(run: Investigation, on: frozenset, results: dict, histories: dict) -> Healed | None:
    if on not in results or on not in histories:
        return None
    day = run.detection.day
    return Healed(numbers={name: history[day] for name, history in histories[on].items() if day in history}, counts=None if results[on] is None else counted(
        [{"priority": row[1], "result": row[2], "records": 1} for row in results[on]]))


def counted(rows: list[dict]) -> list[dict]:
    total = Counter()
    for row in rows:
        total[(row["priority"], row["result"])] += row["records"]
    return [{"priority": priority, "result": result, "records": number} for (priority, result), number in sorted(total.items(), key=str)]


def judge(connector, report: Investigation, run_key: str) -> State | None:
    """None when this incident cannot be judged from its results."""
    found = report.detection
    numbers = {n.metric: n for n in [found, *report.watched]}
    history = {name: values_of(connector.metric_history(name, 57)) for name in numbers}
    now = {name: days.get(found.day) for name, days in history.items()}
    about = {"incident_id": report.incident_id, "run_key": run_key, "at": datetime.now(timezone.utc), "shown": show(now[found.metric], found.measure)}
    title = title_in(connector, found.metric)
    if report.healed is None:
        return judge_missing(report, history[found.metric], about, title)
    first, right = (copy and compare(connector, report, copy, now, about, title) for copy in (report.healed, report.healed.without_small))
    if right is None:
        return first
    if right.result == "resolved":
        return right.model_copy(update={"text": right.text.replace("the healed copy", "the copy without the smaller mistake")})
    normal = all(now[n.metric] is not None and compare_with(n, now[n.metric], n.past or history[n.metric]).abnormal is False for n in [found, *report.watched])
    if not normal:
        return first if first.result != "resolved" else right
    harm = [i for part in report.replay.also_harm for i in part] or [i for item in report.replay.also_moved for i in item.suspect_ids]
    exact = first.result == "resolved" and report.impact is not None and report.impact.left_wrong > 0
    count = report.impact.left_wrong if exact else different_counts(connector, report, report.healed.without_small)
    return right.model_copy(update={"result": "partly", "text": f"The number is normal again, but {still_wrong(report, harm, count, at_least=not exact)}"})


def different_counts(connector, report: Investigation, copy: Healed) -> int:
    """At least so many records do not have the result that they have on the copy. Only totals are known, so it can be more."""
    ask = getattr(connector, "result_counts", None)
    if not ask or copy.counts is None:
        return 0
    live, there = ({(row["priority"], row["result"]): row["records"] for row in some} for some in (counted(ask(report.detection.day).result), copy.counts))
    return sum(abs(live.get(key, 0) - there.get(key, 0)) for key in {*live, *there}) // 2


def compare(connector, report: Investigation, copy: Healed, now: dict[str, float | None], about: dict, title: str) -> State:
    """The company's results next to one copy. It may also have repaired a smaller mistake that the first copy still has."""
    found, right = report.detection, copy.numbers
    numbers = {n.metric: n for n in [found, *report.watched]}
    about = about | {"right": show(right.get(found.metric), found.measure)}
    wrong = [name for name, value in right.items() if now.get(name) is None or abs(now[name] - value) > numbers[name].measure.gap]
    if wrong:
        shown = "has no number" if now[wrong[0]] is None else f"shows {show(now[wrong[0]], numbers[wrong[0]].measure)}"
        return State(result="not_recovered", **about, text=f"After the newest pipeline run, {title_in(connector, wrong[0])} {shown} for {day_text(found.day)}. "
                                                           f"The healed copy shows {show(right[wrong[0]], numbers[wrong[0]].measure)}")
    first = f"{title} shows {about['shown']} for {day_text(found.day)}, as on the healed copy"
    ask, words = getattr(connector, "result_counts", None), connector.record_words
    rows = ask(found.day).result if ask and copy.counts is not None else None
    if not rows:
        return State(result="resolved", **about, text=f"{first}. Only the number was checked, not each of the {words['records']}")
    live, there = ({(row["priority"], row["result"]): row["records"] for row in some} for some in (counted(rows), copy.counts))
    if sum(live.values()) != sum(there.values()):
        return State(result="resolved", **about, text=f"{first}. The number of {words['records']} has changed since then, so only the number was checked")
    if differ := sum(abs(live.get(key, 0) - there.get(key, 0)) for key in {*live, *there}) // 2:
        return State(result="not_recovered", **about, records_compared=True, text=f"The number looks right, but at least {differ} {words['records']} do not have the result that they have on the healed copy")
    return State(result="resolved", **about, records_compared=True, text=f"{first}, and as many {words['records']} are {words['good']} and {words['bad']} as there")


def judge_missing(report: Investigation, history: dict[date, float], about: dict, title: str) -> State | None:
    """A number that was missing, without a proven cause. There is no healed copy, so only its return can be seen."""
    found = report.detection
    if found.actual is not None or found.status != "incident":
        return None
    if (value := history.get(found.day)) is None:
        return State(result="not_recovered", **about, text=f"{title} still has no number for {day_text(found.day)}")
    near = compare_with(found, value, found.past or history).abnormal is False
    return State(result="resolved" if near else "not_recovered", **about,
                 text=f"{title} has a number again for {day_text(found.day)}: {about['shown']}" + ("" if near else f". Normal is {show(found.expected, found.measure)}, so look at the new incident"))


class States:
    """One small file for each incident, in runs/recovery."""

    def __init__(self, runs: Path):
        self.folder = runs / "recovery"

    def read(self, incident_id: str) -> State | None:
        try:
            return State.model_validate_json((self.folder / f"{incident_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, state: State) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{state.incident_id}.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")


def look_at_all(connector, reports: list[Investigation], states: States) -> list[State]:
    """Judge the newest incidents that are not over against the newest pipeline run. Each run is judged once."""
    newest, made = connector.last_run(), []
    if newest is None or not newest.finished:
        return []
    for report in reports[:LOOK_AT]:
        before = states.read(report.incident_id)
        if report.run_key in (None, newest.key) or before and (before.result == "resolved" or before.run_key == newest.key):
            continue
        if state := judge(connector, report, newest.key):
            states.save(state)
            made.append(state)
    return made
