"""What to check next when the case is still open. This runs before the verdict.

The AI can choose the next check from a fixed list. It never decides the verdict: our own code runs the check, and the same fixed
rules look at the result. Without the AI, or after an error, a fixed order runs the same checks. So the verdict is the same.
"""
import json
from datetime import datetime

from faultline.assistant import CHECKS, MAX_RESULT_CHARS, as_row, match, note_failure, prepare, sentences
from faultline.connectors.base import Fact
from faultline.engine.measure import show
from faultline.engine.replay import Search
from faultline.engine.verdict import conclude, decide_verdict
from faultline.formats import Claim, FurtherCheck, Round, Verdict, VerdictType
from faultline.llm.client import LLMClient
from faultline.llm.formats import AllowedCheck, SourceText
from faultline.llm.safety import scan_for_orders
from faultline.llm.tasks import suggest_next_check

MAX_ROUNDS = 3
NOTED, OLDER = "test_noted_change", "test_older_changes"
# These two re-run the pipeline in the sandbox, so they can decide the case. The checks of assistant.py only read.
TESTS = {
    NOTED: "Undo, in the sandbox, the older change that a team note points to, and see whether the number is right again",
    OLDER: "Undo, in the sandbox, every change from 7 to 30 days ago that touches the steps of the number, and see whether it is right again",
}
FIXED_ORDER = [NOTED, OLDER, *CHECKS]
WHY_FIXED = {NOTED: "A team note points to it", OLDER: "An old change can become harmful when something else changes"}


def look_further(connector, log, llm: LLMClient, search: Search | None) -> tuple[Fact, str]:
    """At most three rounds. It stops when the case is decided, when no check is left, or when the pipeline has run again.

    Returns how many records were due, with its evidence ID. It is read first, because the hold on the platform's tables ends here."""
    run, newest = log.run, last_run(connector)
    due = connector.records_due(run.detection.day)
    due = due, log.record(due)
    notes = prepare(connector, log, llm)        # reads the notes and ends the hold on the platform's tables
    log.trace.state("investigating", step="next_checks")
    noted, reads, ask_ai = noted_changes(run, notes), list(CHECKS), llm.model is not None
    for number in range(1, MAX_ROUNDS + 1):
        if last_run(connector) != newest:
            run.rounds_stopped = "The pipeline has run again, so no further checks were made"
            break
        waiting = search.waiting() if search else []
        tests = [name for name, found in ((NOTED, [i for i in waiting if i in noted]), (OLDER, waiting)) if found]
        if set(noted) >= set(waiting) and len(tests) == 2:
            tests = [NOTED]                     # both would test the same changes
        rounds_left = MAX_ROUNDS - number + 1
        # The tests that can decide the case always get a round. So a poor choice costs a round, and never the answer.
        allowed = tests if rounds_left <= len(tests) else tests + reads
        if not allowed:
            break
        case = open_case(run)
        chosen, why = (None, None)
        if ask_ai and len(allowed) > 1:
            chosen, why, ask_ai = choose(log, llm, case, allowed)
        by_ai = chosen is not None
        if not by_ai:
            chosen = next(name for name in FIXED_ORDER if name in allowed)
            why = WHY_FIXED.get(chosen, "Next in the fixed order")
        made = Round(number=number, unknown=(case.missing + case.would_settle)[0], check_id=chosen, question=question(chosen),
                     chosen_by="ai" if by_ai else "fixed order", why=why, came_back="", changed="")
        if chosen in TESTS:
            test(search, [i for i in waiting if i in noted] if chosen == NOTED else waiting, made)
        else:
            reads.remove(chosen)
            read(connector, log, made)
        if by_ai:
            run.assistant.checks.append(FurtherCheck(check_id=chosen, question=made.question, why=why, rows=made.rows, evidence_ids=made.evidence_ids))
        verdict, causes = decide_verdict(run.replay, run.checks)
        made.changed = (f"The fixed rules now say {verdict.value}" + (f": {', '.join(causes)}" if causes else "")
                        if verdict != VerdictType.INSUFFICIENT_EVIDENCE else "The case is still open")
        run.rounds.append(made)
        log.trace.rule("next_check", number=number, check_id=chosen, chosen_by=made.chosen_by, came_back=made.came_back, changed=made.changed)
        if verdict != VerdictType.INSUFFICIENT_EVIDENCE:
            break
    return due


def last_run(connector):
    return getattr(connector, "last_run", lambda: None)()


def question(check_id: str) -> str:
    return TESTS.get(check_id) or CHECKS[check_id][0]


def open_case(run) -> Verdict:
    """What the fixed rules would say now, with what is missing. It is not saved as the verdict."""
    conclude(run)
    case, run.verdict = run.verdict, None
    return case


def noted_changes(run, notes: list[SourceText]) -> list[str]:
    """Older changes that a team note is about, by our own comparison with the platform's records. No AI is needed for this."""
    older, found = [as_row(s) for s in run.suspects if s.older and s.replayable], []
    for note in notes:
        if scan_for_orders([note]):             # a note that gives orders points to nothing
            continue
        written = datetime.fromisoformat(note.text.split(" ")[0])
        found += [row["ref"] for text in sentences(note.text) if (row := match(text, written, older))]
    return list(dict.fromkeys(found))


def choose(log, llm: LLMClient, case: Verdict, allowed: list[str]) -> tuple[str | None, str | None, bool]:
    """Ask the AI for one check. Returns its choice, its reason, and whether to ask it again in the next round."""
    run, part = log.run, log.run.assistant
    situation = [SourceText(kind="fact", evidence_ids=c.evidence_ids, text=c.text) for c in case.causal_chain]
    situation += [SourceText(kind="missing", text=text) for text in case.missing + case.would_settle]
    situation += [SourceText(kind=f"{lead.status} lead from a note", evidence_ids=lead.evidence_ids, text=lead.quote) for lead in part.leads]
    situation += [SourceText(kind=f"result of the check {r.check_id}", evidence_ids=r.evidence_ids, text=r.came_back[:MAX_RESULT_CHARS]) for r in run.rounds]
    try:
        result = suggest_next_check(llm, situation, [AllowedCheck(check_id=name, description=question(name)) for name in allowed])
    except Exception as error:                  # whatever goes wrong with the AI, the fixed order goes on
        log.trace.rule("assistant_stopped", error=type(error).__name__)
        part.status, part.reason = "partly" if part.used else "unavailable", f"Choosing a check: {type(error).__name__}"
        return None, None, False
    note_failure(part, "Choosing a check", result)
    if result.output is None:
        return None, None, False
    part.ideas = [Claim(text=i.idea, evidence_ids=i.evidence_ids) for i in result.output.ideas] or part.ideas
    return result.output.next_check_id, result.output.reason, True


def test(search: Search, changes: list[str], made: Round) -> None:
    before = len(search.outcome.runs)
    matter = search.test_older(changes)
    runs = search.outcome.runs[before:]
    names = " and ".join(changes)
    made.rows, made.evidence_ids = len(runs), [r.evidence_id for r in runs]
    first = f"With {names} undone too, the number is {show(runs[0].metric_value, search.runner.detection.measure)}" if runs else "No run was made"
    made.came_back = first + {True: f", which is normal. So {names} matters", False: ", which is still wrong", None: ". This proves nothing"}[matter]


def read(connector, log, made: Round) -> None:
    fact = CHECKS[made.check_id][1](connector, log.run.detection)
    made.rows, made.evidence_ids = len(fact.result), [log.record(fact)]
    text = json.dumps(log.run.evidence[-1].result, separators=(",", ":"))       # as saved, so already masked
    made.came_back = text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + f"... cut. It has {len(fact.result)} rows"
