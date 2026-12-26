"""Write down every step of the investigation, in order: states, tool calls and rules."""
import time
from datetime import date, datetime, timezone

from faultline.connectors.base import Fact
from faultline.formats import Trace, TraceStep
from faultline.security.masking import mask

# These connector functions only look something up in our own code. They do not read the platform.
NOT_A_READ = {"metric_step", "watched_metrics", "metric_sql", "record_results_sql", "uses_current_time", "release", "last_run", "table_places"}


class Tracer:
    def __init__(self, trace: Trace, on_step=None):
        """on_step, if given, is called with every step as soon as it is added."""
        self.trace, self.on_step = trace, on_step
        self.waiting: list[tuple[Fact, TraceStep]] = []     # facts that are not saved as evidence yet

    def add(self, kind: str, name: str, detail: dict, began: float | None = None, **more) -> TraceStep:
        """began is a time.monotonic() value. Details are masked, like the evidence."""
        step = TraceStep(step_id=len(self.trace.items) + 1, kind=kind, name=name, detail=mask(short(detail)),
                         duration_ms=None if began is None else round(1000 * (time.monotonic() - began)),
                         at=datetime.now(timezone.utc), **more)
        self.trace.items.append(step)
        self.trace.totals.tool_calls += kind == "tool_call"
        self.trace.totals.replay_runs += name == "replay_run"
        self.trace.totals.llm_calls += kind == "llm_call"
        self.trace.totals.tokens_in += step.tokens_in
        self.trace.totals.tokens_out += step.tokens_out
        if self.on_step:
            self.on_step(step)
        return step

    def llm_call(self, call) -> None:
        """One step for every attempt, also a failed one. Tokens the provider did not report count as 0."""
        detail = call.model_dump(mode="json", exclude={"task", "duration_ms", "at", "tokens_in", "tokens_out"})
        if call.tokens_in is None:
            detail["tokens"] = "not reported"
        self.add("llm_call", call.task, detail, time.monotonic() - call.duration_ms / 1000,
                 tokens_in=call.tokens_in or 0, tokens_out=call.tokens_out or 0)

    def state(self, status: str, **detail) -> None:
        self.add("state", status, detail)

    def rule(self, name: str, **detail) -> None:
        self.add("rule", name, detail)

    def saved(self, fact: Fact, evidence_id: str) -> None:
        """Link the call that fetched this fact to its evidence."""
        for item in self.waiting:
            if item[0] is fact:
                item[1].saved_as.append(evidence_id)
                self.waiting.remove(item)
                return


class TracedConnector:
    """Passes every call on to the real connector and records it, so no function can be forgotten."""

    def __init__(self, connector, tracer: Tracer):
        self._connector, self._tracer = connector, tracer

    def __getattr__(self, name: str):
        found = getattr(self._connector, name)
        if not callable(found) or name in NOT_A_READ:
            return found

        def call(*args, **kwargs):
            began, arguments = time.monotonic(), [*args, *kwargs.values()]
            try:
                result = found(*args, **kwargs)
            except Exception as error:
                self._tracer.add("tool_call", name, {"arguments": arguments, "error": f"{type(error).__name__}: {error}"}, began)
                raise
            facts = facts_in(result)
            detail = {"arguments": arguments} | ({"rows": sum(len(f.result) for f in facts)} if facts else {})
            step = self._tracer.add("tool_call", name, detail, began)
            self._tracer.waiting += [(fact, step) for fact in facts]
            return result
        return call


def facts_in(result) -> list[Fact]:
    if isinstance(result, Fact):
        return [result]
    return [f for item in result for f in facts_in(item)] if isinstance(result, (list, tuple)) else []


def short(value):
    """Plain JSON values. A whole change becomes its ID, because the evidence already holds the rest."""
    if isinstance(value, dict):
        return value["ref"] if "ref" in value else {str(key): short(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [short(item) for item in (sorted(value) if isinstance(value, set) else value)]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)
