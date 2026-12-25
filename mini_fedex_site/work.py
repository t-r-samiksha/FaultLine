"""The company's slow work: one thing at a time, in the background, with a line for everything that really happens."""
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid

from mini_fedex import apply_patch, healthy, pipeline, settings

from . import data

FAULTLINE = os.getenv("FAULTLINE_URL", "http://127.0.0.1:8000")
FAULTLINE_PAGE = "http://127.0.0.1:8000"        # as the visitor's browser reaches it


class Work:
    """What is running now, or what ran last."""

    def __init__(self):
        self.lock = threading.Lock()
        self.busy, self.title, self.error = False, "", ""
        self.lines: list[tuple[float, str]] = []        # seconds since the start, and what happened
        self.seconds = 0.0
        self.alert: dict | None = None                  # what became of the newest alert to FAULTLINE

    def tell(self, text: str) -> None:
        self.lines.append((time.monotonic() - self.began, text))

    def start(self, title: str, job) -> bool:
        """False when something else is still running."""
        with self.lock:
            if self.busy:
                return False
            self.busy, self.title, self.error, self.lines, self.began = True, title, "", [], time.monotonic()
        threading.Thread(target=self._do, args=(job,), daemon=True).start()
        return True

    def _do(self, job) -> None:
        try:
            job(self.tell)
            self.tell("Done")
        except ValueError as problem:           # our own words, such as "The patch does not fit"
            self.error = str(problem)
        except Exception as problem:
            self.error = f"It stopped: {type(problem).__name__}. Nothing was changed"
            print(f"{self.title}: {type(problem).__name__}: {problem}", flush=True)
        self.seconds = time.monotonic() - self.began
        self.busy = False

    def state(self) -> dict:
        return {"busy": self.busy, "title": self.title, "error": self.error, "lines": list(self.lines),
                "seconds": time.monotonic() - self.began if self.busy else self.seconds}


work = Work()


def run_pipeline(tell, before=None) -> None:
    """Make a change, if there is one, and run the pipeline. Both or neither: it is one transaction.

    Afterwards the company looks at its own number, as it does after every run."""
    with settings.connect() as conn:
        if before:
            before(conn)
            tell("The change is made")
        tell("Starting the pipeline. If FAULTLINE is reading the tables, this waits until it has finished")
        pipeline.run(conn, tell=tell)
    check_number(tell)


def deploy_patch(patch: str):
    def job(tell) -> None:
        def apply(conn) -> None:
            tell(f"Deploying a new version of {apply_patch.apply_patch(conn, patch)}")
        run_pipeline(tell, apply)
    return job


def back_to_healthy(tell) -> None:
    def put_back(conn) -> None:
        if healthy.exists(conn):
            tell("Putting the healthy start of the day back")
            healthy.restore(conn)
        else:
            healthy.build(conn, tell)
    run_pipeline(tell, put_back)


def check_number(tell) -> None:
    """The company's own alert. It knows only its number, not a cause."""
    work.alert = None
    try:
        with data.reading() as conn:
            found = data.health(conn)
    except (data.Updating, data.CannotRead):
        tell("The new number could not be read, so it was not compared")
        return
    if not found["alert"]:
        tell(f"Today's number is {found['pct']}%, as usual")
        return
    tell(f"No number for today, because {found['failed'][0]} failed" if found["failed"] else
         f"Today's number is {found['pct']}%, and usually it is {found['usual']}%. Sending an alert to FAULTLINE")
    work.alert = send_alert(found["pct"])
    tell(work.alert["text"])


def send_alert(value: float | None, tries: int = 10) -> dict:
    """POST /signals, as any monitoring tool would. FAULTLINE measures the number itself and answers with its incident."""
    token = os.getenv("MONITOR_TOKEN")
    if not token:
        return {"text": "The alert was not sent, because MONITOR_TOKEN is not set", "incident": None}
    body = {"signal_id": uuid.uuid4().hex, "metric": "on_time_pct", "observed_at": pipeline_time(), "value": value, "source": "mini_fedex"}
    for left in reversed(range(tries)):
        request = urllib.request.Request(f"{FAULTLINE}/api/v1/signals", json.dumps(body).encode(), {
            "Content-Type": "application/json", "Authorization": f"Bearer {token}", "Host": "127.0.0.1"})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                incident = json.load(answer)["incident_id"]
            return {"text": f"FAULTLINE has the alert: {incident}", "incident": incident}
        except urllib.error.HTTPError as error:
            why = f"it answered {error.code}"
            if error.code != 503:               # 503: it cannot read the platform right now
                break
        except (OSError, ValueError, KeyError):
            why = "it cannot be reached"
            break
        if left:
            time.sleep(1)
    return {"text": f"The alert could not be sent to FAULTLINE: {why}", "incident": None}


def pipeline_time() -> str:
    with settings.connect() as conn:
        return pipeline.now(conn).isoformat()
