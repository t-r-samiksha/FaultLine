"""Call the model, keep a record of every call, and stay within the limits. Use one client per investigation.

Environment variables. Nothing here has a default model, so without LLM_MODEL the LLM is off.

    LLM_ENABLED=true
    LLM_PROVIDER=anthropic
    LLM_MODEL=claude-haiku-5-5
    LLM_API_KEY=...
    LLM_EFFORT=medium           optional: low, medium, high, xhigh or max
    LLM_TIMEOUT_SECONDS=30      optional

The current Claude models accept no temperature and no seed, so the same question can get different words.
"""
import hashlib
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Protocol

from pydantic import BaseModel, ValidationError

from faultline.llm.formats import CallRecord
from faultline.llm.prompts import PROMPT_VERSION, RETRY, SYSTEM
from faultline.llm.safety import Rejected

MAX_CALLS = 20              # per investigation, retries included
MAX_SECONDS = 120           # of LLM time per investigation
MAX_OUTPUT_TOKENS = 16_000  # the model's thinking counts too
MAX_CHARS = 200_000         # longer input is refused, never cut without saying so
PAUSE_SECONDS = 2           # before trying a busy provider again
EFFORTS = {"low", "medium", "high", "xhigh", "max"}


@dataclass
class Settings:
    provider: str
    model: str
    api_key: str = field(repr=False)
    effort: str = "medium"
    timeout: float = 30


@dataclass
class Reply:
    """What a provider gives back, in our own words."""
    text: str
    stop_reason: str | None
    model: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    request_id: str | None = None


class ModelError(Exception):
    """The provider gave no answer. The reason never holds the provider's own message."""

    def __init__(self, reason: str, retry: bool, busy: bool = False):
        super().__init__(reason)
        self.reason, self.retry, self.busy = reason, retry, busy


class Model(Protocol):
    library: str

    def send(self, system: str, user: str, schema: dict, timeout: float) -> Reply: ...


class ClaudeModel:
    """The only code that knows Claude's API. It gives the model no tools."""

    def __init__(self, settings: Settings):
        import anthropic                # here, so that nothing else needs the library
        self.sdk, self.settings = anthropic, settings
        self.library = f"anthropic {anthropic.__version__}"
        # We retry ourselves, so that every attempt is recorded and counted.
        self.client = anthropic.Anthropic(api_key=settings.api_key, max_retries=0)

    def send(self, system: str, user: str, schema: dict, timeout: float) -> Reply:
        sdk = self.sdk
        try:
            message = self.client.with_options(timeout=sdk.Timeout(timeout, connect=min(5, timeout))).messages.create(
                model=self.settings.model, max_tokens=MAX_OUTPUT_TOKENS, system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.settings.effort, "format": {"type": "json_schema", "schema": schema}})
        except sdk.APITimeoutError:     # a kind of APIConnectionError, so it comes first
            raise ModelError("the model did not answer in time", retry=True) from None
        except sdk.APIConnectionError:
            raise ModelError("the provider could not be reached", retry=True, busy=True) from None
        except sdk.APIStatusError as error:
            busy = error.status_code in (408, 409, 429) or error.status_code >= 500
            raise ModelError(f"the provider returned error {error.status_code}", retry=busy, busy=busy) from None
        texts = [block.text for block in message.content if block.type == "text"]
        usage = message.usage
        return Reply(text=texts[-1] if texts else "", stop_reason=message.stop_reason, model=message.model,
                     tokens_in=usage.input_tokens + (usage.cache_creation_input_tokens or 0)
                     + (usage.cache_read_input_tokens or 0),
                     tokens_out=usage.output_tokens, request_id=message._request_id)


PROVIDERS = {"anthropic": ClaudeModel}

# Only end_turn is a full answer. For the others: the reason, and whether asking again can help.
STOPPED = {
    "max_tokens": ("the answer was cut off because it was too long", True),
    "schema_enforcement_failed": ("the answer did not fit the required format", True),
    "refusal": ("the model refused to answer", False),
    "model_context_window_exceeded": ("the input was too long for the model", False),
}


class LLMClient:
    def __init__(self, model: Model | None, settings: Settings | None = None, why_off: str | None = None):
        self.model, self.settings, self.why_off = model, settings, why_off
        self.calls: list[CallRecord] = []
        self.seconds_used = 0.0

    @classmethod
    def from_env(cls, env=os.environ) -> "LLMClient":
        """A missing or wrong setting turns the LLM off. It never stops FAULTLINE."""
        if env.get("LLM_ENABLED", "").strip().lower() not in ("true", "1", "yes", "on"):
            return cls(None, why_off="it is turned off")
        missing = [name for name in ("LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY") if not env.get(name, "").strip()]
        if missing:
            return cls(None, why_off=f"not set: {', '.join(missing)}")
        provider = env["LLM_PROVIDER"].strip().lower()
        if provider not in PROVIDERS:
            return cls(None, why_off="LLM_PROVIDER is not one we support")
        effort = env.get("LLM_EFFORT", "").strip().lower() or "medium"
        if effort not in EFFORTS:
            return cls(None, why_off="LLM_EFFORT is not valid")
        try:
            timeout = float(env.get("LLM_TIMEOUT_SECONDS", "").strip() or 30)
        except ValueError:
            timeout = 0
        if not 1 <= timeout <= MAX_SECONDS:
            return cls(None, why_off="LLM_TIMEOUT_SECONDS is not valid")
        settings = Settings(provider, env["LLM_MODEL"].strip(), env["LLM_API_KEY"].strip(), effort, timeout)
        try:
            return cls(PROVIDERS[provider](settings), settings)
        except ImportError:
            return cls(None, why_off=f"the {provider} library is not installed")
        except Exception as error:      # its message could hold the key, so only the type is kept
            return cls(None, why_off=f"the client could not start ({type(error).__name__})")

    def ask(self, task: str, user: str, answer_format: type[BaseModel], check: Callable[[BaseModel], None]):
        """Ask once, and once more if that can help. Returns the checked answer, or None with the reason."""
        if self.model is None:
            return None, self.why_off
        if len(user) > MAX_CHARS:
            return None, f"the input is longer than {MAX_CHARS} characters"
        reason, prompt = "", user
        for attempt in (1, 2):
            left = MAX_SECONDS - self.seconds_used
            if len(self.calls) >= MAX_CALLS:
                return None, f"the limit of {MAX_CALLS} LLM calls was reached"
            if left < 1:
                return None, f"the limit of {MAX_SECONDS} seconds of LLM time was reached"
            reply, answer, began, at = None, None, time.monotonic(), datetime.now(timezone.utc)
            timeout, busy = min(self.settings.timeout, left), False
            try:
                reply = self.model.send(SYSTEM, prompt, answer_format.model_json_schema(), timeout)
                answer, reason, retry = read(reply, answer_format, check)
            except ModelError as error:
                reason, retry, busy = error.reason, error.retry, error.busy
            except Exception as error:  # nothing here may stop the investigation
                reason, retry = f"an unexpected error ({type(error).__name__})", False
            seconds = time.monotonic() - began
            self.seconds_used += seconds
            self.record(task, attempt, prompt, timeout, reply, seconds, at, reason or "ok")
            if answer is not None:
                return answer, None
            if not retry:
                break
            if busy and attempt == 1:
                time.sleep(PAUSE_SECONDS)
                self.seconds_used += PAUSE_SECONDS
            # After a timeout there was no answer to correct, so the same question is asked again.
            prompt = user if reply is None else user + RETRY.format(reason=reason)
        return None, reason

    def record(self, task, attempt, prompt, timeout, reply: Reply | None, seconds, at, outcome: str) -> None:
        settings = self.settings
        self.calls.append(CallRecord(
            task=task, attempt=attempt, provider=settings.provider, model=settings.model, library=self.model.library,
            prompt_version=PROMPT_VERSION, prompt_sha256=hashlib.sha256((SYSTEM + prompt).encode()).hexdigest(),
            settings={"effort": settings.effort, "max_output_tokens": MAX_OUTPUT_TOKENS,
                      "timeout_seconds": round(timeout, 1), "temperature": "not supported", "seed": "not supported"},
            model_answered=reply and reply.model, tokens_in=reply and reply.tokens_in,
            tokens_out=reply and reply.tokens_out, request_id=reply and reply.request_id,
            stop_reason=reply and reply.stop_reason, duration_ms=round(1000 * seconds), outcome=outcome, at=at))


def read(reply: Reply, answer_format: type[BaseModel], check) -> tuple[BaseModel | None, str, bool]:
    """The checked answer, or None with the reason and whether to ask again. A partial answer is never read."""
    if reply.stop_reason != "end_turn":
        return None, *STOPPED.get(reply.stop_reason, ("the model stopped for an unexpected reason", False))
    try:
        answer = answer_format.model_validate_json(reply.text)
        check(answer)
    except ValidationError:
        return None, "it did not fit the required format", True
    except Rejected as error:
        return None, str(error), True
    return answer, "", False
