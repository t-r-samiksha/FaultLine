"""One queue, one investigation at a time, and a watcher that notices when a pipeline run ends."""
import asyncio
import sys
import threading
from dataclasses import dataclass, field
from datetime import timedelta, timezone

from faultline.again import put_back, start as start_again
from faultline.api.store import Store, signal_key, status_of
from faultline.connectors.base import LastRun, PlatformBusy, PlatformUnavailable
from faultline.engine.evidence import EvidenceLog
from faultline.formats import Investigation, SentBack
from faultline.investigate import investigate
from faultline.llm.client import LLMClient
from faultline.security.masking import mask


class Live:
    """The steps of one investigation, as they happen. Streams wait here for the next one."""

    def __init__(self, news: "News | None" = None):
        """news is told when the investigation changes state, because the list of incidents shows that."""
        self.steps: list[dict] = []
        self.done = False
        self.waiting_for = "queued"         # shown until the first step
        self.news = news
        self._lock = threading.Lock()
        self._listeners: set[tuple] = set()

    def add(self, step) -> None:
        """Called by the tracer for every step. Evidence links are added later, so they are only in the trace."""
        self._tell(step.model_dump(mode="json", exclude={"saved_as"}))
        if self.news and step.kind == "state":
            self.news.changed()

    def finish(self) -> None:
        self._tell(None)

    def _tell(self, step: dict | None) -> None:
        with self._lock:
            if step is None:
                self.done = True
            else:
                self.steps.append(step)
        self._wake()

    def _wake(self) -> None:
        with self._lock:
            for loop, event in self._listeners:
                try:
                    loop.call_soon_threadsafe(event.set)
                except RuntimeError:        # that stream's server has stopped
                    pass

    def read(self) -> tuple[list[dict], bool]:
        with self._lock:
            return list(self.steps), self.done

    def listen(self) -> tuple:
        listener = (asyncio.get_running_loop(), asyncio.Event())
        with self._lock:
            self._listeners.add(listener)
        return listener

    def leave(self, listener: tuple) -> None:
        with self._lock:
            self._listeners.discard(listener)


class News(Live):
    """Tells the list of incidents that something changed. It counts the changes and says nothing else."""

    def __init__(self):
        super().__init__()
        self.version = 0

    def changed(self) -> None:
        with self._lock:
            self.version += 1
        self._wake()


@dataclass
class Job:
    incident_id: str
    run_key: str
    metric: str
    log: EvidenceLog
    live: Live = field(default_factory=Live)
    files: object | None = None     # the connector of files that a person opened. Otherwise the platform is read
    again: bool = False         # a person sent it back. If this round fails, the earlier report counts again


def overdue(run: LastRun | None, every: timedelta | None, grace: timedelta, time_now) -> dict | None:
    """What to say when the next run is late. None when it is not, or when the connector has no schedule."""
    if run is None or run.at is None or every is None:
        return None
    last, now = run.at.astimezone(timezone.utc), time_now()
    expected = last + every
    if now is None or now <= expected + grace:
        return None
    return {"last_run": last.isoformat(), "expected": expected.isoformat(), "platform_time": now.isoformat(),
            "text": f"No pipeline run has arrived. The last one started on {last:%d %b %Y at %H:%M} UTC, and the next was expected on "
                    f"{expected:%d %b %Y at %H:%M} UTC. The newest number may be out of date"}


def fail(job: Job, reason: str) -> None:
    job.log.trace.state("failed", error=reason)
    job.log.save()


class Worker:
    def __init__(self, store: Store, platform_url: str, sandbox_url: str, every: float = 3,
                 new_llm=LLMClient.off, *, connector: type):
        """new_llm makes one LLM client. Every investigation gets its own, because the client holds its limits."""
        self.store, self.platform_url, self.sandbox_url, self.every = store, platform_url, sandbox_url, every
        self.jobs: list[Job] = []           # the first one is being investigated
        self.news, self.new_llm, self.connector = News(), new_llm, connector
        self.platform = "unknown"           # what the watcher saw last: ok, busy or down
        self.missing_run: dict | None = None    # set while an expected pipeline run has not arrived
        self.again_problem: dict[str, str] = {}     # why a round that a person asked for could not finish
        self.changed = threading.Condition()
        self.stopping = threading.Event()
        self.when_idle = lambda: None       # called at every look of the watcher, to give back what nobody uses
        self.after_run = lambda: None       # called when a pipeline run has been looked at, to check approved fixes
        self.threads = [threading.Thread(target=target, daemon=True) for target in (self.work, self.watch)]

    def start(self) -> None:
        self.store.close_unfinished()
        for thread in self.threads:
            thread.start()

    def stop(self) -> None:
        """An investigation that is still running is left. The next start marks it as failed."""
        self.stopping.set()
        with self.changed:
            self.changed.notify_all()

    # --- The queue ---

    def request(self, run_key: str, metric: str, signal_id: str | None = None) -> str:
        """Queue an investigation of this pipeline run, unless it already has one. Returns the incident ID."""
        with self.changed:
            runs, signals = self.store.state["runs"], self.store.state["signals"]
            signal = signal_key(signal_id) if signal_id is not None else None
            if signal in signals:
                return signals[signal]
            incident_id = runs.get(run_key)
            # The watcher never repeats a failed one, or it would fail for ever. A signal may.
            if incident_id is None or (signal and self.has_failed(incident_id)):
                live = Live(self.news)
                log = EvidenceLog(self.store.folder, on_step=live.add)      # this also reserves the ID
                incident_id = log.run.incident_id
                self.jobs.append(Job(incident_id, run_key, metric, log, live))
                runs[run_key] = incident_id
                self.changed.notify_all()
            if signal:
                signals[signal] = incident_id
            self.store.save_state()
        self.news.changed()
        return incident_id

    def retry(self) -> tuple[str, bool]:
        """A person starts a failed investigation again. It looks at the newest run. If that one has a result already, or is being looked at, nothing new starts."""
        run = self.connector.newest_run(self.platform_url)
        if run is None:
            raise PlatformUnavailable("There is no pipeline run to look at")
        with self.changed:
            known = self.store.state["runs"].get(run.key)
            if known and not self.has_failed(known):
                return known, False
            self.store.forget("runs", known)
        return self.request(run.key, self.connector.main_metric), True

    def request_again(self, report: Investigation, asked: SentBack) -> None:
        """Queue another round for an incident that a person sent back."""
        with self.changed:
            live = Live(self.news)
            log = start_again(self.store.folder, report, asked, live.add)
            self.jobs.append(Job(report.incident_id, report.run_key or "", report.detection.metric, log, live, again=True))
            self.again_problem.pop(report.incident_id, None)
            self.changed.notify_all()
        self.news.changed()

    def request_files(self, connector) -> str:
        """Queue an investigation of files that a person opened. It never touches the platform."""
        with self.changed:
            live = Live(self.news)
            log = EvidenceLog(self.store.folder, on_step=live.add)
            self.jobs.append(Job(log.run.incident_id, "", connector.main_metric, log, live, files=connector))
            self.changed.notify_all()
        self.news.changed()
        return log.run.incident_id

    def give_up(self, job: Job, reason: str) -> None:
        if not job.again:
            return fail(job, reason)
        self.again_problem[job.incident_id] = mask(f"The new round could not finish, so the earlier result counts again. {reason}")
        put_back(self.store.folder, job.log.run.model_dump(mode="json"))

    def has_failed(self, incident_id: str) -> bool:
        report = self.store.read(incident_id)
        return report is None or status_of(report) == "failed"

    def live(self, incident_id: str) -> Live | None:
        """Only while it is queued or running."""
        with self.changed:
            return next((job.live for job in self.jobs if job.incident_id == incident_id), None)

    def work(self) -> None:
        while not self.stopping.is_set():
            with self.changed:
                self.changed.wait_for(lambda: self.jobs or self.stopping.is_set())
                if self.stopping.is_set():
                    return
                job = self.jobs[0]
            try:
                if not self.run_job(job):
                    self.stopping.wait(self.every)      # the platform is busy or down, so try again
                    continue
            except Exception as error:      # one bad investigation must not stop the next
                print(f"{job.incident_id} failed: {type(error).__name__}", file=sys.stderr)
                if job.again or not self.store.has_ended(job.incident_id):      # investigate() saves its own failures
                    self.give_up(job, f"{type(error).__name__}: {error}")
            with self.changed:
                self.jobs.remove(job)
            job.live.finish()
            self.news.changed()
            try:
                self.after_run()
            except Exception as error:      # the next run is a new chance
                print(f"Recovery check: {type(error).__name__}", file=sys.stderr)

    def run_job(self, job: Job) -> bool:
        """False when the platform cannot be read yet."""
        if job.files:
            with job.files as connector:
                investigate(connector, job.metric, sandbox_url=self.sandbox_url, log=job.log, llm=self.new_llm())
            return True
        try:
            connector = self.connector.holding(self.platform_url)
        except PlatformUnavailable:
            job.live.waiting_for = "waiting_for_platform"
            return False
        with connector:
            # The same snapshot answers this question and is then investigated, so nothing can change in between.
            newest = connector.last_run()
            if newest is None or (job.run_key and newest.key != job.run_key):
                self.give_up(job, "A newer pipeline run replaced this one before it could be investigated")
            else:
                llm = self.new_llm()
                # Someone waiting for the next verdict matters more than the wording of this report.
                llm.must_hurry = lambda: len(self.jobs) > 1 or self.stopping.is_set()
                investigate(connector, job.metric, sandbox_url=self.sandbox_url, log=job.log, llm=llm)
        return True

    # --- The watcher ---

    def look_for_missing_run(self, run: LastRun | None) -> None:
        """A pipeline that does not start writes no error, so nothing else would notice it."""
        try:
            found = overdue(run, self.connector.run_every, self.connector.run_grace, lambda: self.connector.time_now(self.platform_url))
        except PlatformUnavailable:         # the run itself could be read, so this only means that we cannot tell
            return
        if (found and found["expected"]) != (self.missing_run and self.missing_run["expected"]):
            self.news.changed()
        self.missing_run = found

    def watch(self) -> None:
        """Look at the newest pipeline run every few seconds. The computer's own date is never used."""
        previous = None
        while not self.stopping.is_set():
            try:
                run = self.connector.newest_run(self.platform_url)
                self.platform = "ok"
                if run and run.finished and run.key == previous:        # seen twice, so it is not still growing
                    if run.key not in self.store.state["runs"]:
                        self.request(run.key, self.connector.main_metric)
                previous = run.key if run else None
                self.look_for_missing_run(run)
            except PlatformBusy:
                self.platform = "busy"
            except PlatformUnavailable:
                self.platform = "down"
            except Exception as error:      # never stop watching
                self.platform = "down"
                print(f"Watcher: {type(error).__name__}", file=sys.stderr)
            self.when_idle()
            self.stopping.wait(self.every)
