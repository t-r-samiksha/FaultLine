"""Plain sentences for a person who does not program. Fixed templates, filled with the report's own values and the connector's own words."""
from faultline.formats import Investigation

COUNT = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}


def number_word(count: int) -> str:
    return COUNT.get(count, str(count))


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
