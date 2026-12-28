"""Save every fact with an ID before it is used. One JSON file per run."""
import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from faultline.engine.trace import Tracer
from faultline.formats import Evidence, Investigation
from faultline.security.masking import mask

FILE_LOCK = threading.Lock()        # so the API never reads a report that is half written


def result_hash(result) -> str:
    text = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class UnknownEvidence(ValueError):
    """The report cites something that was never retrieved."""


def cited_ids(value) -> set[str]:
    """Every evidence ID used anywhere in a report."""
    if isinstance(value, list):
        return set().union(*map(cited_ids, value))
    if isinstance(value, dict):
        own = set(value.get("evidence_ids") or []) | {value.get("evidence_id"), value.get("first_bad_evidence")}
        return (own - {None}).union(*map(cited_ids, value.values()))
    return set()


def reject_unknown_ids(run: Investigation) -> None:
    """A report may only cite evidence that was saved."""
    unknown = cited_ids(run.model_dump(exclude={"evidence"})) - {e.evidence_id for e in run.evidence}
    if unknown:
        raise UnknownEvidence(f"The report cites unknown evidence: {', '.join(sorted(unknown))}")


class EvidenceLog:
    def __init__(self, folder: Path, on_step=None):
        folder.mkdir(parents=True, exist_ok=True)
        numbers = [int(m[1]) for f in folder.iterdir() if (m := re.fullmatch(r"INC-(\d+)\.json", f.name))]
        incident_id = f"INC-{max(numbers, default=0) + 1:04d}"
        self.path = folder / f"{incident_id}.json"
        self.path.touch(exist_ok=False)         # never overwrite an earlier run
        self.run = Investigation(incident_id=incident_id)
        self.trace = Tracer(self.run.trace, on_step)
        self.changes_not_read: list[str] = []       # then nobody may say that no known change caused it
        self.save()

    @classmethod
    def again(cls, path: Path, run: Investigation, on_step=None) -> "EvidenceLog":
        """A new investigation under the ID of an earlier one. The caller has kept the earlier report."""
        log = cls.__new__(cls)
        log.path, log.run, log.changes_not_read = path, run, []
        log.trace = Tracer(run.trace, on_step)
        log.save()
        return log

    def record(self, fact) -> str:
        """Mask and save one fact, then return its ID. Callers go on to use the masked result."""
        fact.request, fact.result = mask(fact.request), mask(fact.result)
        evidence_id = f"EV-{len(self.run.evidence) + 1:04d}"
        self.run.evidence.append(Evidence(
            evidence_id=evidence_id, source=fact.source, request=fact.request, result=fact.result,
            result_sha256=result_hash(fact.result), retrieved_at=datetime.now(timezone.utc)))
        self.trace.saved(fact, evidence_id)
        self.save()
        return evidence_id

    def save(self) -> None:
        with FILE_LOCK:
            self.path.write_text(self.run.model_dump_json(indent=2), encoding="utf-8")
