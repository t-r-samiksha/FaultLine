"""Call the model, keep a record of every call, and stay within the limits. Use one client per investigation.

Environment variables. Nothing here has a default model, so without LLM_MODEL the LLM is off.

    LLM_API_KEY=...             without a key the LLM is off
    LLM_PROVIDER=groq           or anthropic
    LLM_MODEL=openai/gpt-oss-20b
    LLM_ENABLED=false           optional: turns the LLM off although there is a key
    LLM_EFFORT=low              optional: low, medium or high. Claude also takes xhigh and max
    LLM_TIMEOUT_SECONDS=30      optional

The same question can get different words. Claude takes no temperature and no seed. Groq takes both, but does not promise
the same answer.
"""
import hashlib
import json
import os
import platform
import time
import urllib.error
import urllib.request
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
MAX_WAIT_SECONDS = 150      # for a rate limit, per investigation. Not part of the LLM time

# US dollars for 1M tokens in and out on the paid plan, from the provider's page on 2026-12-25. For information only.
LIST_PRICES = {"openai/gpt-oss-20b": (0.17, 0.36)}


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

    def __init__(self, reason: str, retry: bool, busy: bool = False, wait: float | None = None):
        """wait is how many seconds the provider asked us to wait, when we reached its limit."""
        super().__init__(reason)
        self.reason, self.retry, self.busy, self.wait = reason, retry, busy, wait


class Model(Protocol):
    """A model may also set max_output_tokens, max_chars, temperature and seed. The defaults are in LLMClient."""
    library: str

    def send(self, system: str, user: str, schema: dict, timeout: float) -> Reply: ...


class ClaudeModel:
    """The only code that knows Claude's API. It gives the model no tools."""
    efforts, default_effort = ("low", "medium", "high", "xhigh", "max"), "medium"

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


class GroqModel:
    """The only code that knows Groq's API. It gives the model no tools, and needs no extra library.

    The free plan allows 8,000 tokens a minute, so a request and its reply stay under 6,000 together."""
    url = "https://api.groq.com/openai/v1/chat/completions"
    efforts, default_effort = ("low", "medium", "high"), "low"
    max_output_tokens = 2_000
    max_chars = 12_000              # with the rules and the format. About 4,000 tokens, at 3 characters each
    temperature, seed = 0, 1        # the provider says the same seed gives the same answer only "best effort"
    stops = {"stop": "end_turn", "length": "max_tokens"}        # its words, in ours

    def __init__(self, settings: Settings):
        self.settings, self.library = settings, f"urllib of Python {platform.python_version()}"

    def send(self, system: str, user: str, schema: dict, timeout: float) -> Reply:
        body = {"model": self.settings.model, "max_completion_tokens": self.max_output_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": self.temperature, "seed": self.seed, "reasoning_effort": self.settings.effort,
                "include_reasoning": False,
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}}
        request = urllib.request.Request(self.url, json.dumps(body).encode(), {
            "Authorization": f"Bearer {self.settings.api_key}", "Content-Type": "application/json", "User-Agent": "python-client/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                found = json.load(answer)
        except urllib.error.HTTPError as error:
            raise self.explain(error) from None
        except TimeoutError:
            raise ModelError("the model did not answer in time", retry=True) from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise ModelError("the model did not answer in time", retry=True) from None
            raise ModelError("the provider could not be reached", retry=True, busy=True) from None
        choice, usage = found["choices"][0], found.get("usage") or {}
        return Reply(text=choice["message"].get("content") or "", stop_reason=self.stops.get(choice["finish_reason"], choice["finish_reason"]),
                     model=found.get("model"), tokens_in=usage.get("prompt_tokens"), tokens_out=usage.get("completion_tokens"),
                     request_id=found.get("id"))

    @staticmethod
    def explain(error: urllib.error.HTTPError) -> ModelError:
        """The provider's own message is never repeated, because it can hold what we sent."""
        if error.code == 429:
            try:
                wait = float(error.headers.get("retry-after") or PAUSE_SECONDS)
            except ValueError:
                wait = PAUSE_SECONDS
            return ModelError("the provider's limit was reached", retry=True, wait=wait)
        if error.code == 400 and b"json_validate_failed" in error.read(10_000):
            return ModelError("the answer did not fit the required format", retry=True)
        busy = error.code in (408, 409) or error.code >= 500
        return ModelError(f"the provider returned error {error.code}", retry=busy, busy=busy)


PROVIDERS = {"anthropic": ClaudeModel, "groq": GroqModel}

# Only end_turn is a full answer. For the others: the reason, and whether asking again can help.
STOPPED = {
    "max_tokens": ("the answer was cut off because it was too long", True),
    "schema_enforcement_failed": ("the answer did not fit the required format", True),
    "refusal": ("the model refused to answer", False),
    "model_context_window_exceeded": ("the input was too long for the model", False),
}


TURNED_OFF = "it is turned off"


class LLMClient:
    def __init__(self, model: Model | None, settings: Settings | None = None, why_off: str | None = None):
        self.model, self.settings, self.why_off = model, settings, why_off
        self.is_off = why_off == TURNED_OFF
        self.calls: list[CallRecord] = []
        self.seconds_used = 0.0
        self.seconds_waited = 0.0                                   # for the provider's limits
        self.on_call: Callable[[CallRecord], None] = lambda _: None     # told about every attempt
        self.must_hurry: Callable[[], bool] = lambda: False             # True: stop waiting, something else needs us

    @classmethod
    def off(cls) -> "LLMClient":
        return cls(None, why_off=TURNED_OFF)

    @classmethod
    def from_env(cls, env=os.environ) -> "LLMClient":
        """A missing or wrong setting turns the LLM off. It never stops FAULTLINE."""
        enabled = env.get("LLM_ENABLED", "").strip().lower() or ("yes" if env.get("LLM_API_KEY", "").strip() else "no")
        if enabled not in ("true", "1", "yes", "on"):
            return cls.off()
        missing = [name for name in ("LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY") if not env.get(name, "").strip()]
        if missing:
            return cls(None, why_off=f"not set: {', '.join(missing)}")
        provider = env["LLM_PROVIDER"].strip().lower()
        if provider not in PROVIDERS:
            return cls(None, why_off="LLM_PROVIDER is not one we support")
        effort = env.get("LLM_EFFORT", "").strip().lower() or PROVIDERS[provider].default_effort
        if effort not in PROVIDERS[provider].efforts:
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

    def ask(self, task: str, user: str, answer_format: type[BaseModel], check: Callable[[BaseModel], None],
            system: str = SYSTEM):
        """Ask once, and once more if that can help. Returns the checked answer, or None with the reason."""
        if self.model is None:
            return None, self.why_off
        schema = answer_format.model_json_schema()
        most, size = getattr(self.model, "max_chars", MAX_CHARS), len(user)
        if most != MAX_CHARS:           # a small limit counts everything we send
            size += len(system) + len(json.dumps(schema))
        if size > most:
            return None, f"the input is longer than {most} characters"
        reason, prompt, attempt = "", user, 1
        while attempt <= 2:
            left = MAX_SECONDS - self.seconds_used
            if len(self.calls) >= MAX_CALLS:
                return None, f"the limit of {MAX_CALLS} LLM calls was reached"
            if left < 1:
                return None, f"the limit of {MAX_SECONDS} seconds of LLM time was reached"
            reply, answer, began, at = None, None, time.monotonic(), datetime.now(timezone.utc)
            timeout, busy, wait = min(self.settings.timeout, left), False, None
            try:
                reply = self.model.send(system, prompt, schema, timeout)
                answer, reason, retry = read(reply, answer_format, check)
            except ModelError as error:
                reason, retry, busy, wait = error.reason, error.retry, error.busy, error.wait
            except Exception as error:  # nothing here may stop the investigation
                reason, retry = f"an unexpected error ({type(error).__name__})", False
            seconds = time.monotonic() - began
            self.seconds_used += seconds
            self.record(task, attempt, system + prompt, timeout, reply, seconds, at, reason or "ok")
            if answer is not None:
                return answer, None
            if wait is not None:        # a full limit is not a wrong answer, so it does not use up an attempt
                if not self.wait(wait):
                    return None, "the provider's limit was reached, and waiting for it would take too long"
                continue
            if not retry:
                break
            if busy and attempt == 1:
                time.sleep(PAUSE_SECONDS)
                self.seconds_used += PAUSE_SECONDS
            # After a timeout there was no answer to correct, so the same question is asked again.
            prompt = user if reply is None else user + RETRY.format(reason=reason)
            attempt += 1
        return None, reason

    def wait(self, seconds: float) -> bool:
        """Wait for the provider's limit, up to a total. False when that is not possible."""
        until = self.seconds_waited + seconds + 0.5
        if until > MAX_WAIT_SECONDS:
            return False
        while self.seconds_waited < until:
            if self.must_hurry():
                return False
            time.sleep(min(1, until - self.seconds_waited))
            self.seconds_waited += min(1, until - self.seconds_waited)
        return True

    def record(self, task, attempt, prompt, timeout, reply: Reply | None, seconds, at, outcome: str) -> None:
        settings, prices = self.settings, LIST_PRICES.get(self.settings.model)
        self.calls.append(CallRecord(
            task=task, attempt=attempt, provider=settings.provider, model=settings.model, library=self.model.library,
            prompt_version=PROMPT_VERSION, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
            settings={"effort": settings.effort, "max_output_tokens": getattr(self.model, "max_output_tokens", MAX_OUTPUT_TOKENS),
                      "timeout_seconds": round(timeout, 1), "temperature": getattr(self.model, "temperature", "not supported"),
                      "seed": getattr(self.model, "seed", "not supported")},
            list_price_usd=round((reply.tokens_in * prices[0] + reply.tokens_out * prices[1]) / 1e6, 6)
            if prices and reply and reply.tokens_in is not None and reply.tokens_out is not None else None,
            model_answered=reply and reply.model, tokens_in=reply and reply.tokens_in,
            tokens_out=reply and reply.tokens_out, request_id=reply and reply.request_id,
            stop_reason=reply and reply.stop_reason, duration_ms=round(1000 * seconds), outcome=outcome, at=at))
        self.on_call(self.calls[-1])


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
