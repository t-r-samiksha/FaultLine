"""What happened, in order: the company's changes and runs, and then what FAULTLINE and the people did."""
from datetime import datetime, timezone

from faultline.formats import Event, Investigation, SuspectStatus


def timeline(run: Investigation) -> list[Event]:
    """The company's clock and ours can differ, for example with test data whose date stands still. So its events come first."""
    company = [Event(at=s.effective_at, kind="change", text=f"{s.change_ref}: {s.summary}", suspect_id=s.suspect_id, evidence_ids=s.evidence_ids[:1])
               for s in run.suspects if not s.older or s.status == SuspectStatus.CAUSE]
    company += pipeline_runs(run)
    if run.location and run.location.first_bad_at:
        company.append(Event(at=run.location.first_bad_at, kind="first_bad", text="The first wrong record", evidence_ids=[run.location.first_bad_evidence]))
    ours = []
    if run.detection:
        for step in run.trace.items:
            if step.kind == "rule" and step.name in ("compare_with_past", "missing_number") and step.detail.get("metric") == run.detection.metric:
                ours.append(Event(at=step.at, kind="detected", text="FAULTLINE noticed the number", evidence_ids=run.detection.evidence_ids[:1]))
            if step.kind == "rule" and step.name == "decide_verdict" and run.verdict:
                claims = run.verdict.causal_chain
                ours.append(Event(at=step.at, kind="verdict", text=f"The verdict: {run.verdict.verdict}", evidence_ids=claims[-1].evidence_ids if claims else run.detection.evidence_ids[:1]))
    return in_order(company) + in_order(ours)


def explain_clock(events: list[Event]) -> list[Event]:
    """The company's newest event is later than the moment when FAULTLINE saw it, so its clock is ahead. One line says so, before the times jump back."""
    first = next((i for i, event in enumerate(events) if event.kind in ("detected", "verdict")), None)
    if not first:
        return events
    ahead, ours = events[first - 1], events[first]
    seconds = (ahead.at - ours.at).total_seconds()
    if seconds < 3600:
        return events
    days, hours = round(seconds / 86400), round(seconds / 3600)
    much = f"{days} days" if days > 1 else f"{hours} hours" if hours > 1 else "1 hour"
    line = Event(at=ours.at, kind="clock", text=f"The company's clock is {much} ahead of this computer. From here on the times are of this computer", evidence_ids=ahead.evidence_ids)
    return events[:first] + [line] + events[first:]


def pipeline_runs(run: Investigation) -> list[Event]:
    """Each time the pipeline ran in the days that were read. The newest run of every job belongs together, then the one before, and so on."""
    saved = next((e for e in run.evidence if run.detection and e.evidence_id == run.detection.jobs_evidence), None)
    rows_of: dict[str, list[dict]] = {}
    for row in saved.result if saved else ():
        if row.get("started_at"):
            rows_of.setdefault(row["job"], []).append(row)
    events = []
    for back in range(1, max(map(len, rows_of.values()), default=0) + 1):
        rows = [rows[-back] for rows in rows_of.values() if len(rows) >= back]
        failed = [row["job"] for row in rows if row["status"] == "failed"]
        events.append(Event(at=min(aware(row["started_at"]) for row in rows), kind="run", evidence_ids=[saved.evidence_id],
                            text=f"The pipeline ran, and {', '.join(failed)} failed" if failed else "The pipeline ran"))
    return events


def of_package(package) -> list[Event]:
    """What people decided, and whether the number recovered. It has no evidence ID, because a person did it."""
    words = {"approve": "approved the fix", "reject": "rejected the fix", "send_back": "sent it back"}
    events = [Event(at=d.at, kind="decision", text=f"{d.name or 'Somebody'} {words[d.decision]}") for d in package.decisions]
    if package.recovery and package.recovery.at and package.recovery.result != "waiting":
        events.append(Event(at=package.recovery.at, kind="recovery", text={"resolved": "Recovered", "partly": "The number is normal again, but not every record is right"}.get(package.recovery.result, "Not recovered"),
                            evidence_ids=[e.evidence_id for e in package.recovery.evidence[:1]]))
    return in_order(events)


def aware(text: str) -> datetime:
    at = datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def in_order(events: list[Event]) -> list[Event]:
    return sorted(events, key=lambda event: event.at)
