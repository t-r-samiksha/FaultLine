"""The reports in runs/ are the storage. A small state file remembers which runs and signals were seen."""
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from faultline.again import put_back
from faultline.engine.evidence import FILE_LOCK
from faultline.engine.trace import Tracer
from faultline.formats import Investigation, Trace

STATE_FILE = "api_state.json"
INCIDENT_ID = re.compile(r"INC-[0-9]{4,9}")
# From section 4.4. The later states belong to Level 2.
FINAL = {"verdict_ready", "closed_false_alarm", "closed_report_only", "failed"}
STATES = FINAL | {"detecting", "investigating"}


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.summaries: dict[str, tuple[int, dict]] = {}        # so a list does not read every file again
        path = folder / STATE_FILE
        self.state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"runs": {}, "signals": {}}

    def save_state(self) -> None:
        """Written to a second file first, so a crash cannot leave half a file."""
        new = self.folder / (STATE_FILE + ".new")
        new.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        os.replace(new, self.folder / STATE_FILE)

    def ids(self) -> list[str]:
        """Newest first."""
        found = [f.stem for f in self.folder.glob("INC-*.json") if INCIDENT_ID.fullmatch(f.stem)]
        return sorted(found, key=number, reverse=True)

    def read(self, incident_id: str) -> dict | None:
        """One report, exactly as it was saved."""
        if not INCIDENT_ID.fullmatch(incident_id):      # also keeps every other file out of reach
            return None
        path = self.folder / f"{incident_id}.json"
        for _ in range(5):
            try:
                with FILE_LOCK:
                    return json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return None
            except json.JSONDecodeError:        # the command line is writing this file right now
                time.sleep(0.05)
        return None

    def summary(self, incident_id: str) -> dict | None:
        """One line of the list."""
        try:
            changed = (self.folder / f"{incident_id}.json").stat().st_mtime_ns
        except FileNotFoundError:
            return None
        known = self.summaries.get(incident_id)
        if known and known[0] == changed:
            return dict(known[1])
        report = self.read(incident_id)
        if report is None:
            return None
        found, verdict = report.get("detection") or {}, report.get("verdict") or {}
        causes = [s["summary"] for s in report.get("suspects") or [] if s["suspect_id"] in verdict.get("cause_ids", [])]
        titles = (report.get("names") or {}).get("titles") or {}
        line = {"incident_id": incident_id, "metric": found.get("metric"), "status": status_of(report),
                "severity": found.get("severity"), "expected": found.get("expected"), "actual": found.get("actual"), "measure": found.get("measure"),
                "verdict": verdict.get("verdict"), "created_at": self.created_at(report), "day": found.get("day"),
                "result": found.get("status"), "finding": verdict.get("finding"), "causes": causes, "headline": (report.get("story") or {}).get("headline"),
                "failed_because": why_failed(report),
                "stopped_at": (stopped := found.get("stopped_step")) and (titles.get(stopped) or stopped),
                "breaks": bool((report.get("location") or {}).get("first_bad_step")),
                "also_wrong": [{key: other[key] for key in ("metric", "actual", "expected", "measure") if key in other} | {"title": titles.get(other["metric"])}
                               for other in report.get("watched") or [] if other["status"] == "incident"]}
        self.summaries[incident_id] = (changed, line)
        return dict(line)

    def created_at(self, report: dict) -> str:
        steps, evidence = steps_of(report), report.get("evidence") or []
        if steps:
            return steps[0]["at"]
        if evidence:
            return evidence[0]["retrieved_at"]
        changed = (self.folder / f"{report['incident_id']}.json").stat().st_mtime
        return datetime.fromtimestamp(changed, timezone.utc).isoformat()

    def fail(self, incident_id: str, reason: str) -> None:
        """Close an incident that was left unfinished, and say why. A half-written file starts again empty."""
        report = self.read(incident_id) or Investigation(incident_id=incident_id).model_dump(mode="json")
        trace = Trace.model_validate(report.get("trace") or {})
        Tracer(trace).state("failed", error=reason)
        report["trace"] = trace.model_dump(mode="json")
        with FILE_LOCK:
            (self.folder / f"{incident_id}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    def close_unfinished(self) -> None:
        """At the start: whatever this API left unfinished cannot be continued. Its run may be tried again."""
        for kept in (self.folder / "earlier").glob("INC-*.json"):       # a round that a person asked for: the earlier result counts again
            report = self.read(kept.stem.rpartition("-")[0])
            if report and status_of(report) not in FINAL:
                put_back(self.folder, report)
        for incident_id in set(self.state["runs"].values()) | set(self.state["signals"].values()):
            if not (self.folder / f"{incident_id}.json").exists():      # someone deleted the report
                self.forget("signals", incident_id)
            elif self.has_ended(incident_id):
                continue
            else:
                self.fail(incident_id, "The API stopped before this investigation was finished")
            self.forget("runs", incident_id)
        self.save_state()

    def forget(self, kind: str, incident_id: str) -> None:
        self.state[kind] = {key: i for key, i in self.state[kind].items() if i != incident_id}

    def has_ended(self, incident_id: str) -> bool:
        report = self.read(incident_id)
        return report is not None and status_of(report) in FINAL


def number(incident_id: str) -> int:
    return int(incident_id.split("-")[1])


def signal_key(signal_id: str) -> str:
    """Only a hash is saved, because the text comes from outside."""
    return hashlib.sha256(signal_id.encode("utf-8")).hexdigest()


def steps_of(report: dict) -> list[dict]:
    return (report.get("trace") or {}).get("items") or []


SAYS = {"PlatformUnavailable": "The company's system could not be read", "PlatformBusy": "The company's system was busy", "NotAvailable": "The company's system did not give something that was needed",
        "SandboxError": "The sandbox could not be used"}


def why_failed(report: dict) -> str | None:
    """The reason of a failed investigation, for a person. The trace keeps the technical text."""
    if status_of(report) != "failed":
        return None
    said = next((step["detail"].get("error") for step in reversed(steps_of(report)) if step["name"] == "failed"), None)
    if not said:
        return "The reason was not saved"
    said = said.replace("The API stopped before", "FAULTLINE was stopped before")
    kind, _, text = said.partition(": ")
    if not re.fullmatch(r"[A-Z]\w+", kind):
        return said
    return f"{SAYS.get(kind, 'Something unexpected went wrong')}: {text.strip() or kind}"


def status_of(report: dict) -> str:
    """The last state in the trace. Older reports have no trace, so their content decides."""
    states = [step["name"] for step in steps_of(report) if step["kind"] == "state"]
    if states:
        return states[-1]
    if not report.get("complete"):
        return "detecting"
    if report.get("verdict"):
        return "verdict_ready"
    normal = (report.get("detection") or {}).get("status") == "normal"
    return "closed_false_alarm" if normal else "closed_report_only"


def progress_of(steps: list[dict]) -> dict:
    states = [step for step in steps if step["kind"] == "state"]
    return {"step": states[-1]["detail"].get("step") if states else None,
            "replay_runs": sum(step["name"] == "replay_run" for step in steps),
            "tool_calls": sum(step["kind"] == "tool_call" for step in steps),
            "llm_calls": sum(step["kind"] == "llm_call" for step in steps)}


def usage_of(reports: list[dict | None]) -> dict:
    """Totals from the saved traces, and for each model with each version of our prompts."""
    reports = [report for report in reports if report]
    steps = [step for report in reports for step in steps_of(report)]
    models: dict[tuple, dict] = {}
    for step in (s for s in steps if s["kind"] == "llm_call"):
        d = step["detail"]
        row = models.setdefault((d["provider"], d["model"], d["prompt_version"]), {
            "provider": d["provider"], "model": d["model"], "prompt_version": d["prompt_version"], "calls": 0,
            "calls_not_used": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0, "list_price_usd": 0})
        row["calls"] += 1
        row["calls_not_used"] += d["outcome"] != "ok"
        row["tokens_in"] += step["tokens_in"]
        row["tokens_out"] += step["tokens_out"]
        row["seconds"] = round(row["seconds"] + (step["duration_ms"] or 0) / 1000, 1)
        row["list_price_usd"] = round(row["list_price_usd"] + (d.get("list_price_usd") or 0), 6)
    return {"incidents": len(reports), "tool_calls": sum(s["kind"] == "tool_call" for s in steps),
            "replay_runs": sum(s["name"] == "replay_run" for s in steps), "llm_calls": sum(m["calls"] for m in models.values()),
            "tokens_in": sum(m["tokens_in"] for m in models.values()), "tokens_out": sum(m["tokens_out"] for m in models.values()),
            "models": list(models.values()),
            "price_note": "What the tokens would cost on the provider's paid plan. The free plan charges nothing"}


def trace_markdown(report: dict) -> str:
    """The trace for a person. The details come from logs and data, so they are shown as plain text."""
    steps = steps_of(report)
    lines = [f"# Reasoning trace of {report['incident_id']}", "", f"Status: `{status_of(report)}`", ""]
    if not steps:
        return "\n".join(lines + ["This report was saved before traces were recorded.", ""])
    lines += ["| Step | Kind | Name | Detail | Evidence | Time (ms) |", "| --- | --- | --- | --- | --- | --- |"]
    for step in steps:
        detail = "; ".join(f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
                           for key, value in step["detail"].items())
        time_ms = "" if step["duration_ms"] is None else step["duration_ms"]
        lines.append(f"| {step['step_id']} | {step['kind']} | {plain_text(step['name'])} | {plain_text(detail)} | "
                     f"{', '.join(step['saved_as'])} | {time_ms} |")
    totals = progress_of(steps)
    lines += ["", f"Totals: {totals['tool_calls']} tool calls, {totals['replay_runs']} of them replay runs, "
                  f"{totals['llm_calls']} LLM calls.", ""]
    return "\n".join(lines)


def plain_text(text: str) -> str:
    """Nothing in the text can end the table cell, or become a link or HTML."""
    text = " ".join(text.split())
    return re.sub(r"([\\`*_|\[\]<>])", r"\\\1", text).replace("\\<", "&lt;").replace("\\>", "&gt;")
