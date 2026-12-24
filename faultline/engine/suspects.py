"""List every recent change, and drop those that cannot be the cause."""
import re
from datetime import date, datetime, time, timedelta, timezone

from faultline.connectors.base import Undo
from faultline.engine.detect import same_weekdays
from faultline.formats import Layer, Location, Suspect, SuspectStatus

LOOK_BACK = timedelta(days=7)
CLOCK_MARGIN = timedelta(hours=1)
DATA_LAYERS = {Layer.NETWORK, Layer.SOURCE}
# A change of these kinds names the thing it changed. For the others we may not be able to tell.
NAMED_LAYERS = DATA_LAYERS | {Layer.CODE, Layer.SCHEMA}


def list_suspects(connector, log, metric: str, day: date, location: Location,
                  lineage: list[list[str]], steps: list[str]) -> tuple[list[Suspect], dict[str, Undo]]:
    """lineage holds pairs of [input, step], in any stored version. steps are those that feed the metric."""
    sources = {source for source, step in lineage if step in steps} - set(steps)
    upstream = sources | set(steps)
    unrelated = {name for pair in lineage for name in pair} - upstream
    inventory = connector.components()
    inventory_id = log.record(inventory)
    # A record that only grows cannot change an earlier result, so writing to one makes nothing suspicious.
    history = set(getattr(connector, "history_tables", ()))
    components = {row["name"]: [table for table in row["can_alter"] if table not in history] for row in inventory.result}
    start = datetime.combine(day, time(), timezone.utc)
    fact = connector.changes(start - LOOK_BACK, start + timedelta(days=2))
    changes_id = log.record(fact)

    group = location.shared_by_affected[0] if location.shared_by_affected else None
    first = connector.first_bad_at(metric, day, group and group.field, group and group.value)
    first_id = log.record(first)
    first_bad = first.result[0]["first_bad_at"] if first.result else None
    first_bad = datetime.fromisoformat(first_bad) if first_bad else None
    location.first_bad_at, location.first_bad_evidence = first_bad, first_id
    location.evidence_ids += [changes_id, first_id, inventory_id]     # cited even when nothing changed

    suspects, undos = [], {}
    for number, change in enumerate(fact.result, start=1):
        suspect = Suspect(
            suspect_id=f"SUS-{number:02d}", change_ref=change["ref"], summary=change["summary"],
            layer=change["layer"], target=change["target"], effective_at=change["effective_at"],
            before_ref=change["before_ref"], after_ref=change["after_ref"],
            feeds_metric=feeds(change, upstream), replayable=False, evidence_ids=[changes_id])
        suspects.append(suspect)
        suspect.could_alter, suspect.could_alter_reason, suspect.would_settle = could_alter(change, sources, set(steps), unrelated, components)
        suspect.evidence_ids.append(inventory_id)
        log.trace.rule("could_alter_data", suspect_id=suspect.suspect_id, result=suspect.could_alter,
                       reason=suspect.could_alter_reason)
        if suspect.layer in DATA_LAYERS and first_bad:
            suspect.evidence_ids.append(first_id)
        suspect.reason = reason_to_drop(suspect, change, first_bad)
        log.trace.rule("drop_suspect", suspect_id=suspect.suspect_id, result=bool(suspect.reason), reason=suspect.reason)
        if suspect.reason:
            suspect.status = SuspectStatus.DROPPED
            continue
        undo, why_not, undo_fact = connector.undo(change, same_weekdays(day) + [day])
        if undo_fact:
            suspect.evidence_ids.append(log.record(undo_fact))
        if undo and undo.name not in upstream:
            undo, why_not = None, f"The pipeline does not read {undo.name}, so undoing it there changes nothing"
        if undo:
            suspect.replayable, suspect.undo = True, undo.label
            undos[suspect.suspect_id] = undo
        else:
            suspect.reason = why_not
    return suspects, undos


def could_alter(change: dict, sources: set[str], steps: set[str], unrelated: set[str],
                components: dict[str, list[str]]) -> tuple[bool, str, str | None]:
    """Could this change alter the source data or the calculation? Decided from its target, never its summary.

    Also says why, and what information would settle it."""
    target = change["target"]
    if change["ran"] is False:
        return False, "this version was not used by the run that produced the number", None
    named = set(re.split(r"[./]", target))
    if named & (sources | steps):
        settle = (f"A copy of {target} from before the change, or the sender's own record of what it sent"
                  if change.get("layer") in DATA_LAYERS else f"What {target} was before the change")
        return True, f"{', '.join(sorted(named & (sources | steps)))} feeds the number", settle
    if named & unrelated:
        return False, f"{target} does not feed the number", None
    if target not in components:
        return True, f"{target} is not in the system inventory, so we cannot tell what it touches", \
            f"What {target} can write to, as an entry in the system inventory"
    # The sandbox rebuilds the steps from the sources, so writing to a step's table cannot explain its result.
    risky = sorted(set(components[target]) - steps - unrelated)
    if risky:
        return True, f"{target} can alter {', '.join(risky)}", f"What {target} wrote to {', '.join(risky)} after the change"
    return False, f"{target} cannot alter the source data", None


def feeds(change: dict, upstream: set[str]) -> bool | None:
    """Does the change touch something that feeds the metric? None when we cannot tell."""
    if set(re.split(r"[./]", change["target"])) & upstream:
        return True
    return False if change["layer"] in NAMED_LAYERS else None


def reason_to_drop(suspect: Suspect, change: dict, first_bad: datetime | None) -> str | None:
    if suspect.feeds_metric is False:
        return "Nothing that feeds the number uses this"
    if change.get("clean"):
        return "Its records break no data rule"
    if change["ran"] is False:
        return "This version was not used by the run that produced the number"
    # Only for new data. New code, or data that rewrites earlier records, can come later and still be the cause.
    if suspect.layer in DATA_LAYERS and not change.get("rewrites") and first_bad and suspect.effective_at > first_bad + CLOCK_MARGIN:
        return "It took effect after the first bad record"
    return None
