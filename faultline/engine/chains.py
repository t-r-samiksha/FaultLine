"""Changes of the same thing, one after another. An earlier one that was replaced must not come back to life in the sandbox.

Two changes are linked when the later one started from what the earlier one left. The value that is in force now belongs to the newest change
of such a chain. So a chain is tested as it is now or as it was before all of it, and is then stepped back from its newest change."""
from faultline.connectors.base import Undo
from faultline.formats import Suspect


def link_changes(suspects: list[Suspect], undos: dict[str, Undo]) -> dict[str, Undo]:
    """Note on each change which one replaced it. Returns the undos with the newest first, because that is the order to take changes back."""
    order = {s.suspect_id: number for number, s in enumerate(suspects)}
    in_time = sorted((s for s in suspects if s.suspect_id in undos), key=lambda s: (s.effective_at, order[s.suspect_id]))
    for number, suspect in enumerate(in_time):
        before = next((s for s in reversed(in_time[:number]) if s.replaced_by is None and same_thing(s, suspect, undos)), None)
        if before:
            before.replaced_by = suspect.suspect_id
    return {s.suspect_id: undos[s.suspect_id] for s in reversed(in_time)}


def same_thing(earlier: Suspect, later: Suspect, undos: dict[str, Undo]) -> bool:
    """Versions of one step always follow each other. For anything else the later change must name the value that the earlier one left,
    because two changes of one column can be about different records."""
    one, two = undos[earlier.suspect_id], undos[later.suspect_id]
    if one.version is not None and two.version is not None:
        return one.name == two.name and one.version < two.version
    return (one.version is two.version is None and earlier.target == later.target
            and bool(later.before_ref) and (earlier.after_ref or "").strip() == later.before_ref.strip())


def with_later(suspects: list[Suspect], ids: list[str]) -> list[str]:
    """These changes and every later change of the same things. Taking back a change takes back what was built on it."""
    after, found = {s.suspect_id: s.replaced_by for s in suspects}, set()
    for suspect_id in ids:
        while suspect_id and suspect_id not in found:
            found.add(suspect_id)
            suspect_id = after.get(suspect_id)
    return [s.suspect_id for s in suspects if s.suspect_id in found]


def with_earlier(suspects: list[Suspect], ids: set[str]) -> set[str]:
    """What is really in place when these changes are on. A later change stands on the earlier ones, whatever they were."""
    before, found = {s.replaced_by: s.suspect_id for s in suspects if s.replaced_by}, set()
    for suspect_id in ids:
        while suspect_id and suspect_id not in found:
            found.add(suspect_id)
            suspect_id = before.get(suspect_id)
    return found


def chains(suspects: list[Suspect], ids: list[str]) -> list[list[str]]:
    """The changes in groups of the same thing, each group oldest first. Most groups hold one change."""
    after = {s.suspect_id: s.replaced_by for s in suspects if s.suspect_id in ids and s.replaced_by in ids}
    groups = [[i] for i in ids if i not in after.values()]
    for group in groups:
        while group[-1] in after:
            group.append(after[group[-1]])
    return groups
