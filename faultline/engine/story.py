"""Plain sentences for a person who does not program. Fixed templates, filled with the report's own values and the connector's own words."""
from faultline.engine.measure import plain
from faultline.formats import DetectionStatus, Investigation, Names, VerdictType

COUNT = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}


def number_word(count: int) -> str:
    return COUNT.get(count, str(count))


def names_of(connector) -> Names:
    words = connector.record_words
    return Names(**{key: words[key] for key in ("records", "good", "bad") if key in words}, titles=getattr(connector, "plain_names", None) or {})


def title_of(name: str, names: Names) -> str:
    """The connector's words. Without them "same_day_pct" becomes "Same day"."""
    text = names.titles.get(name) or name.removesuffix("_pct").replace("_", " ")
    return text[:1].upper() + text[1:]


def headline(run: Investigation) -> str:
    """What happened, in one sentence. It says only what was counted or found."""
    found, names = run.detection, run.names or Names()
    metric = title_of(found.metric, names)
    if found.status == DetectionStatus.NORMAL:
        return f"{metric} is normal"
    if found.status == DetectionStatus.UNCERTAIN:
        return f"{metric} cannot be judged yet"
    verdict = run.verdict.verdict if run.verdict else None
    if verdict == VerdictType.PROVEN and (damage := largest_damage(run, names)):
        return damage
    if verdict == VerdictType.NOT_CAUSED_BY_KNOWN_CHANGE:
        real = {check.real for check in run.checks if check.result == "supports" and check.finding == run.verdict.finding}
        if real == {True}:
            return f"The {names.records} really were {names.bad}"
        if real == {False}:
            return "The pipeline is right, but its source data is wrong"
        return f"{metric} is not normal, and no recorded change caused it"
    if verdict == VerdictType.PROVEN:
        return f"{metric} is {'missing' if found.actual is None else 'wrong'}, and a change caused it"
    state = "missing" if found.actual is None else "not normal"
    if verdict == VerdictType.SUPPORTED:
        return f"{metric} is {state}, and one change is the likely cause"
    if found.actual is not None and found.change:
        state = f"{'lower' if found.change < 0 else 'higher'} than normal"
    return f"{metric} is {state}, and the cause is not settled yet"


def largest_damage(run: Investigation, names: Names) -> str | None:
    """The largest group of records that a cause made wrong. Several answers give a range, as in the count itself."""
    if not run.impact or not run.impact.available:
        return None
    sets = [run.impact.groups] if run.impact.groups else [result.groups for result in run.impact.results]
    says = {"wrongly_bad": f"were counted as {names.bad}, but they were {names.good}", "wrongly_good": f"were counted as {names.good}, but they were {names.bad}",
            "missing": "are missing from the count", "wrong_value": "have a wrong value"}
    counts = {name: [sum(group.records for group in groups if group.name == name) for groups in sets] for name in says}
    name = max(counts, key=lambda each: max(counts[each], default=0))
    if not max(counts[name], default=0):
        return None
    low, high = plain(min(counts[name])), plain(max(counts[name]))
    return f"{low if low == high else f'{low} to {high}'} {names.records} {says[name]}"


def how_causes_work(run: Investigation) -> str | None:
    """Do the causes work together, or is each one a problem of its own? Both can happen at once."""
    if not run.replay or not run.replay.proven:
        return None
    sets = run.replay.cause_sets or [run.replay.cause_ids]
    if len(sets) == 1:
        return together(run, len(sets[0])) if len(sets[0]) > 1 else "One change broke the number. Without it, the number is right."
    text = f"{number_word(len(sets))} separate problems happened at the same time. Each one is enough to make the number wrong, so all of them must be repaired."
    pairs = [cause for cause in sets if len(cause) > 1]
    if pairs:
        text += f" {number_word(len(pairs))} of them needs several changes together." if len(pairs) == 1 else f" {number_word(len(pairs))} of them need several changes together."
    return text


def together(run: Investigation, count: int) -> str:
    text = f"{number_word(count)} changes broke the number together. Take back any one of them, and the number is normal."
    alone = [part for cause in (run.impact.causes if run.impact else []) for part in cause.alone]
    if alone and all(part.records == 0 for part in alone):
        return text + (" Neither did any harm alone." if count == 2 else " None of them did any harm alone.")
    harmful = [part for part in alone if part.records]
    if harmful:
        names = {s.suspect_id: s.summary for s in run.suspects}
        text += " " + " ".join(f"“{names[part.suspect_id]}” also does some damage alone: {part.records} records." for part in harmful)
    return text
