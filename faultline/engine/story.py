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


def title_in(connector, name: str) -> str:
    return title_of(name, Names(titles=getattr(connector, "plain_names", None) or {}))


def headline(run: Investigation) -> str:
    """What happened, in one sentence. It says only what was counted or found."""
    found, names = run.detection, run.names or Names()
    metric = title_of(found.metric, names)
    if found.status == DetectionStatus.NORMAL:
        return f"{metric} is normal" + (", but past days have changed" if found.changed_days else "")
    if found.status == DetectionStatus.UNCERTAIN:
        return f"{metric} cannot be judged yet"
    verdict = run.verdict.verdict if run.verdict else None
    if verdict == VerdictType.PROVEN and (damage := all_damage(run, names)):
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


def all_damage(run: Investigation, names: Names) -> str | None:
    """Every record that a cause made wrong. Several answers give a range, as in the count itself."""
    if not run.impact or not run.impact.available:
        return None
    sets = [run.impact.groups] if run.impact.groups else [result.groups for result in run.impact.results]
    says = {"wrongly_bad": f"were counted as {names.bad}, but they were {names.good}", "wrongly_good": f"were counted as {names.good}, but they were {names.bad}",
            "missing": "are missing from the count", "wrong_value": "have a wrong value", "only_in_bad_run": "were counted, but should not be"}
    counts = {name: [sum(group.records for group in groups if group.name == name) for groups in sets] for name in says}
    found = sorted((name for name in says if max(counts[name], default=0)), key=lambda name: -max(counts[name]))
    if not found:
        return None
    if len(found) == 1:
        return f"{records_text(counts[found[0]], names)} {agree(counts[found[0]], says[found[0]])}"
    parts = [f"{span(counts[name])} {agree(counts[name], says[name])}" for name in found]
    return f"{span([sum(each) for each in zip(*counts.values())])} {names.records} have a wrong result: {', '.join(parts[:-1])}, and {parts[-1]}"


def agree(counts: list[int], text: str) -> str:
    """One record "was", several "were"."""
    if set(counts) != {1}:
        return text
    for many, one in (("were counted", "was counted"), ("they were", "it was"), ("are ", "is "), ("have ", "has ")):
        text = text.replace(many, one)
    return text


def records_text(counts: list[int], names: Names) -> str:
    """The connector only knows the word for several records."""
    return f"1 of the {names.records}" if set(counts) == {1} else f"{span(counts)} {names.records}"


def how_many(count: int, records: str, other: bool = False) -> str:
    """"1 of the other batches", because only the word for several records is known."""
    return f"1 of the {'other ' if other else ''}{records}" if count == 1 else f"{plain(count)} {'other ' if other else ''}{records}"


def no_number(name: str) -> str:
    """A number that the company gave no name is called "The number"."""
    return f"{name} is missing" if name == "The number" else f"{name} has no number"


def span(counts: list[int]) -> str:
    low, high = plain(min(counts)), plain(max(counts))
    return low if low == high else f"{low} to {high}"


def how_counts_add_up(run: Investigation) -> str | None:
    """One line, so that the reader can add up the counts of separate causes."""
    found = run.impact and run.impact.overlap
    if not found:
        return None
    two, records = len(run.impact.causes + run.impact.also) == 2, (run.names or Names()).records
    be, it = lambda count: "is" if count == 1 else "are", lambda count: "it" if count == 1 else "them"      # noqa: E731
    parts = [f"{plain(found.total)} {records} are wrong in total"]
    if n := found.several:
        why, who = ("both problems", "both counts include") if two else ("more than one problem", "more than one count includes")
        parts.append(f"{plain(n)} of them {be(n)} wrong because of {why}, so {who} {it(n)}")
    if n := found.only_together:
        why, who = ("both problems", "neither count includes") if two else ("several problems", "no count includes")
        parts.append(f"{plain(n)} of them {be(n)} wrong only because {why} came together, so {who} {it(n)}")
    if n := found.only_alone:
        parts.append(f"{plain(n)} {'other' if n == 1 else 'others'} would be wrong with one problem alone, but {be(n)} right with {'both' if two else 'all of them'}")
    return ". ".join(parts) + "."


def how_causes_work(run: Investigation) -> str | None:
    """Do the causes work together, or is each one a problem of its own? Both can happen at once."""
    if not run.replay or not run.replay.proven:
        return None
    sets = run.replay.cause_sets or [run.replay.cause_ids]
    if len(sets) == 1:
        if left := left_wrong(run):
            first = "One change broke the number. Without it, the number is normal again" if len(sets[0]) == 1 else f"{number_word(len(sets[0]))} changes broke the number together. Take back any one of them, and the number is normal"
            return f"{first}, but {left}."
        return together(run, len(sets[0])) if len(sets[0]) > 1 else "One change broke the number. Without it, the number is right."
    text = f"{number_word(len(sets))} separate problems happened at the same time. Each one is enough to make the number wrong, so all of them must be repaired."
    if left := left_wrong(run):
        text += f" After that the number is normal, but {left}."
    pairs = [cause for cause in sets if len(cause) > 1]
    if pairs:
        text += f" {number_word(len(pairs))} of them needs several changes together." if len(pairs) == 1 else f" {number_word(len(pairs))} of them need several changes together."
    return text


def left_wrong(run: Investigation) -> str | None:
    """What stays wrong when only the causes are repaired. None when that repairs everything."""
    harm = [i for part in run.replay.also_harm for i in part] if run.replay else []
    return still_wrong(run, harm, run.impact.left_wrong if run.impact else 0) if harm else None


def still_wrong(run: Investigation, harm: list[str], count: int | None, at_least: bool = False) -> str:
    """The same sentence for the report, the fix and the recovery check."""
    records, names = (run.names or Names()).records, {s.suspect_id: s.summary for s in run.suspects}
    many = f"{'at least ' if at_least else ''}{plain(count)} {records} are" if count and count > 1 else f"1 of the {records} is" if count else f"some {records} may be"
    return f"{many} still wrong because of {' and '.join(f'“{names.get(i, i)}”' for i in harm)}"


def what_else_did_harm(run: Investigation) -> list[str]:
    """One line for each smaller mistake, for the top of the page."""
    if not run.replay or not run.replay.proven:
        return []
    names, counts = {s.suspect_id: s.summary for s in run.suspects}, {tuple(part.cause_ids): part.records for part in (run.impact.also if run.impact else [])}
    return [" + ".join(names[i] for i in harm) + (f": {records_text([counts[tuple(harm)]], run.names or Names())}" if tuple(harm) in counts else "") for harm in run.replay.also_harm]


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
