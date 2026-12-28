"""Which part of the company's platform failed. Decided from the evidence with fixed rules, never by the AI."""
from faultline.formats import FailureDomain, Investigation, Layer, Suspect, VerdictType

UNKNOWN = "not known yet"
OF_LAYER = {
    Layer.SCHEMA: "schema or contract", Layer.PERMISSION: "access and connectivity", Layer.INFRA: "infrastructure or configuration",
    Layer.CONFIG: "infrastructure or configuration", Layer.SOURCE: "data quality", Layer.NETWORK: "data quality"}
OF_ERROR = {"denial": "access and connectivity", "quota": "cloud service", "outage": "API and dependencies", "schema": "schema or contract", "code": "application code"}


def find_domains(run: Investigation) -> list[FailureDomain]:
    """The changes to blame say it best, then the job that stopped, then a check on the records."""
    found: dict[str, FailureDomain] = {}

    def add(name: str, why: str, evidence_ids: list[str]) -> None:
        found.setdefault(name, FailureDomain(name=name, why=why, evidence_ids=evidence_ids))

    detection, verdict = run.detection, run.verdict
    for suspect in run.suspects:
        if verdict and suspect.suspect_id in verdict.cause_ids:
            add(domain_of(suspect, run), f"{suspect.change_ref} changed {suspect.target}", suspect.evidence_ids[:1])
    if error := detection.job_error:
        name = OF_ERROR.get(error.kind, "pipeline")
        add(name, f"The job {error.job} stopped: {error.text}", detection.evidence_ids[-1:])
    elif detection.actual is None:
        add("pipeline", detection.jobs or "The number is missing", detection.evidence_ids[-1:])
    if verdict and verdict.verdict == VerdictType.NOT_CAUSED_BY_KNOWN_CHANGE:
        for check in run.checks:
            if check.domain and check.finding == verdict.finding:
                add(check.domain, check.text, check.evidence_ids)
    if not found:
        add(UNKNOWN, "The evidence points to no part of the platform", detection.evidence_ids[:1])
    return list(found.values())


def domain_of(suspect: Suspect, run: Investigation) -> str:
    """Code of a pipeline step is SQL. Any other code is a program."""
    if suspect.layer != Layer.CODE:
        return OF_LAYER[suspect.layer]
    steps = {step.name for step in run.location.steps} if run.location else set()
    named = {suspect.target, suspect.target.split(".")[0], suspect.target.rpartition(".")[2]}
    return "SQL or transformation" if suspect.replayable or named & steps else "application code"
