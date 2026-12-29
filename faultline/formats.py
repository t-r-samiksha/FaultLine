"""The shared formats. Every part of FAULTLINE passes these around, so agree on them first."""
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class Layer(StrEnum):
    CODE = "code"
    CONFIG = "config"
    SCHEMA = "schema"
    PERMISSION = "permission"
    INFRA = "infra"
    SOURCE = "source"
    NETWORK = "network"


class SuspectStatus(StrEnum):
    OPEN = "open"
    DROPPED = "dropped"     # cannot affect the number
    CLEARED = "cleared"     # tested, not needed for the problem
    CAUSE = "cause"
    ALSO_HARM = "also_harm" # not the cause, but records are wrong because of it


class VerdictType(StrEnum):
    PROVEN = "PROVEN"
    SUPPORTED = "SUPPORTED"
    NOT_CAUSED_BY_KNOWN_CHANGE = "NOT_CAUSED_BY_KNOWN_CHANGE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class Evidence(BaseModel):
    """One fact the agent actually retrieved."""
    evidence_id: str
    source: str
    request: str
    result: Any
    result_sha256: str
    retrieved_at: datetime


class Commit(BaseModel):
    """What the code repository says about a change. All of it is text that somebody wrote, so it is data. It proves nothing by itself."""
    found: bool
    why: str | None = None          # when no commit holds the SQL that ran
    commit: str | None = None
    author: str | None = None
    at: datetime | None = None
    message: str | None = None
    file: str | None = None
    ends_with_line_break: bool = False      # the file in the repository, for a patch that Git accepts
    diff: str | None = None
    link: str | None = None
    evidence_id: str


class Suspect(BaseModel):
    """One recent change that might be the cause."""
    suspect_id: str
    change_ref: str             # the ID the platform gave this change
    summary: str
    layer: Layer
    target: str
    effective_at: datetime
    before_ref: str | None = None
    after_ref: str | None = None
    feeds_metric: bool | None = None    # None when we cannot tell
    could_alter: bool | None = None     # the source data or the calculation. None is treated as yes
    could_alter_reason: str | None = None
    would_settle: str | None = None     # what we would need to know to rule it in or out
    undo: str | None = None             # how the sandbox removes it, in plain words
    replayable: bool
    status: SuspectStatus = SuspectStatus.OPEN
    reason: str | None = None
    commit: Commit | None = None    # only for SQL, when a code repository is connected
    system: str | None = None       # the company's other system that listed it. None: the platform itself
    from_note: bool = False         # a team note led to it, and our own search had not listed it
    older: bool = False             # made more than a week before the number went wrong
    replaced_by: str | None = None  # the next change of the same thing, which started from what this one left
    evidence_ids: list[str] = Field(min_length=1)


class Claim(BaseModel):
    """One link in the causal chain. It must point to evidence."""
    text: str
    evidence_ids: list[str] = Field(min_length=1)


class CheckOutcome(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    UNKNOWN = "unknown"


class CheckResult(BaseModel):
    """One evidence check. suspect_id is None when the check is about the records, not a change."""
    kind: str
    suspect_id: str | None = None
    result: CheckOutcome
    text: str
    finding: str | None = None      # what it means if it holds, in the connector's words
    domain: str | None = None       # the failure domain that this finding belongs to, if the connector says so
    real: bool | None = None        # True: the records really are bad. False: the source data is wrong. None: the connector does not say
    evidence_ids: list[str] = Field(min_length=1)


class Verdict(BaseModel):
    verdict: VerdictType
    confidence: Literal["High", "Medium", "Low"] | None = None    # by the fixed rule in verdict.py. None in older reports
    finding: str | None = None      # what happened, when no known change is to blame
    cause_ids: list[str] = []
    causal_chain: list[Claim] = []
    missing: list[str] = []
    would_settle: list[str] = []    # for INSUFFICIENT_EVIDENCE: the information that would decide it

    @model_validator(mode="after")
    def check_honesty(self):
        if self.verdict in (VerdictType.PROVEN, VerdictType.SUPPORTED):
            if not self.cause_ids or not self.causal_chain:
                raise ValueError("a proven or supported verdict needs a cause and a causal chain")
        if self.verdict == VerdictType.INSUFFICIENT_EVIDENCE and not self.missing:
            raise ValueError("say what evidence is missing")
        return self


class DetectionStatus(StrEnum):
    INCIDENT = "incident"
    NORMAL = "normal"
    UNCERTAIN = "uncertain"     # too little history to tell


class Measure(BaseModel):
    """What kind of number it is, and from which difference on it counts. Set once, and then used by every part of FAULTLINE."""
    kind: Literal["percent", "rate", "count", "amount", "duration"] = "percent"
    unit: str | None = None                             # such as EUR or minutes, in the company's words
    bad_when: Literal["lower", "higher"] | None = None  # None when the connector does not say it
    min_change: float = 2.0     # a smaller change is never an incident
    min_spread: float = 0.5     # the smallest normal variation from day to day
    past_change: float = 0.1    # a past day that moved less than this only differs by rounding
    gap: float = 0.5            # the sandbox must match the live number this closely
    digits: int = 2


class ChangedDay(BaseModel):
    """A past day that no longer shows the number it was first published with."""
    day: date
    first: float
    now: float | None           # None when the number is gone
    undone: float | None = None     # what the sandbox gives with every cause undone. Only for the days it re-ran


class JobError(BaseModel):
    """Why a job stopped, read from its log."""
    job: str
    kind: str                   # denial, quota, outage, schema, code or other
    object: str | None          # what it could not use
    account: str | None
    text: str


class Detection(BaseModel):
    """Is the latest number a real incident?"""
    status: DetectionStatus
    metric: str
    day: date
    actual: float | None        # None when the number is missing or late
    expected: float | None = None
    change: float | None = None
    score: float | None = None
    severity: str | None = None
    measure: Measure = Field(default_factory=Measure)
    looks_better: bool | None = None    # it moved in the good direction, and can still be wrong. None when we do not know the direction
    why: str | None = None              # why we cannot judge it
    warning: str | None = None          # a slow change, or a level that has lasted for weeks. Never a proof
    shown: float | None = None          # with actual None: the number that the platform still shows, from before the run that failed
    may_miss: date | None = None        # a later day that perhaps should have a number already
    since: date | None = None           # the first day of a problem that has lasted for weeks
    compare_days: list[date] = []       # the days that count as normal, if they are not simply the past eight weeks
    wrong_days: list[date] = []         # past days with an incident of their own, so they are not normal
    jobs: str | None = None     # how the pipeline's last run went
    failed_step: str | None = None      # set when the number is missing and the sandbox could repeat the failure
    failed_error: str | None = None
    stopped_step: str | None = None     # the first job that failed, when the number is missing
    job_error: JobError | None = None   # the first job that stopped, whatever the reason
    past: dict[date, float] = {}        # past values as first published. Empty when the platform keeps no record
    seen: dict[date, float] = {}        # then these: the past values that today was compared with, as the platform shows them now
    moved_from: float | None = None     # this day showed another number before, and moved far from it. Then that number is what is normal
    changed_days: list[ChangedDay] = []
    past_check: str | None = None       # what comparing the past days with their first numbers showed
    jobs_evidence: str | None = None    # where the job runs were read
    evidence_ids: list[str] = Field(min_length=1)


class StepResult(BaseModel):
    """One pipeline step compared with normal. ok is None when it could not be checked."""
    name: str
    ok: bool | None
    has_checks: bool = True     # False when the company has no check for this step. That is not a gap in the investigation
    finding: str | None = None
    notes: list[str] = []       # unusual, but not a fault on its own
    evidence_ids: list[str] = []


class SharedValue(BaseModel):
    """Something the affected records have in common."""
    field: str
    value: str
    records: int
    bad: int
    explains_pct: float         # how much of the extra bad records it accounts for, never more than 100
    evidence_ids: list[str] = []


class Location(BaseModel):
    first_bad_step: str | None = None
    steps: list[StepResult] = []
    shared_by_affected: list[SharedValue] = []
    few_records: str | None = None      # when the day has so few records that chance alone could move a share
    few_records_evidence: list[str] = []
    priority_bad: int | None = None     # in the shared group, or the whole day if there is none, plus any other wrong number
    first_bad_at: datetime | None = None
    first_bad_evidence: str | None = None
    missing: list[str] = []
    evidence_ids: list[str] = []


class ReplayRun(BaseModel):
    """One run of the pipeline in the sandbox."""
    run_id: str
    purpose: str
    changes_on: list[str]
    older_on: list[str] = []            # older changes that were left in place, not tested in this run
    metric_value: float | None = None
    is_bad: bool | None = None          # None when the run failed
    failed_step: str | None = None      # the step that the database refused, and what it said
    error: str | None = None
    duration_ms: int
    evidence_id: str


class Moved(BaseModel):
    """What undoing some changes did to a number that stayed bad."""
    suspect_ids: list[str]
    metric: str
    before: float
    after: float
    evidence_ids: list[str] = Field(min_length=1)


class ReplayOutcome(BaseModel):
    """What replay showed. This is not a verdict."""
    ran: bool = False
    reproduced_live: bool = False
    still_bad_with_all_undone: bool | None = None
    cause_ids: list[str] = []
    cause_sets: list[list[str]] = []    # the separate causes. Each one can need several changes
    confirmed_both_ways: bool = False   # undoing any one change of the cause fixes the number
    confirmed_separately: bool = False  # several causes, each confirmed with the others undone
    could_not_undo: list[str] = []      # changes that feed the number but stayed on in every run
    not_ruled_out: list[str] = []       # not tested, and able to alter the source data or the calculation
    undone_matches_live: bool = True    # False when undoing every change moved the number but did not fix it
    moved: list[Moved] = []             # which undos moved it
    also_moved: list[Moved] = []        # with every cause undone: changes that still move the number, but too little to make it wrong
    also_harm: list[list[str]] = []     # with every cause undone: sets of changes because of which records are still wrong, although the number is normal
    also_harm_checked: bool = False     # the search for them finished. False in older reports
    lost_old_version: list[str] = []    # those that could be undone if the old version were still known
    older_not_tested: list[str] = []    # older changes that touch the same steps, and stayed on in every run
    not_read: list[str] = []            # systems of the company that did not answer, so a change may be missing here
    no_live_number: bool = False        # a job failed, so there was only its error to compare with
    runs: list[ReplayRun] = []
    missing: list[str] = []
    evidence_ids: list[str] = []

    @property
    def proven(self) -> bool:
        return bool(self.cause_ids) and (self.confirmed_both_ways or self.confirmed_separately)


class ImpactGroup(BaseModel):
    """Records with the same result in the bad run, and the same result once the causes are undone."""
    name: str
    label: str
    records: int
    by_priority: dict[str, int]
    truly_bad: int | None = None    # only for missing records: how many are bad once they are counted
    difference: float | None = None     # the values of these records in the bad run, less their right values. None when records have no value


class ImpactResult(BaseModel):
    """The bad run compared with one other run."""
    undone: list[str]           # the changes that were undone in that run
    label: str
    run_id: str
    groups: list[ImpactGroup]


class Alone(BaseModel):
    """One change of a cause that needs several, with the others taken back."""
    suspect_id: str
    records: int | None         # None when no run shows it


class CauseImpact(BaseModel):
    """What one cause did by itself, with every other cause taken back."""
    cause_ids: list[str]
    records: int                # with a wrong result because of it
    run_id: str
    difference: float | None = None     # in the unit of the number, when records have a value
    alone: list[Alone] = []     # only when the cause needs several changes


class Overlap(BaseModel):
    """How the records of separate causes fit together. A record can be wrong because of one cause, of several, or only of all at once."""
    total: int                  # with a wrong result, each counted once
    several: int                # wrong because of more than one cause, so each of these causes counts it
    only_together: int          # wrong only while the causes act together, so no cause alone counts it
    only_alone: int             # wrong with one cause alone, but right with all of them


class Impact(BaseModel):
    """What the incident did to the records of its own day. Counted, never estimated."""
    day: date
    available: bool
    due: int | None = None
    due_by_priority: dict[str, int] = {}
    summary: str | None = None          # only when there is more than one cause
    groups: list[ImpactGroup] = []      # empty when the results differ, because we do not know which is right
    results: list[ImpactResult] = []    # one for each run it was compared with, when there is more than one
    difference: float | None = None     # the total of every record in the bad run, less the right total
    difference_text: str | None = None
    partly: bool = False                # the changes explain only a part. The number is still wrong without them
    causes: list[CauseImpact] = []      # one for each separate cause, when the runs show it
    also: list[CauseImpact] = []        # the same for each smaller mistake next to the causes
    left_wrong: int = 0                 # records that stay wrong when only the causes are undone
    not_compared: list[str] = []        # comparisons that were not possible, and why
    compared_runs: list[str] = []       # the bad run, then the runs it was compared with
    reasons: list[str] = []             # why there are no groups
    past_days: list[ChangedDay] = []    # past days whose number changed, whatever the verdict is
    past_summary: str | None = None
    overlap: Overlap | None = None      # with several causes: why their counts do not simply add up
    evidence_ids: list[str] = Field(min_length=1)


class Lead(BaseModel):
    """A change that a team note mentions, as the LLM read it. Our own code decides whether it is confirmed."""
    summary: str
    layer: Layer
    target: str
    quote: str                  # an exact copy from the note
    note: str
    status: Literal["confirmed", "unconfirmed"]     # confirmed: it happened. Not: it is the cause
    suspect_id: str | None = None
    why: str
    evidence_ids: list[str] = Field(min_length=1)


class FoundOrder(BaseModel):
    """Text in the notes that tries to give orders. It is reported and never followed."""
    quote: str
    evidence_ids: list[str]
    found_by: Literal["scan", "llm"]


class FurtherCheck(BaseModel):
    """A check from our fixed list that the LLM picked. Our code ran it, and its result is evidence. See Round for all of them."""
    check_id: str
    question: str
    why: str                    # the LLM's reason, a suggestion only
    rows: int
    evidence_ids: list[str] = Field(min_length=1)


class Round(BaseModel):
    """One round for an open case: what was unknown, which check was chosen and why, what came back, and what that changed."""
    number: int
    unknown: str
    check_id: str
    question: str
    chosen_by: Literal["ai", "fixed order"]
    why: str                    # a suggestion or our fixed reason, never evidence
    rows: int = 0               # rows that were read, or replay runs that were made
    came_back: str
    changed: str
    evidence_ids: list[str] = []


class Assistant(BaseModel):
    """Everything the LLM added. Suggestions, not proof."""
    status: Literal["ok", "partly", "unavailable", "off"]
    reason: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    used: bool = False          # at least one answer was accepted
    notes: str | None = None    # what there was to read
    leads: list[Lead] = []
    instructions_found: list[FoundOrder] = []
    missing_information: list[str] = []
    ideas: list[Claim] = []
    checks: list[FurtherCheck] = []
    waited_seconds: float = 0   # for a free limit. Not part of the LLM time
    evidence_ids: list[str] = []


class Suspicion(BaseModel):
    """The change that the AI suspected most before the first replay. It never changed the search or the verdict."""
    suspect_id: str
    reason: str
    evidence_ids: list[str]
    asked_at: datetime


class SeenBefore(BaseModel):
    """A solved incident that looked like this one. A hint for a person and for the order of the tests. It is no evidence."""
    incident_id: str
    title: str
    step: str | None = None         # the same first wrong step
    groups: list[str] = []          # the same groups of records
    suspect_ids: list[str] = []     # changes of the same kind as its cause
    causes: list[str] = []          # what caused it


class WrittenReport(BaseModel):
    """The verdict in plain words. The verdict itself is in Verdict."""
    written_by: Literal["llm", "template"]
    sentences: list[Claim]


class TraceStep(BaseModel):
    """One step of the investigation. saved_as is a link, not a citation: only the report cites evidence."""
    step_id: int
    kind: Literal["state", "tool_call", "llm_call", "rule"]
    name: str
    detail: dict = {}
    saved_as: list[str] = []
    tokens_in: int = 0
    tokens_out: int = 0
    duration_ms: int | None = None
    at: datetime


class TraceTotals(BaseModel):
    tool_calls: int = 0
    replay_runs: int = 0        # these are tool calls too
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


class Trace(BaseModel):
    items: list[TraceStep] = []
    totals: TraceTotals = Field(default_factory=TraceTotals)


class NotedChange(BaseModel):
    """A change that an engineer's note points to, found in the company's own records, and what testing it showed."""
    change_ref: str
    summary: str
    result: str = "Not tested yet"


class EarlierResult(BaseModel):
    """What an investigation of the same incident said before a person sent it back. The full report is in `file`."""
    round: int
    verdict: str | None
    causes: list[str]
    file: str


class SentBack(BaseModel):
    """Why this incident was investigated again. The note only chooses what is tested. It is never evidence."""
    round: int
    note: str
    name: str                   # typed by the person, and not verified
    at: datetime
    points_to: list[NotedChange]


class FailureDomain(BaseModel):
    """The part of the platform that failed."""
    name: str
    why: str
    evidence_ids: list[str]


class Event(BaseModel):
    """One line of the timeline. A decision of a person has no evidence ID."""
    at: datetime
    kind: Literal["change", "run", "first_bad", "detected", "verdict", "decision", "recovery", "clock"]
    text: str
    suspect_id: str | None = None
    evidence_ids: list[str] = []


class Names(BaseModel):
    """The connector's own words, so that the page can speak them. Without them it shows the technical names in a readable form."""
    records: str = "records"
    good: str = "good"
    bad: str = "bad"
    titles: dict[str, str] = {}     # of steps, metrics and columns


class Story(BaseModel):
    """The result in plain sentences, from fixed templates."""
    headline: str | None = None     # what happened, in one sentence
    causes: str | None = None       # whether the causes work together or each alone
    counts: str | None = None       # how the counts of separate causes add up
    also: list[str] = []            # changes next to the cause that did harm too, each with its count


class Healed(BaseModel):
    """The pipeline with the causes undone and everything else in place. The recovery check compares the company's real results with it."""
    numbers: dict[str, float]
    counts: list[dict] | None = None    # [{priority, result, records}]. None when the records could not be read
    without_small: "Healed | None" = None       # the same without the smaller mistakes, if there are any. Only this is right


class Investigation(BaseModel):
    """One saved run."""
    incident_id: str
    platform: str | None = None         # the name of its connector
    platform_title: str | None = None   # the company's name, as people see it
    complete: bool = False
    run_key: str | None = None          # the pipeline run it is about
    run_at: datetime | None = None      # when that run started, if it did not fail. It shows how long after its day a number comes
    earlier: list[EarlierResult] = []   # oldest first, when a person sent the incident back
    sent_back: SentBack | None = None   # the newest note
    next_steps: list[str] = []          # for a job that stopped outside the sandbox's reach. Each says that it was not tested
    detection: Detection | None = None
    watched: list[Detection] = []       # the other numbers we checked
    location: Location | None = None
    suspects: list[Suspect] = []
    replay: ReplayOutcome | None = None
    checks: list[CheckResult] = []
    rounds: list[Round] = []            # further checks for an open case, before the verdict
    rounds_stopped: str | None = None   # why they ended early
    verdict: Verdict | None = None      # None when nothing is wrong
    healed: Healed | None = None        # only for a proven cause
    no_copy: str | None = None          # why a person cannot try this incident again. None also in older reports
    not_looked_at: list[str] = []       # what no check covered, such as changes from long ago
    impact: Impact | None = None        # None when nothing is wrong
    domains: list[FailureDomain] = []   # which part of the platform failed
    timeline: list[Event] = []
    names: Names | None = None
    story: Story | None = None
    report: WrittenReport | None = None         # None when nothing is wrong
    assistant: Assistant | None = None          # None when nothing is wrong
    seen_before: SeenBefore | None = None       # a hint from incident memory
    first_suspicion: Suspicion | None = None    # None when the AI was off, did not answer, or had nothing to choose
    trace: Trace = Field(default_factory=Trace)
    evidence: list[Evidence] = []
