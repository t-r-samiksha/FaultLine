"""Incident memory: a solved incident becomes a test for every later change of the SQL.

A test is the kept copy of the affected day, the SQL and settings that were right, and the right result of every record. It is saved when the
cause was PROVEN and the repair was seen to work. It holds replaced record IDs and nothing private, because a copy with something private is never kept.

The data stay as they were on that day whenever the right SQL gives the right results on them. Otherwise a mistake that was only harmful together
with a change of the data would be missed. When the data themselves were wrong, they are repaired in the test."""
import gzip
import json
import shutil
import threading
from datetime import date, datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from faultline.copies import NoCopy, SavedCopy, size
from faultline.engine.chains import with_later
from faultline.engine.impact import same_number
from faultline.formats import Investigation, SeenBefore, VerdictType
from faultline.sandbox import SandboxError, pipeline_with
from faultline.security.masking import mask

MAX_SECONDS = 30        # for one run


class Kind(BaseModel):
    layer: str
    target: str


class Signature(BaseModel):
    """What an incident looked like, to notice a similar one."""
    first_wrong_step: str | None = None
    groups: list[tuple[str, str]] = []
    changes: list[Kind] = []


class Decided(BaseModel):
    active: bool
    name: str
    reason: str
    at: datetime


class Memory(BaseModel):
    """One solved incident. The page shows this. The data are in the files next to it."""
    incident_id: str
    platform: str
    title: str
    day: date
    causes: list[str]
    signature: Signature
    saved_at: datetime
    usable: bool = False                # False: only for "seen before". why_not says why
    why_not: str | None = None
    records: int = 0
    record_word: str = "records"        # what the company calls them
    wrong: int = 0                      # records that had a wrong result in the incident
    catches: list[str] = []             # steps whose SQL of that day was tried, and was caught
    data_repaired: bool = False         # the data of that day were wrong, so the test uses them repaired
    whole_copy: bool = False            # the affected day alone did not give the same results, so the other days are kept as well
    bytes: int = 0
    active: bool = True
    decisions: list[Decided] = []
    last_used: datetime | None = None


class Result(BaseModel):
    """One run of the pipeline, for one day."""
    numbers: dict[str, float | None] = {}
    past: dict[str, dict[date, float]] = {}
    records: dict[str, list[tuple[str | None, str, float | None]]] | None = None      # ID -> its rows. Two rows mean that it was counted twice
    step: str | None = None             # where it stopped, and what the database said
    error: str | None = None


def by_record(rows: list | None) -> dict | None:
    if rows is None:
        return None
    found = {}
    for row in rows:
        found.setdefault(str(row[0]), []).append((None if row[1] is None else str(row[1]), str(row[2]), float(row[3]) if len(row) > 3 and row[3] is not None else None))
    return {record: sorted(some, key=repr) for record, some in found.items()}


def same_rows(one: list | None, other: list | None) -> bool:
    return bool(one) == bool(other) and (not one or len(one) == len(other) and all(a[1] == b[1] and same_number(a[2], b[2]) for a, b in zip(one, other)))


def different(one: Result, other: Result) -> list[str]:
    """The records that do not have the same result in both runs."""
    if one.records is None or other.records is None:
        return []
    return sorted(record for record in {*one.records, *other.records} if not same_rows(one.records.get(record), other.records.get(record)))


def same(one: Result, other: Result, gaps: dict[str, float]) -> bool:
    """The same results for every record, and the same numbers. A run that stopped is only the same as one that stopped in the same way."""
    if one.error or other.error:
        return (one.step, one.error) == (other.step, other.error)
    return not different(one, other) and (one.records is None) == (other.records is None) and not moved_numbers(one, other, gaps)


def moved_numbers(one: Result, other: Result, gaps: dict[str, float]) -> list[str]:
    def far(name):
        a, b = one.numbers.get(name), other.numbers.get(name)
        return (a is None) != (b is None) or None not in (a, b) and abs(a - b) > gaps.get(name, 0)
    return [name for name in {**one.numbers, **other.numbers} if far(name)]


class Place:
    """A sandbox with one copy in it. Use it with `with`. source is a connector, or a kept copy, which looks like one."""

    def __init__(self, source, sandbox, tables: list[str], days: list[date], undos: dict, order: list[str], code: dict, metrics: dict, records: str, day: date):
        self.source, self.sandbox, self.tables, self.days, self.undos = source, sandbox, tables, days, undos
        self.order, self.code, self.metrics, self.records, self.day = order, code, metrics, records, day

    @classmethod
    def of_copy(cls, saved: SavedCopy, sandbox_url: str) -> "Place":
        return cls(saved, saved.open_sandbox(sandbox_url), list(saved.tables), [], saved.undos, saved.order, saved.code, saved.metrics, saved.records, saved.day)

    def __enter__(self):
        self.sandbox.__enter__()
        try:
            self.sandbox.load(self.source, self.tables, self.days)
            self.sandbox.load_needed(self.undos.values())
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.sandbox.__exit__(None, None, None)

    def run(self, on: set[str], change: dict[str, str] | None = None, pipeline: list[tuple[str, str]] | None = None) -> Result:
        """on: the changes that stay in place. change: other SQL for a step. pipeline: other SQL for all steps."""
        steps, repairs = pipeline_with(self.order, self.code, self.undos, on)
        steps = [(step, (change or {}).get(step, text)) for step, text in pipeline or steps]
        timer = threading.Timer(MAX_SECONDS, self.sandbox.stop)
        timer.start()
        try:
            histories, rows = self.sandbox.run(steps, repairs, self.metrics, self.records, self.day)
        except SandboxError as problem:
            return Result(step=problem.step, error=mask(problem.error or str(problem))[:300])
        finally:
            timer.cancel()
        return Result(numbers={name: history.get(self.day) for name, history in histories.items()}, records=by_record(rows),
                      past={name: {when: value for when, value in history.items() if when != self.day} for name, history in histories.items()})


class Saved:
    """The data of one test: a kept copy, and what was right and what was wrong on it."""

    def __init__(self, folder: Path, memory: Memory):
        self.memory, place = memory, folder / "memory" / memory.incident_id
        self.copy = SavedCopy(folder, memory.incident_id, place)
        with gzip.open(place / "results.gz", "rt", encoding="utf-8") as file:
            found = json.load(file)
        self.on, self.gaps = set(found["on"]), found["gaps"]
        self.right, self.broken = Result(**found["right"]), Result(**found["broken"])


def signature_of(report: Investigation) -> Signature:
    where, causes = report.location, report.verdict.cause_ids if report.verdict else []
    return Signature(first_wrong_step=where and where.first_bad_step, groups=[(s.field, s.value) for s in where.shared_by_affected] if where else [],
                     changes=[Kind(layer=s.layer.value, target=s.target) for s in report.suspects if s.suspect_id in causes])


class Memories:
    """One folder for each solved incident, in runs/memory. Nothing in it is ever deleted by FAULTLINE."""

    def __init__(self, runs: Path):
        self.runs, self.folder, self.writing = runs, runs / "memory", threading.Lock()

    def read(self, incident_id: str) -> Memory | None:
        try:
            return Memory.model_validate_json((self.folder / incident_id / "memory.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def all(self) -> list[Memory]:
        """The newest first."""
        found = [self.read(place.name) for place in sorted(self.folder.glob("INC-*"), reverse=True)] if self.folder.exists() else []
        return [memory for memory in found if memory]

    def write(self, memory: Memory) -> Memory:
        place = self.folder / memory.incident_id
        place.mkdir(parents=True, exist_ok=True)
        new = place / "memory.new"
        new.write_text(memory.model_dump_json(indent=2), encoding="utf-8")
        new.replace(place / "memory.json")
        return memory

    def used(self, incident_id: str) -> None:
        with self.writing:
            if memory := self.read(incident_id):
                self.write(memory.model_copy(update={"last_used": datetime.now(timezone.utc)}))

    def decide(self, incident_id: str, active: bool, name: str, reason: str) -> Memory | None:
        """A person retires a test, or uses it again. What was decided before stays in the list."""
        with self.writing:
            memory = self.read(incident_id)
            if memory is None or memory.active == active:
                return memory
            made = Decided(active=active, name=mask(name.strip()), reason=mask(reason.strip()), at=datetime.now(timezone.utc))
            return self.write(memory.model_copy(update={"active": active, "decisions": [*memory.decisions, made]}))


def remember(runs: Path, report: Investigation, sandbox_url: str) -> Memory | None:
    """Make a test of a solved incident. None when its cause was not proven. The caller has seen that the repair worked."""
    memories = Memories(runs)
    if not report.verdict or report.verdict.verdict != VerdictType.PROVEN or memories.read(report.incident_id):
        return None
    causes = [s for s in report.suspects if s.suspect_id in report.verdict.cause_ids]
    memory = Memory(incident_id=report.incident_id, platform=report.platform, title=report.story.headline if report.story and report.story.headline else report.incident_id,
                    day=report.detection.day, causes=[s.summary for s in causes], signature=signature_of(report), record_word=report.names.records if report.names else "records", saved_at=datetime.now(timezone.utc))
    place = memories.folder / report.incident_id
    try:
        build(runs, report, memory, place, sandbox_url)
        memory.usable = True
    except (NoCopy, SandboxError, OSError) as problem:
        shutil.rmtree(place, ignore_errors=True)        # only what build has just written
        memory.why_not = str(problem) if isinstance(problem, (NoCopy, SandboxError)) else f"The test could not be saved ({type(problem).__name__})"
    return memories.write(memory)


def build(runs: Path, report: Investigation, memory: Memory, place: Path, sandbox_url: str) -> None:
    whole = SavedCopy(runs, report.incident_id)
    gaps = {n.metric: n.measure.gap for n in [report.detection, *report.watched]}
    with Place.of_copy(whole, sandbox_url) as sandbox:
        right_on = set(whole.undos) - set(with_later(report.suspects, harmful(report)))
        right, broken = sandbox.run(right_on), sandbox.run(set(whole.undos))
        if right.error or same(right, broken, gaps):
            raise NoCopy("The kept copy does not show the incident any more, so it cannot be a test")
        on = state_for_tests(sandbox, report, right_on, right, gaps)
        tests = try_the_old_sql(sandbox, report, on, right, gaps)
    memory.data_repaired = on != set(whole.undos) - code_causes(whole, report)
    memory.catches, memory.records, memory.wrong = tests, len(right.records or {}), len(different(broken, right))
    day_only = whole.only_the_day()
    if day_only is not None:
        try:
            with Place.of_copy(day_only, sandbox_url) as sandbox:
                if not (same(sandbox.run(on), right, gaps) and same(sandbox.run(set(whole.undos)), broken, gaps)):
                    day_only = None
        except SandboxError:
            day_only = None
    kept = day_only or whole
    memory.whole_copy = day_only is None
    shutil.rmtree(place, ignore_errors=True)            # what an interrupted save has left. A finished one is never built again
    kept.save_to(place)
    with gzip.open(place / "results.gz", "wt", encoding="utf-8") as file:
        json.dump({"on": sorted(on), "gaps": gaps, "right": right.model_dump(mode="json", exclude={"past"}), "broken": broken.model_dump(mode="json", exclude={"past"})}, file)
    memory.bytes = size(place)


def harmful(report: Investigation) -> list[str]:
    """The causes and the smaller mistakes next to them. Only without all of them is every record right."""
    return report.verdict.cause_ids + ([i for harm in report.replay.also_harm for i in harm] if report.replay else [])


def code_causes(saved: SavedCopy, report: Investigation) -> set[str]:
    """The causes that were a new version of a step's SQL, with what was built on them."""
    return {i for i in with_later(report.suspects, harmful(report)) if i in saved.undos and saved.undos[i].version is not None}


def state_for_tests(sandbox: Place, report: Investigation, right_on: set[str], right: Result, gaps: dict) -> set[str]:
    """With only the SQL put right and the data as they were, are the results right? Then that is the test. Otherwise the data are repaired too."""
    as_it_was = set(sandbox.undos) - code_causes(sandbox.source, report)
    return as_it_was if as_it_was != right_on and same(sandbox.run(as_it_was), right, gaps) else right_on


def try_the_old_sql(sandbox: Place, report: Investigation, on: set[str], right: Result, gaps: dict) -> list[str]:
    """Does the test catch the SQL that caused this incident? The page says for which steps it does."""
    steps = sorted({sandbox.undos[i].name for i in code_causes(sandbox.source, report)})
    return [step for step in steps if not same(sandbox.run(on, {step: sandbox.code[step]}), right, gaps)]


def seen_before(runs: Path, report: Investigation) -> SeenBefore | None:
    """Two of three must be the same: the first wrong step, the group of records, the kind of change. It is a hint, and never evidence."""
    where, best = report.location, None
    for memory in Memories(runs).all():
        if memory.platform != report.platform or memory.incident_id == report.incident_id:
            continue
        before = memory.signature
        step = before.first_wrong_step if where and where.first_bad_step and where.first_bad_step == before.first_wrong_step else None
        groups = [(s.field, s.value) for s in where.shared_by_affected if (s.field, s.value) in before.groups] if where else []
        alike = [s for s in report.suspects if s.status != "dropped" and Kind(layer=s.layer.value, target=s.target) in before.changes]
        points = bool(step) + bool(groups) + bool(alike)
        if points >= 2 and (best is None or points > best[0]):
            best = points, SeenBefore(incident_id=memory.incident_id, title=memory.title, step=step, groups=[f"{field} = {value}" for field, value in groups],
                                      suspect_ids=[s.suspect_id for s in alike], causes=memory.causes)
    return best and best[1]
