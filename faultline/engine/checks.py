"""Evidence checks: what else points to a change, or away from it, when replay cannot prove the cause."""
import re
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone

from faultline.engine.detect import compare_days
from faultline.engine.suspects import CLOCK_MARGIN, DATA_LAYERS, named_tables
from faultline.formats import CheckOutcome, CheckResult, Detection, JobError, Layer, Suspect, SuspectStatus

CLOSE = timedelta(hours=24)
NOT_IN_SANDBOX = {"denial", "quota", "outage", "code"}      # the sandbox has other permissions, limits and services, and runs only SQL
# These can harm a later step while the step that uses them works, so a working job does not clear them.
FLOWS_ON = DATA_LAYERS | {Layer.CODE, Layer.SCHEMA}
# How to say what a job could not use.
STOPPED_BY = {"outage": "{} was unavailable", "quota": "the limit for {} was used up", "denial": "access to {} was refused", "code": "the program {} had an error"}
SUPPORTS, CONTRADICTS, UNKNOWN = CheckOutcome.SUPPORTS, CheckOutcome.CONTRADICTS, CheckOutcome.UNKNOWN


def read_jobs(connector, log, detection: Detection, until: datetime | None = None) -> dict[str, dict]:
    """The last run of each job. Also says whether a missing number is due to a failure or just late.
    until is the end of the newest run, if that is known."""
    start = datetime.combine(detection.day, time(), timezone.utc)
    fact = connector.job_runs(start - timedelta(days=1), max(start + timedelta(days=2), until or start))
    detection.jobs_evidence = log.record(fact)
    detection.evidence_ids.append(detection.jobs_evidence)
    jobs = {row["job"]: row for row in fact.result}
    failed = [f"{job} failed: {row['error']['text'] if row['error'] else 'no error in the log'}"
              for job, row in jobs.items() if row["status"] == "failed"]
    detection.jobs = "; ".join(failed) or ("no job failed" if jobs else "no job has run")
    first = next(((job, row["error"]) for job, row in jobs.items() if row["status"] == "failed" and row["error"]), None)
    if detection.actual is None and first:
        detection.job_error = JobError(job=first[0], **first[1])
    if detection.actual is None and first and first[1]["kind"] not in NOT_IN_SANDBOX:
        detection.failed_step, detection.failed_error = first[0], first[1]["text"]
    if detection.actual is None:
        detection.stopped_step = next((job for job, row in jobs.items() if row["status"] == "failed"), None)
        log.trace.rule("can_replay_failure", result=detection.failed_error is not None, failed_step=detection.failed_step)
        detection.jobs = ("the number is missing or out of date, because " if failed else "the number is late: ") + detection.jobs
    return jobs


def run_checks(connector, log, metric: str, jobs: dict[str, dict]) -> list[CheckResult]:
    run = log.run
    jobs_id = run.detection.evidence_ids[-1]
    lineage = connector.lineage()
    lineage_id = log.record(lineage)
    inputs = defaultdict(set)
    for source, step in lineage.result:
        inputs[step].add(source)

    results = []
    for suspect in run.suspects:
        if suspect.status == SuspectStatus.DROPPED or suspect.older:       # only replay can say something about an old change
            continue
        users = {job for job in jobs if named_tables({"target": suspect.target}, {job} | inputs[job])}     # jobs that use what was changed
        change_id = suspect.evidence_ids[0]
        started, started_id = problem_start(run, suspect, users, jobs, jobs_id)
        for kind, (result, text), ids in (
            ("timing", timing(suspect, started), [change_id, started_id]),
            ("audit", audit(suspect, jobs), [change_id, jobs_id]),
            ("comparison", comparison(suspect, users, jobs), [change_id, jobs_id, lineage_id]),
        ):
            results.append(CheckResult(kind=kind, suspect_id=suspect.suspect_id, result=result, text=text,
                                       evidence_ids=ids))
    if not results:
        run.location.evidence_ids.append(lineage_id)

    if run.detection.actual is not None:        # without a number there are no bad records to ask about
        group = run.location.shared_by_affected[0] if run.location.shared_by_affected else None
        fact, checks = connector.domain_checks(metric, compare_days(run.detection) + [run.detection.day],
                                               group and group.field, group and group.value)
        fact_id = log.record(fact) if fact else None
        if fact and not checks:
            run.location.evidence_ids.append(fact_id)
        results += [CheckResult(kind=c.kind, result=SUPPORTS if c.found else UNKNOWN, text=c.text,
                                finding=c.finding, domain=c.domain, real=c.real, evidence_ids=[fact_id]) for c in checks]
    for c in results:
        log.trace.rule(f"check: {c.kind}", suspect_id=c.suspect_id, result=c.result, text=c.text)
    return results


def problem_start(run, suspect: Suspect, users: set[str], jobs: dict, jobs_id: str) -> tuple[datetime | None, str]:
    """When did the problem begin? For code and failed jobs, when the job started."""
    failed = [row["started_at"] for row in jobs.values() if row["status"] == "failed"]
    if run.detection.actual is None:
        return (datetime.fromisoformat(min(failed)) if failed else None), jobs_id
    if suspect.layer == Layer.CODE:     # new code judges earlier records again, so records prove nothing
        starts = [jobs[job]["started_at"] for job in users]
        return (datetime.fromisoformat(min(starts)) if starts else None), jobs_id
    return run.location.first_bad_at, run.location.first_bad_evidence


def timing(suspect: Suspect, started: datetime | None) -> tuple[CheckOutcome, str]:
    if started is None:
        return UNKNOWN, "We do not know when the problem started"
    gap = started - suspect.effective_at
    if gap < -CLOCK_MARGIN:
        return CONTRADICTS, "The change came after the problem started"
    if timedelta(0) <= gap <= CLOSE:
        return SUPPORTS, f"The change came {gap.total_seconds() / 3600:.1f} hours before the problem started"
    return UNKNOWN, "The change is not close enough in time to say"


def audit(suspect: Suspect, jobs: dict[str, dict]) -> tuple[CheckOutcome, str]:
    """Does a job error name the same object and account as the change?"""
    words = set(re.findall(r"\w+", " ".join(filter(None, (
        suspect.target, suspect.summary, suspect.before_ref, suspect.after_ref))).lower()))
    for job, row in jobs.items():
        error = row["error"]
        program = bool(error) and error["kind"] == "code"       # a program's error names its file. No account belongs to it
        if not error or not error["object"] or not (error["account"] or program):
            continue
        later = datetime.fromisoformat(row["started_at"]) >= suspect.effective_at
        if later and {error["object"].lower()} | (set() if program else {error["account"].lower()}) <= words:
            if program:
                return SUPPORTS, f"{job} stopped afterwards with an error in {error['object']}, which this change touched"
            return SUPPORTS, f"{job} stopped afterwards, because {STOPPED_BY.get(error['kind'], 'there was an error with {}').format(error['object'])} for {error['account']}"
    return UNKNOWN, "No job error names the same object and account"


def comparison(suspect: Suspect, users: set[str], jobs: dict[str, dict]) -> tuple[CheckOutcome, str]:
    """Do the jobs without the change still work, while those with it fail?"""
    ran = {job: row["status"] for job, row in jobs.items()
           if row["status"] != "skipped" and datetime.fromisoformat(row["started_at"]) >= suspect.effective_at}
    using = {job for job in ran if job in users}
    others = set(ran) - using
    if "failed" not in ran.values():
        return UNKNOWN, "No job failed, so there is nothing to compare"
    if not using:
        return UNKNOWN, "We cannot tell which jobs use what was changed"
    if all(ran[job] == "failed" for job in using) and others and all(ran[job] == "success" for job in others):
        return SUPPORTS, f"{', '.join(sorted(using))} failed, while {', '.join(sorted(others))} do not use it and worked"
    if all(ran[job] == "success" for job in using) and suspect.layer not in FLOWS_ON:
        return CONTRADICTS, f"{', '.join(sorted(using))} used it and worked"
    return UNKNOWN, "The jobs do not show a clear difference"
