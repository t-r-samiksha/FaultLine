"""The fixed formats for what goes to the LLM and what may come back.

An answer with an extra field, such as "verdict" or "confidence", is rejected. Every field is required, and lists
have no upper limit here, because the provider refuses schemas with other rules. Our code checks the rest.
"""
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from faultline.formats import Layer, VerdictType


# What we send

class SourceText(BaseModel):
    """One piece of text to read. With no evidence ID it can be read, but not cited."""
    kind: str                           # such as "log", "note" or "commit message"
    evidence_ids: list[str] = []
    text: str


class AllowedCheck(BaseModel):
    """One read-only check that our own code can run. The LLM can only name its check_id."""
    check_id: str
    description: str


# What may come back

class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SuspiciousInstruction(Answer):
    """Text in the data that tries to give orders."""
    quote: str
    evidence_ids: list[str] = Field(min_length=1)


class ExtractedChange(Answer):
    """A lead, not a suspect. Our own code must confirm it before any check may use it."""
    summary: str
    layer: Layer
    target: str
    effective_at: AwareDatetime | None
    quote: str
    evidence_ids: list[str] = Field(min_length=1)

    @field_validator("layer", mode="before")
    @classmethod
    def small_letters(cls, value):      # some models change the capitals of fixed values
        return value.lower() if isinstance(value, str) else value


class ExtractedChanges(Answer):
    changes: list[ExtractedChange]
    suspicious_instructions: list[SuspiciousInstruction]
    missing_information: list[str]


class Idea(Answer):
    """Something that might explain the problem, and the check that would test it."""
    idea: str
    evidence_ids: list[str] = Field(min_length=1)
    check_id: str | None


class NextCheck(Answer):
    ideas: list[Idea]
    next_check_id: str | None
    reason: str
    suspicious_instructions: list[SuspiciousInstruction]
    missing_information: list[str]


class FirstGuess(Answer):
    """The change to look at first. It is compared with the proof later, and used for nothing else."""
    suspect_id: str
    reason: str
    evidence_ids: list[str] = Field(min_length=1)
    suspicious_instructions: list[SuspiciousInstruction]


class Sentence(Answer):
    text: str
    evidence_ids: list[str] = Field(min_length=1)


class ReportText(Answer):
    """Only the wording. Our code adds the verdict."""
    sentences: list[Sentence] = Field(min_length=1)
    suspicious_instructions: list[SuspiciousInstruction]


class FixDraft(Answer):
    """One SELECT for one step. Our code tests it like every other fix."""
    title: str
    sql: str


class FixDrafts(Answer):
    drafts: list[FixDraft]


class ColumnPair(Answer):
    ours: str
    theirs: str


class FileGuess(Answer):
    """What a file may be. A person confirms it, and our code checks that the columns exist."""
    file: str
    role: str
    columns: list[ColumnPair]


class FileGuesses(Answer):
    files: list[FileGuess]


class LogChange(Answer):
    """A change that a log describes. It counts only when our code finds the exact quote in the file."""
    file: str
    quote: str
    layer: str
    target: str


class LogChanges(Answer):
    changes: list[LogChange]


# What the rest of FAULTLINE gets

class Report(BaseModel):
    """The LLM's sentences, with the verdict and the gaps copied from the Verdict by our code."""
    verdict: VerdictType
    finding: str | None
    sentences: list[Sentence]
    missing: list[str]
    would_settle: list[str]


class CallRecord(BaseModel):
    """One call to the model. Tokens are None when the provider did not tell us, such as after a timeout."""
    task: str
    attempt: int
    provider: str
    model: str                          # the model we asked for
    model_answered: str | None = None   # the model that answered, as the provider names it
    library: str                        # the client library and its version
    prompt_version: str
    prompt_sha256: str
    settings: dict[str, Any]
    tokens_in: int | None = None
    tokens_out: int | None = None
    list_price_usd: float | None = None     # what these tokens cost on the paid plan. The free plan charges nothing
    duration_ms: int
    request_id: str | None = None
    stop_reason: str | None = None
    outcome: str                        # "ok", or why the answer was not used
    at: datetime


class FoundInstruction(BaseModel):
    """An instruction found in the data. Our own scan also works when the LLM is off."""
    quote: str
    evidence_ids: list[str]
    found_by: Literal["scan", "llm"]


class LLMResult(BaseModel):
    """What every task returns. It never raises, so the engine can always go on."""
    status: Literal["ok", "unavailable"]
    message: str                        # "ok" or "LLM unavailable"
    reason: str | None = None           # why it is unavailable
    output: ExtractedChanges | NextCheck | FirstGuess | Report | FixDrafts | FileGuesses | LogChanges | None = None
    instructions_found: list[FoundInstruction] = []
    calls: list[CallRecord] = []
