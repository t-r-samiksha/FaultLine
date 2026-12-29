"""Which day should have a number by now, and did the newest run finish?

A connector should give a day without a number as null. If it leaves the day out, the day before looks like the newest one, and it looks fine.
So we also look at the runs: how long after a day began did its number usually come?"""
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from faultline.connectors.base import Fact, NotAvailable
from faultline.engine.measure import day_text

WEEKS = 8
BEFORE, AFTER = timedelta(days=8), timedelta(days=60)
SAME_RUN = timedelta(hours=6)       # a job that starts again this soon after a failure is a new try, not a new run
SLACK = timedelta(minutes=30)       # a run may start a little earlier than usual
OVER = timedelta(hours=24)


@dataclass
class Run:
    at: datetime
    last: datetime
    jobs: dict[str, str] = field(default_factory=dict)      # the newest state of each job

    @property
    def failed(self) -> list[str]:
        return [job for job, status in self.jobs.items() if status == "failed"]


@dataclass
class Newest:
    day: date                       # the day that should have a number
    stopped: str | None = None      # the job of the newest run that failed, although this day has a number
    may_miss: date | None = None    # a day that perhaps should have one. We do not know how long this company's number takes
    fact: Fact | None = None        # the runs, when they decided something


def day_start(day: date) -> datetime:
    return datetime.combine(day, time(), timezone.utc)


def aware(value: str | datetime) -> datetime:
    at = datetime.fromisoformat(value) if isinstance(value, str) else value
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def runs_in(rows: list[dict]) -> list[Run]:
    """The platform lists jobs. A new run begins when a job starts that this run already had."""
    runs: list[Run] = []
    for row in sorted((r for r in rows if r.get("started_at")), key=lambda r: aware(r["started_at"])):
        at, now = aware(row["started_at"]), runs[-1] if runs else None
        if now is None or row["job"] in now.jobs and not (now.failed and at - now.last < SAME_RUN):
            now = Run(at, at)
            runs.append(now)
        now.jobs[row["job"]], now.last = row["status"], at
    return runs


def usual(day: date, history: dict[date, float]) -> bool:
    """Does this weekday have a number in most weeks? A company may not count its weekends."""
    weeks = [day - timedelta(weeks=n) for n in range(1, WEEKS + 1)]
    known = [d in history for d in weeks if d >= min(history)]
    return bool(known) and 2 * sum(known) >= len(known)


def earlier_reports(folder: Path, platform: str) -> list[dict]:
    """What the saved reports of this platform say about their day: {run_at, proven, numbers}."""
    found = []
    for path in folder.glob("INC-*.json"):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue            # still being written
        if run.get("platform") == platform and run.get("complete"):
            found.append({"run_at": run.get("run_at"), "healed": run.get("healed"), "proven": (run.get("verdict") or {}).get("verdict") == "PROVEN",
                          "numbers": [n for n in [run.get("detection"), *(run.get("watched") or [])] if n]})
    return found


class Runs:
    """The pipeline's runs around the newest number. They are read once, when they are first needed."""

    def __init__(self, connector, earlier: list[dict] = ()):
        self.connector, self.earlier = connector, earlier
        self.fact: Fact | None = None
        self.runs: list[Run] | None = None

    def read(self, day: date) -> None:
        if self.runs is None:
            try:
                self.fact = self.connector.job_runs(day_start(day) - BEFORE, day_start(day) + AFTER)
            except NotAvailable:
                pass
            self.runs = runs_in(self.fact.result) if self.fact else []

    @property
    def newest(self) -> Run | None:
        return self.runs[-1] if self.runs else None

    @property
    def until(self) -> datetime | None:
        """Just after the newest job started, so that reading up to here includes it."""
        return self.newest and self.newest.last + timedelta(seconds=1)

    @property
    def finished_at(self) -> datetime | None:
        """Saved in the report, so that later investigations know how long the number took. A run that failed teaches nothing."""
        return self.newest.at if self.newest and not self.newest.failed else None

    def judge(self, metric: str, history: dict[date, float], newest_day: date) -> Newest:
        """history holds the days with a number. newest_day can be later, when the connector gives a day without one."""
        self.read(newest_day)
        run, found = self.newest, Newest(newest_day)
        if run is None or not history:
            return found
        last = max(history)
        took = self.delays(metric, last)
        shortest = min(took) if took else None
        if shortest is not None:
            latest = run.at - shortest + min(SLACK, max(shortest, timedelta(0)) / 2)
            due = [d for d in self.days(last, latest) if usual(d, history)]
            found.day = max([newest_day, *due])
        elif not run.failed and newest_day == last:
            found.may_miss = next((d for d in self.days(last, run.at - OVER) if usual(d, history)), None)
        if run.failed and found.day in history:
            found.stopped = run.failed[0]
        if found.day != newest_day or found.stopped or found.may_miss:
            found.fact = self.fact
        return found

    def delays(self, metric: str, last: date) -> list[timedelta]:
        """How long after the start of a day its number came: in earlier reports, and in the last run that worked before a failure."""
        run = self.newest
        took = [aware(report["run_at"]) - day_start(date.fromisoformat(n["day"])) for report in self.earlier for n in report["numbers"]
                if report["run_at"] and aware(report["run_at"]) != run.at and n["metric"] == metric and n["actual"] is not None]
        if run.failed and run.jobs.get(self.connector.metric_step(metric)) != "success":        # so the newest number is from a run before
            took += [r.at - day_start(last) for r in self.runs[:-1] if not r.failed][-1:]
        return took

    @staticmethod
    def days(after: date, until: datetime) -> list[date]:
        """The days after `after` that began before `until`."""
        return [d for n in range(1, AFTER.days) if day_start(d := after + timedelta(days=n)) <= until]


def why_unknown(last: date, may_miss: date, run_at: datetime) -> str:
    return (f"The newest number is for {day_text(last)}, but the pipeline also ran on {day_text(run_at.date())}. FAULTLINE does not know yet how long a number takes, "
            f"so it cannot tell whether {day_text(may_miss)} should already have one")
