"""Before the first replay, the AI may name the change that it suspects most. The notebook keeps it, and later says whether it was right.

It changes nothing: not the search, not the evidence, not the verdict. It runs beside the replays, and the investigation never waits for it."""
import threading
from datetime import datetime, timezone

from faultline.engine.measure import show
from faultline.formats import Investigation, SuspectStatus, Suspicion
from faultline.llm.client import LLMClient
from faultline.llm.formats import SourceText
from faultline.llm.tasks import name_first_suspicion

FEWEST = 2          # with one change there is nothing to choose


def situation(run: Investigation) -> tuple[list[SourceText], dict[str, str]]:
    """What was known before the first replay: the number, the first wrong step, what the records share, and the changes."""
    found, where = run.detection, run.location
    facts = [SourceText(kind="number", evidence_ids=found.evidence_ids, text=f"{found.metric} on {found.day}: {show(found.actual, found.measure)}, normally {show(found.expected, found.measure)}")]
    for step in where.steps if where else ():
        if step.ok is False and step.finding:
            facts.append(SourceText(kind="step that looks wrong", evidence_ids=step.evidence_ids, text=f"{step.name}: {step.finding}"))
    for shared in where.shared_by_affected if where else ():
        facts.append(SourceText(kind="what the wrong records share", evidence_ids=shared.evidence_ids, text=f"{shared.field} = {shared.value}"))
    open_ones = {s.suspect_id: s.change_ref for s in run.suspects if s.status != SuspectStatus.DROPPED}
    facts += [SourceText(kind=f"change {s.suspect_id}", evidence_ids=s.evidence_ids, text=f"{s.effective_at:%Y-%m-%d %H:%M} UTC, {s.layer.value}, {s.target}: {s.summary}")
              for s in run.suspects if s.suspect_id in open_ones]
    return facts, open_ones


class FirstSuspicion:
    """Ask in a thread of its own. The steps are only written by the investigation's own thread, in take()."""

    def __init__(self):
        self.answer, self.taken = None, True        # nothing was asked yet

    def start(self, log, llm: LLMClient) -> None:
        self.log, self.llm = log, llm
        facts, self.changes = situation(log.run)
        if llm.model is None or len(self.changes) < FEWEST:
            return
        self.taken, self.asked_at = False, datetime.now(timezone.utc)
        log.trace.rule("first_suspicion_asked", changes=len(self.changes))
        self.own = LLMClient(llm.model, llm.settings)       # its calls do not use up the limits of the investigation
        self.own.must_hurry = lambda: True                  # at a provider's limit it gives up, so that the investigation gets the next free place
        threading.Thread(target=self.ask, args=(facts,), daemon=True).start()

    def ask(self, facts: list[SourceText]) -> None:
        try:
            self.answer = name_first_suspicion(self.own, facts, list(self.changes))
        except Exception as error:              # nothing here may disturb the investigation
            self.answer = error

    def take(self, last: bool = False) -> None:
        """Write down the answer if it is there. With `last`, an answer that is not there is given up."""
        if self.taken or (self.answer is None and not last):
            return
        self.taken = True
        for call in list(self.own.calls):
            self.log.trace.llm_call(call)
            self.llm.calls.append(call)
        output = getattr(self.answer, "output", None)
        if output is None:
            why = "it did not answer before the end" if self.answer is None else getattr(self.answer, "reason", None) or type(self.answer).__name__
            self.log.trace.rule("first_suspicion", answered=False, why=why)
            return
        self.log.run.first_suspicion = Suspicion(suspect_id=output.suspect_id, reason=output.reason, evidence_ids=output.evidence_ids, asked_at=self.asked_at)
        self.log.trace.rule("first_suspicion", answered=True, suspect_id=output.suspect_id, reason=output.reason, asked_at=self.asked_at.isoformat())
