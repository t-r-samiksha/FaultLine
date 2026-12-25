"""One queue, one investigation at a time, and a watcher that notices when a pipeline run ends."""
import asyncio
import sys
import threading
from dataclasses import dataclass, field

from faultline.api.store import Store, signal_key, status_of
from faultline.connectors.base import PlatformBusy, PlatformUnavailable
from faultline.connectors import MiniFedexConnector
from faultline.engine.evidence import EvidenceLog
from faultline.investigate import investigate
from faultline.llm.client import LLMClient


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


def fail(job: Job, reason: str) -> None:
    job.log.trace.state("failed", error=reason)
    job.log.save()


class Worker:
    def __init__(self, store: Store, platform_url: str, sandbox_url: str, every: float = 3,
                 new_llm=LLMClient.off, connector=MiniFedexConnector):
        """new_llm makes one LLM client. Every investigation gets its own, because the client holds its limits."""
        self.store, self.platform_url, self.sandbox_url, self.every = store, platform_url, sandbox_url, every
        self.jobs: list[Job] = []           # the first one is being investigated
        self.news, self.new_llm, self.connector = News(), new_llm, connector
        self.platform = "unknown"           # what the watcher saw last: ok, busy or down
        self.changed = threading.Condition()
        self.stopping = threading.Event()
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
                if not self.store.has_ended(job.incident_id):       # investigate() saves its own failures
                    fail(job, f"{type(error).__name__}: {error}")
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
        try:
            connector = self.connector.holding(self.platform_url)
        except PlatformUnavailable:
            job.live.waiting_for = "waiting_for_platform"
            return False
        with connector:
            # The same snapshot answers this question and is then investigated, so nothing can change in between.
            newest = connector.last_run()
            if newest is None or newest.key != job.run_key:
                fail(job, "A newer pipeline run replaced this one before it could be investigated")
            else:
                llm = self.new_llm()
                # Someone waiting for the next verdict matters more than the wording of this report.
                llm.must_hurry = lambda: len(self.jobs) > 1 or self.stopping.is_set()
                investigate(connector, job.metric, sandbox_url=self.sandbox_url, log=job.log, llm=llm)
        return True

    # --- The watcher ---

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
            except PlatformBusy:
                self.platform = "busy"
            except PlatformUnavailable:
                self.platform = "down"
            except Exception as error:      # never stop watching
                self.platform = "down"
                print(f"Watcher: {type(error).__name__}", file=sys.stderr)
            self.stopping.wait(self.every)
