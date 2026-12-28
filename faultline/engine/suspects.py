"""List every recent change, and drop those that cannot be the cause. Then add older changes that may have slept until now."""
import re
from datetime import date, datetime, time, timedelta, timezone

from faultline.connectors.base import Undo
from faultline.engine.chains import link_changes
from faultline.engine.detect import compare_days, same_weekdays
from faultline.formats import Commit, Detection, Layer, Location, Suspect, SuspectStatus

LOOK_BACK = timedelta(days=7)
LOOK_BACK_FURTHER = timedelta(days=30)      # for changes to the same steps that were harmless when they were made
LOOK_BACK_FOR_A_NOTE = timedelta(days=90)   # only for changes that a person pointed to
FAR_AHEAD = timedelta(days=3650)            # a change with a later time than the newest run. Its time may be wrong, so it is not left out
CLOCK_MARGIN = timedelta(hours=1)
DATA_LAYERS = {Layer.NETWORK, Layer.SOURCE}
# A change of these kinds names the thing it changed. For the others we may not be able to tell.
NAMED_LAYERS = DATA_LAYERS | {Layer.CODE, Layer.SCHEMA}


def list_suspects(connector, log, metric: str, day: date, location: Location,
                  lineage: list[list[str]], steps: list[str], noted: tuple = (), found: Detection | None = None) -> tuple[list[Suspect], dict[str, Undo]]:
    """lineage holds pairs of [input, step], in any stored version. steps are those that feed the metric.
    found says since when a problem has lasted, if not since `day`, and which days are normal.
    noted holds change IDs that a person pointed to. They are tested like the others, however old they are."""
    sources = {source for source, step in lineage if step in steps} - set(steps)
    upstream = sources | set(steps) if lineage else None     # without any lineage we cannot tell what feeds the number
    unrelated = {name for pair in lineage for name in pair} - (upstream or set())
    inventory = connector.components()
    inventory_id = log.record(inventory)
    # A record that only grows cannot change an earlier result, so writing to one makes nothing suspicious.
    history = set(getattr(connector, "history_tables", ()))
    components = {row["name"]: [table for table in row["can_alter"] if table not in history] for row in inventory.result}
    began, days = found.since if found and found.since else day, (compare_days(found) if found else same_weekdays(day)) + [day]
    start = datetime.combine(began, time(), timezone.utc)
    changes, changes_ids = read_changes(connector, log, start - LOOK_BACK, datetime.combine(day, time(), timezone.utc) + timedelta(days=2))

    end = datetime.combine(day, time(), timezone.utc) + timedelta(days=2)
    ahead, ahead_ids = read_changes(connector, log, end, end + FAR_AHEAD, only_if_any=True)
    changes, changes_ids, wrong_time = changes + ahead, changes_ids + ahead_ids, {change["ref"] for change, _ in ahead}

    group = location.shared_by_affected[0] if location.shared_by_affected else None
    first = connector.first_bad_at(metric, began, group and group.field, group and group.value)
    first_id = log.record(first)
    first_bad = first.result[0]["first_bad_at"] if first.result else None
    first_bad = datetime.fromisoformat(first_bad) if first_bad else None
    if first_bad and first_bad.tzinfo is None:      # a column without a time zone. The guide says that it is read as UTC
        first_bad = first_bad.replace(tzinfo=timezone.utc)
    location.first_bad_at, location.first_bad_evidence = first_bad, first_id
    location.evidence_ids += [*changes_ids, first_id, inventory_id]     # cited even when nothing changed

    suspects, undos = [], {}
    for number, (change, changes_id) in enumerate(changes, start=1):
        suspect = Suspect(
            suspect_id=f"SUS-{number:02d}", change_ref=change["ref"], summary=change["summary"],
            layer=change["layer"], target=change["target"], effective_at=change["effective_at"],
            before_ref=change["before_ref"], after_ref=change["after_ref"],
            feeds_metric=feeds(change, upstream), replayable=False, evidence_ids=[changes_id], system=change.get("system"))
        suspects.append(suspect)
        suspect.could_alter, suspect.could_alter_reason, suspect.would_settle = could_alter(change, sources, set(steps), unrelated, components)
        suspect.evidence_ids.append(inventory_id)
        log.trace.rule("could_alter_data", suspect_id=suspect.suspect_id, result=suspect.could_alter,
                       reason=suspect.could_alter_reason)
        if suspect.layer in DATA_LAYERS and first_bad:
            suspect.evidence_ids.append(first_id)
        suspect.reason = reason_to_drop(suspect, change, None if change["ref"] in wrong_time else first_bad)
        log.trace.rule("drop_suspect", suspect_id=suspect.suspect_id, result=bool(suspect.reason), reason=suspect.reason)
        if suspect.reason:
            suspect.status = SuspectStatus.DROPPED
            continue
        undo, why_not, undo_fact = connector.undo(change, days)
        if undo_fact:
            suspect.evidence_ids.append(log.record(undo_fact))
        if undo and upstream is not None and not is_read(undo, upstream):
            undo, why_not = None, f"The pipeline does not read {undo.name}, so undoing it there changes nothing"
        if undo:
            suspect.replayable, suspect.undo = True, undo.label
            undos[suspect.suspect_id] = undo
        else:
            suspect.reason = why_not
        if change["ref"] in wrong_time:
            suspect.reason = ". ".join(filter(None, (suspect.reason, "We do not know when it was really made, because its recorded time is in the future")))
    add_older(connector, log, suspects, undos, start, upstream, days, set(noted))
    undos = link_changes(suspects, undos)
    log.trace.rule("same_thing", replaced={s.suspect_id: s.replaced_by for s in suspects if s.replaced_by})
    link_commits(connector, log, suspects)
    return suspects, undos


def read_changes(connector, log, since: datetime, until: datetime, only_if_any: bool = False) -> tuple[list[tuple[dict, str]], list[str]]:
    """Every change with the evidence that names it. Each system of the company gives its own list, and so its own evidence."""
    facts = [connector.changes(since, until), *getattr(connector, "other_changes", lambda *_: [])(since, until)]
    if only_if_any:
        facts = [fact for fact in facts if fact.result]
    ids = [log.record(fact) for fact in facts]
    for fact in facts:
        if (error := fact.why_empty()) and (text := f"The list of changes could not be read: {error}") not in log.changes_not_read:
            log.changes_not_read.append(text)
    return [(change, evidence_id) for fact, evidence_id in zip(facts, ids) for change in fact.result], ids


def link_commits(connector, log, suspects: list[Suspect]) -> None:
    """Who wrote the SQL of each change, when and why. This never decides anything: only replay shows what a change does."""
    ask = getattr(connector, "code_behind", None)
    for suspect in suspects if ask else ():
        if suspect.layer != Layer.CODE or suspect.status == SuspectStatus.DROPPED:
            continue
        fact = ask({"ref": suspect.change_ref, "layer": "code", "target": suspect.target, "before_ref": suspect.before_ref, "after_ref": suspect.after_ref})
        if fact:
            evidence_id = log.record(fact)
            saved = next(e for e in log.run.evidence if e.evidence_id == evidence_id)       # masked
            suspect.commit = Commit(**saved.result[0], evidence_id=evidence_id)


def add_older(connector, log, suspects: list[Suspect], undos: dict[str, Undo], start: datetime, upstream: set[str] | None, days: list[date],
              noted: set[str]) -> None:
    """Changes from 7 to 30 days ago that touch what feeds the number. Each was harmless when it was made, because the number
    was still right a week ago. A newer change may have made it harmful."""
    known = {s.change_ref for s in suspects}
    since, until = start - (LOOK_BACK_FOR_A_NOTE if noted - known else LOOK_BACK_FURTHER), start - LOOK_BACK
    facts = [connector.changes(since, until), *getattr(connector, "other_changes", lambda *_: [])(since, until)]
    recent = lambda row: datetime.fromisoformat(row["effective_at"]) >= start - LOOK_BACK_FURTHER       # noqa: E731
    rows = [(row, fact) for fact in facts for row in fact.result if row["ref"] not in known and (row["ref"] in noted or (
        recent(row) and feeds(row, upstream) and row["ran"] is not False and not row.get("clean")))]
    log.trace.rule("older_changes", found=sum(len(fact.result) for fact in facts), touch_the_same_steps=[row["ref"] for row, _ in rows])
    ids = {id(fact): log.record(fact) for fact in facts if any(fact is used for _, used in rows)}
    for number, (change, fact) in enumerate(rows, start=len(suspects) + 1):
        suspect = Suspect(suspect_id=f"SUS-{number:02d}", change_ref=change["ref"], summary=change["summary"], layer=change["layer"],
                          target=change["target"], effective_at=change["effective_at"], before_ref=change["before_ref"],
                          after_ref=change["after_ref"], feeds_metric=feeds(change, upstream), older=True, replayable=False,
                          from_note=change["ref"] in noted, evidence_ids=[ids[id(fact)]], system=change.get("system"))
        undo, why_not, undo_fact = connector.undo(change, days)
        if undo_fact:
            suspect.evidence_ids.append(log.record(undo_fact))
        if undo and (upstream is None or is_read(undo, upstream)):
            suspect.replayable, suspect.undo, undos[suspect.suspect_id] = True, undo.label, undo
        else:
            suspect.reason = why_not or f"The pipeline does not read {undo.name}"
        log.trace.rule("drop_suspect", suspect_id=suspect.suspect_id, result=bool(suspect.reason), reason=suspect.reason)
        suspects.append(suspect)


def could_alter(change: dict, sources: set[str], steps: set[str], unrelated: set[str],
                components: dict[str, list[str]]) -> tuple[bool, str, str | None]:
    """Could this change alter the source data or the calculation? Decided from its target, never its summary.

    Also says why, and what information would settle it."""
    target = change["target"]
    if change["ran"] is False:
        return False, "this version was not used by the run that produced the number", None
    if change.get("fills") == []:
        return False, f"the system that {target} belongs to says that it changes nothing the pipeline reads", None
    if touched := named_tables(change, sources | steps):
        settle = (f"A copy of {target} from before the change, or the sender's own record of what it sent"
                  if change.get("layer") in DATA_LAYERS else f"What {target} was before the change")
        return True, f"{', '.join(sorted(touched))} feeds the number", settle
    if named_tables(change, unrelated):
        return False, f"{target} does not feed the number", None
    if target not in components:
        return True, f"{target} is not in the system inventory, so we cannot tell what it touches", \
            f"What {target} can write to, as an entry in the system inventory"
    # The sandbox rebuilds the steps from the sources, so writing to a step's table cannot explain its result.
    risky = sorted(set(components[target]) - steps - unrelated)
    if risky:
        return True, f"{target} can alter {', '.join(risky)}", f"What {target} wrote to {', '.join(risky)} after the change"
    return False, f"{target} cannot alter the source data", None


def names_of(change: dict) -> set[str]:
    """What the change touches: the names in its target and, for another system, the source tables that this system fills."""
    return set(re.split(r"[./]", change["target"])) | set(change.get("fills") or ())


def named_tables(change: dict, tables: set[str]) -> set[str]:
    """Which of these tables the change names. A name that two schemas have, such as ops.orders, is meant when its schema is there too.
    If the target says only orders, it could be either, so neither is ruled out."""
    named, target = names_of(change), change["target"]
    found = named & tables
    for table in tables - found:
        schema, dot, plain = table.rpartition(".")
        if dot and plain in named and (f"{schema}.{plain}" in target or not re.search(rf"\w[./]{re.escape(plain)}\b", target)):
            found.add(table)
    return found


def is_read(undo: Undo, upstream: set[str]) -> bool:
    """Does the pipeline read what this undo changes? The table of a setting may be named with its schema although one schema has it."""
    return undo.name in upstream or (undo.version is None and undo.name.rpartition(".")[2] in upstream)


def feeds(change: dict, upstream: set[str] | None) -> bool | None:
    """Does the change touch something that feeds the metric? None when we cannot tell."""
    if upstream is None:
        return None
    if named_tables(change, upstream):
        return True
    if change.get("fills") == []:
        return False
    return False if change["layer"] in NAMED_LAYERS else None


def reason_to_drop(suspect: Suspect, change: dict, first_bad: datetime | None) -> str | None:
    if suspect.feeds_metric is False:
        return "Nothing that feeds the number uses this"
    if change.get("clean"):
        return "Its records break no data rule"
    if change["ran"] is False:
        return "This version was not used by the run that produced the number"
    # Only for new data. New code, data that rewrites earlier records, and a change that was logged late can come later and
    # still be the cause. The connector says which data changes those are.
    if suspect.layer in DATA_LAYERS and not change.get("rewrites") and first_bad and suspect.effective_at > first_bad + CLOCK_MARGIN:
        return "It took effect after the first bad record"
    return None
