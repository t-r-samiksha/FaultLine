""""Try it": a person switches changes on and off, and the sandbox really runs the pipeline each time, on the copy that was kept.

It shows the proof again. It never changes the verdict or the evidence. Its results are kept apart, in runs/tries, as tested by a person."""
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from faultline.copies import NoCopy, SavedCopy, fingerprint
from faultline.engine.chains import with_earlier, with_later
from faultline.engine.example import Example, example_of
from faultline.engine.impact import wrong_records
from faultline.engine.measure import show
from faultline.engine.replay import Runner
from faultline.formats import Investigation, ReplayOutcome, SuspectStatus
from faultline.memory import harmful
from faultline.sandbox import SandboxError, pipeline_with
from faultline.security.masking import mask

MAX_SECONDS = 30        # for one choice
IDLE_SECONDS = 300      # after this, the sandbox is given back


class CannotTry(Exception):
    """The choice cannot be run. The message says why."""


class Switch(BaseModel):
    """A change that can be undone."""
    suspect_id: str
    change_ref: str
    summary: str
    is_cause: bool
    also_harm: bool = False         # not the cause, but records are wrong because of it
    older: bool
    built_on: str | None = None     # the change that must stay on while this one is on
    carries: str | None = None      # the change that must be off before this one can be turned off


class Tried(BaseModel):
    on: list[str]
    value: float | None
    shown: str
    is_bad: bool | None             # None: it could not be judged
    error: str | None = None
    broken_step: str | None = None  # the first step whose result is not as it is with the causes undone
    stopped_step: str | None = None
    wrong: int | None = None        # records with a wrong result. None when there is no proven cause to compare with
    example: Example | None = None
    seconds: float
    at: datetime
    earlier: bool = False           # it was run before, and not again now


class Tries(BaseModel):
    """Everything a person tried on one copy."""
    copy_made: str
    runs: list[Tried] = Field(default_factory=list)


def switches(report: Investigation, undos) -> list[Switch]:
    after = {s.replaced_by: s.suspect_id for s in report.suspects if s.replaced_by}
    causes = report.verdict.cause_ids if report.verdict else []
    return [Switch(suspect_id=s.suspect_id, change_ref=s.change_ref, summary=s.summary, is_cause=s.suspect_id in causes, also_harm=s.status == SuspectStatus.ALSO_HARM, older=s.older,
                   built_on=after.get(s.suspect_id), carries=s.replaced_by if s.replaced_by in undos else None)
            for s in report.suspects if s.suspect_id in undos]


def never_existed(report: Investigation, undos, on: set[str]) -> str | None:
    """Why this state cannot be chosen. A later change of the same thing was built on the earlier one, so it was never there alone."""
    if unknown := on - set(undos):
        return f"{sorted(unknown)[0]} is not a change that can be switched"
    names = {s.suspect_id: s.summary for s in report.suspects}
    if missing := sorted((with_earlier(report.suspects, on) & set(undos)) - on):
        later = next(i for i in with_later(report.suspects, missing) if i in on)
        return f"This never existed: “{names[later]}” was built on “{names[missing[0]]}”"
    return None


class Session:
    """The sandbox with the kept copy in it. It is loaded once and used for every choice."""

    def __init__(self, folder: Path, report: Investigation, sandbox_url: str):
        self.report, self.saved, self.used = report, SavedCopy(folder, report.incident_id), time.monotonic()
        self.file = folder / "tries" / f"{report.incident_id}.json"
        self.tries = self.read()
        self.done: dict[frozenset, tuple] = {}
        self.runner = Runner(None, [], report.detection, None, ReplayOutcome(), report.watched)
        self.sandbox = self.saved.open_sandbox(sandbox_url).__enter__()
        try:
            self.sandbox.load(self.saved, list(self.saved.tables), [])
            self.sandbox.load_needed(self.saved.undos.values())
            self.today = self.run(set(self.saved.undos))
            self.right = self.run(self.without_causes(set(self.saved.undos))) if report.verdict and report.verdict.cause_ids and report.verdict.verdict == "PROVEN" else None
            self.check_same()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self.sandbox.__exit__(None, None, None)

    def check_same(self) -> None:
        """The copy must still show what the investigation saw. Otherwise nothing that is tried here would mean anything."""
        histories, records, error = self.today
        found, value = self.report.detection, histories.get(self.report.detection.metric, {}).get(self.report.detection.day)
        same = error is not None if found.actual is None else value is not None and abs(value - found.actual) <= found.measure.gap
        before = self.saved.about["records_as_it_is"]
        if not same or before and fingerprint(records) != before:
            raise NoCopy("The kept copy no longer gives the result that the investigation saw, so it is not used")

    def without_causes(self, on: set[str]) -> set[str]:
        return on - set(with_later(self.report.suspects, harmful(self.report)))

    def run(self, on: set[str]) -> tuple[dict, list | None, SandboxError | None]:
        key = frozenset(on)
        if key not in self.done:
            steps, repairs = pipeline_with(self.saved.order, self.saved.code, self.saved.undos, on)
            timer = threading.Timer(MAX_SECONDS, self.sandbox.stop)
            timer.start()
            try:
                self.done[key] = *self.sandbox.run(steps, repairs, self.saved.metrics | {f"step {step}": self.sandbox.contents_of(step) for step, _ in steps},
                                                   self.saved.records, self.saved.day), None
            except SandboxError as problem:
                self.done[key] = {}, None, problem
            finally:
                timer.cancel()
        return self.done[key]

    def choose(self, on: set[str]) -> Tried:
        if why := never_existed(self.report, self.saved.undos, on):
            raise CannotTry(why)
        self.used = time.monotonic()
        if found := next((run for run in self.tries.runs if set(run.on) == on), None):
            return found.model_copy(update={"earlier": True, "broken_step": self.as_reported(on) or found.broken_step})
        histories, records, error = self.run(on)
        found, stopped = self.report.detection, error.step if error else None
        value = histories.get(found.metric, {}).get(found.day)
        tried = Tried(on=[i for i in self.saved.undos if i in on], value=value, shown="No number" if value is None else show(round(value, found.measure.digits), found.measure),
                      is_bad=self.judge(histories, error), error=error and mask(error.error or str(error))[:300], stopped_step=stopped,
                      broken_step=None if error else self.as_reported(on) or self.first_different(on, histories), seconds=0, at=datetime.now(timezone.utc))
        if self.right and records is not None and self.right[1] is not None:
            tried.wrong, tried.example = len(wrong_records(records, self.right[1])), example_of(self.today[1], records, self.right[1], found.measure)
        tried.seconds = round(time.monotonic() - self.used, 1)
        self.tries.runs.append(tried)
        self.save()
        return tried

    def judge(self, histories: dict, error) -> bool | None:
        if error:
            return True if self.runner.same_failure(error) else None
        return self.runner.judge(histories)

    def as_reported(self, on: set[str]) -> str | None:
        """With everything on, this is the incident itself, so it breaks where the report says. Tables of earlier steps can differ without any harm."""
        return self.report.location.first_bad_step if self.report.location and on == set(self.saved.undos) else None

    def first_different(self, on: set[str], histories: dict) -> str | None:
        """The first step whose table is not the same as without the causes, with the same other choices."""
        if self.right is None:
            return None
        whole = self.run(self.without_causes(on))[0]
        return next((step for step in self.saved.order if whole and histories.get(f"step {step}") != whole.get(f"step {step}")), None)

    def read(self) -> Tries:
        try:
            found = Tries.model_validate_json(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = None
        return found if found and found.copy_made == self.saved.made else Tries(copy_made=self.saved.made)

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(self.tries.model_dump_json(indent=2), encoding="utf-8")


class Desk:
    """One sandbox and one run at a time. When a person switches quickly, only the newest choice runs."""

    def __init__(self, folder: Path, sandbox_url: str):
        self.folder, self.sandbox_url = folder, sandbox_url
        self.session: Session | None = None
        self.busy, self.newest, self.counting = threading.Lock(), {}, threading.Lock()

    def choose(self, report: Investigation, on: set[str], viewer: str) -> Tried | None:
        """None when the same viewer has chosen something newer in the meantime."""
        with self.counting:
            mine = self.newest[viewer] = self.newest.get(viewer, 0) + 1
            if len(self.newest) > 100:
                self.newest.pop(next(iter(self.newest)))
        with self.busy:
            if self.newest.get(viewer, mine) != mine:
                return None
            made = SavedCopy(self.folder, report.incident_id).made       # also notices when the copy is gone
            if self.session and (self.session.report.incident_id, self.session.saved.made) != (report.incident_id, made):
                self.close()
            if self.session is None:
                self.session = Session(self.folder, report, self.sandbox_url)
            try:
                return self.session.choose(on)
            except (CannotTry, NoCopy):
                raise
            except Exception:
                self.close()
                raise

    def close_if_idle(self) -> None:
        if self.session and self.busy.acquire(blocking=False):
            try:
                if self.session and time.monotonic() - self.session.used > IDLE_SECONDS:
                    self.close()
            finally:
                self.busy.release()

    def close(self) -> None:
        if self.session:
            session, self.session = self.session, None
            session.close()


def overview(folder: Path, report: Investigation) -> dict:
    """What the page shows before anything is run."""
    try:
        saved = SavedCopy(folder, report.incident_id)
    except NoCopy as problem:
        return {"available": False, "why": report.no_copy or str(problem), "switches": []}
    found = switches(report, saved.undos)
    return {"available": bool(found), "why": None if found else "None of the changes can be undone in the sandbox", "switches": [s.model_dump() for s in found], "made": saved.made}
