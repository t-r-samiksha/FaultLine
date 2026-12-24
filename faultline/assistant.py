"""What the LLM adds to an investigation. It runs after the verdict is chosen, so it cannot change or delay it.

1. Read the team's notes and list the changes they mention. These are leads.
2. Confirm each lead with our own code, in the platform's own records. Only a confirmed one can become a suspect.
3. If the case is unresolved, let the LLM pick further checks from a fixed list. Our code runs them.
4. Explain the finished verdict in plain words. Without the LLM, a fixed template does it.
"""
import json
import re
from datetime import datetime, time, timedelta, timezone

from faultline.engine.detect import same_weekdays
from faultline.engine.suspects import LOOK_BACK
from faultline.formats import (Assistant, Claim, FoundOrder, FurtherCheck, Lead, Suspect, VerdictType, WrittenReport)
from faultline.llm.client import LLMClient
from faultline.llm.formats import AllowedCheck, SourceText
from faultline.llm.prompts import PROMPT_VERSION, VERDICT_MEANING
from faultline.llm.safety import scan_for_orders
from faultline.llm.tasks import extract_changes, suggest_next_check, write_report

NOTES_BACK = timedelta(days=30)
MAX_NOTE_CHARS = 6_000      # the newest notes that fit. The rest are counted, never dropped in silence
MAX_RESULT_CHARS = 900      # of a check's result, for the LLM only. The evidence holds all of it
MAX_ROUNDS = 3


def midnight(day) -> datetime:
    return datetime.combine(day, time(), timezone.utc)


# The only checks the LLM can ask for. Each one just reads, and takes nothing from the LLM.
CHECKS = {
    "job_history": ("The status and errors of every job in the last 7 days",
                    lambda c, d: c.job_runs(midnight(d.day) - timedelta(days=7), midnight(d.day) + timedelta(days=2))),
    "older_changes": ("Changes from 7 to 30 days before the bad day. The investigation looked only at the last 7 days",
                      lambda c, d: c.changes(midnight(d.day) - NOTES_BACK, midnight(d.day) - LOOK_BACK)),
    "records_due": ("How many records the number should have covered on the bad day, by priority",
                    lambda c, d: c.records_due(d.day)),
    "records_due_a_week_before": ("The same count, one week earlier",
                                  lambda c, d: c.records_due(d.day - timedelta(days=7))),
    "affected_groups": ("Good and bad records in each group, on the bad day and the same weekday before",
                        lambda c, d: c.affected_groups(d.metric, same_weekdays(d.day)[-1:] + [d.day])),
    "system_inventory": ("The parts of the platform, and the tables each one can write to", lambda c, d: c.components()),
}


def assist(connector, log, llm: LLMClient) -> None:
    """Never raises. Whatever goes wrong here, the verdict is already there."""
    run = log.run
    run.report = from_template(run)
    llm.on_call = log.trace.llm_call
    part = run.assistant = Assistant(
        status="off" if llm.is_off else "unavailable" if llm.model is None else "ok", reason=llm.why_off,
        provider=llm.settings and llm.settings.provider, model=llm.settings and llm.settings.model, prompt_version=PROMPT_VERSION)
    try:
        log.trace.state("investigating", step="notes")
        notes = read_notes(connector, log, part)
        if llm.model:
            log.save()                          # the page can show the verdict while the LLM works
            release = getattr(connector, "release", None)
            if release:
                release()                       # or waiting for the LLM would keep the pipeline waiting too
            follow_notes(connector, log, llm, notes)
            if run.verdict.verdict == VerdictType.INSUFFICIENT_EVIDENCE:
                log.trace.state("investigating", step="next_checks")
                look_further(connector, log, llm)
            log.trace.state("investigating", step="report")
            explain(log, llm)
    except Exception as error:
        log.trace.rule("assistant_stopped", error=type(error).__name__)
        part.status, part.reason = "unavailable", f"it stopped after an unexpected error ({type(error).__name__})"
    part.waited_seconds = round(llm.seconds_waited, 1)


def note_failure(part: Assistant, task: str, result) -> None:
    if result.status != "ok":
        part.status = "unavailable" if part.status == "unavailable" or not part.used else "partly"
        part.reason = f"{task}: {result.reason}"
    else:
        part.used = True
        part.status = "partly" if part.reason else "ok"


# 1. Notes

def read_notes(connector, log, part: Assistant) -> list[SourceText]:
    """Save the notes as evidence and look for orders in them. This works without the LLM."""
    ask, day = getattr(connector, "notes", None), log.run.detection.day
    if ask is None:
        part.notes = "This platform has no team notes that we can read"
        return []
    fact = ask(midnight(day) - NOTES_BACK, midnight(day) + timedelta(days=2))
    notes_id = log.record(fact)
    part.evidence_ids.append(notes_id)
    texts, used = [], 0
    for row in reversed(fact.result):           # newest first
        text = f"{row['at']} {row['author']}: {row['text']}"
        used += len(text)
        if used > MAX_NOTE_CHARS:
            break
        texts.insert(0, SourceText(kind=f"team note {row['ref']}", evidence_ids=[notes_id], text=text))
    left_out = len(fact.result) - len(texts)
    part.notes = f"{len(texts)} team notes" + (f". {left_out} older ones did not fit and were not read" if left_out else "")
    part.instructions_found = [FoundOrder(**found.model_dump()) for found in scan_for_orders(texts)]
    return texts


# 2. Leads

def follow_notes(connector, log, llm: LLMClient, notes: list[SourceText]) -> None:
    run, part = log.run, log.run.assistant
    if not notes:
        return
    result = extract_changes(llm, notes)
    note_failure(part, "Reading the notes", result)
    known = {found.quote for found in part.instructions_found}
    part.instructions_found += [FoundOrder(**f.model_dump()) for f in result.instructions_found
                                if f.found_by == "llm" and not any(f.quote in q or q in f.quote for q in known)]
    if result.output is None:
        return
    part.missing_information = result.output.missing_information
    older = None
    for change in result.output.changes:
        note = next(n for n in notes if squeeze(change.quote) in squeeze(n.text))
        lead = Lead(summary=change.summary, layer=change.layer, target=change.target, quote=change.quote,
                    note=note.kind, status="unconfirmed", why="", evidence_ids=change.evidence_ids)
        part.leads.append(lead)
        written = datetime.fromisoformat(note.text.split(" ")[0])
        if scan_for_orders([note]):
            lead.why = "The note gives orders to its reader, so nothing in it is followed"
        elif found := match(change.quote, written, [as_row(s) for s in run.suspects]):
            lead.status, lead.suspect_id = "confirmed", found["ref"]
            lead.why = "Our own search had already found this change"
        else:
            if older is None:
                fact = connector.changes(midnight(run.detection.day) - NOTES_BACK, midnight(run.detection.day) - LOOK_BACK)
                older = fact.result, log.record(fact)
                part.evidence_ids.append(older[1])
            if row := match(change.quote, written, older[0]):
                add_suspect(run, lead, row, older[1])
            else:
                lead.why = "Nothing in the platform's own records matches it"
        log.trace.rule("confirm_lead", target=lead.target, result=lead.status, suspect_id=lead.suspect_id, reason=lead.why)


def as_row(suspect: Suspect) -> dict:
    return {"ref": suspect.suspect_id, "target": suspect.target, "summary": suspect.summary,
            "before_ref": suspect.before_ref, "after_ref": suspect.after_ref, "effective_at": suspect.effective_at.isoformat()}


def squeeze(text: str) -> str:
    return " ".join(text.split())


COMMON = set("the and from with for now was were has have had its this that not but all are into out off had been".split())


def words(text: str) -> set[str]:
    return {w for w in re.split(r"[^A-Za-z0-9_/:]+", text) if len(w) > 2 and w.lower() not in COMMON}


def is_name(word: str) -> bool:
    """A code, a number or a name in capitals. Unlike an ordinary word, it points to one thing."""
    return bool(re.search(r"\d|_|[A-Z].*[A-Z]", word))


def match(quote: str, written: datetime, rows: list[dict]) -> dict | None:
    """The one change in the platform's records that this quote is about, or None.

    It uses the note's own words, never the LLM's. The two must share a name and another word, and the change must
    have happened shortly before the note was written."""
    said, best = {w.lower() for w in words(quote)}, []
    for row in rows:
        gap = written - datetime.fromisoformat(row["effective_at"])
        if not timedelta(days=-1) <= gap <= timedelta(days=3):
            continue
        shared = {w for w in words(" ".join(filter(None, (row["target"], row["summary"], row["before_ref"], row["after_ref"]))))
                  | {part for w in (row["target"], row["after_ref"] or "") for part in words(w.replace("_", " "))}
                  if w.lower() in said}
        if len({w.lower() for w in shared}) >= 2 and any(is_name(w) for w in shared):
            best.append((len({w.lower() for w in shared}), row))
    top = [row for score, row in best if score == max(s for s, _ in best)]
    return top[0] if len(top) == 1 else None        # a tie tells us nothing


def add_suspect(run, lead: Lead, row: dict, evidence_id: str) -> None:
    """The platform's own record becomes the suspect, not what the LLM wrote."""
    suspect = next((s for s in run.suspects if s.change_ref == row["ref"]), None)
    if suspect is None:
        suspect = Suspect(suspect_id=f"SUS-{len(run.suspects) + 1:02d}", change_ref=row["ref"], summary=row["summary"],
                          layer=row["layer"], target=row["target"], effective_at=row["effective_at"],
                          before_ref=row["before_ref"], after_ref=row["after_ref"], replayable=False, from_note=True,
                          reason="A team note led to it after the verdict. It is older than the changes we test, so it was not "
                                 "tested and did not affect the verdict", evidence_ids=[evidence_id])
        run.suspects.append(suspect)
    lead.status, lead.suspect_id = "confirmed", suspect.suspect_id
    lead.why = f"The platform's own records show it: {row['summary']}"
    lead.evidence_ids = [*lead.evidence_ids, evidence_id]


# 3. Further checks

def look_further(connector, log, llm: LLMClient) -> None:
    run, part, day = log.run, log.run.assistant, log.run.detection
    situation = [SourceText(kind="fact", evidence_ids=c.evidence_ids, text=c.text) for c in run.verdict.causal_chain]
    situation += [SourceText(kind="missing", text=text) for text in run.verdict.missing + run.verdict.would_settle]
    situation += [SourceText(kind=f"{lead.status} lead from a note", evidence_ids=lead.evidence_ids, text=lead.quote) for lead in part.leads]
    left, newest = dict(CHECKS), getattr(connector, "last_run", lambda: None)()
    for _ in range(MAX_ROUNDS):
        result = suggest_next_check(llm, situation, [AllowedCheck(check_id=i, description=text) for i, (text, _) in left.items()])
        note_failure(part, "Choosing a check", result)
        if result.output is None:
            return
        chosen, ideas = result.output.next_check_id, [Claim(text=i.idea, evidence_ids=i.evidence_ids) for i in result.output.ideas]
        if chosen is None:
            part.ideas = part.ideas or ideas
            return
        if getattr(connector, "last_run", lambda: None)() != newest:
            part.reason = "The pipeline has run again, so no further checks were made"
            return
        question, read = left.pop(chosen)
        fact = read(connector, day)
        evidence_id = log.record(fact)
        part.ideas = ideas
        part.checks.append(FurtherCheck(check_id=chosen, question=question, why=result.output.reason, rows=len(fact.result),
                                        evidence_ids=[evidence_id]))
        log.trace.rule("further_check", check_id=chosen, rows=len(fact.result), evidence_id=evidence_id)
        text = json.dumps(fact.result, separators=(",", ":"))
        shown = text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + f"... cut. It has {len(fact.result)} rows"
        situation.append(SourceText(kind=f"result of the check {chosen}", evidence_ids=[evidence_id], text=shown))


# 4. The report

def facts_of(run) -> list[Claim]:
    """The claims behind the verdict, worded so that each one is clear on its own, and the main counts."""
    causes = {s.suspect_id: s for s in run.suspects if s.suspect_id in run.verdict.cause_ids}
    facts, impact = [], run.impact
    for claim in run.verdict.causal_chain:
        cause = causes.get(claim.text.split(":")[0])
        text = f'{cause.suspect_id} is one of the changes to blame: "{cause.summary}"' if cause else \
            claim.text.replace("these changes", " and ".join(causes)).replace("this change", "".join(causes))
        facts.append(Claim(text=text, evidence_ids=claim.evidence_ids))
    if impact and impact.available and impact.groups:
        counts = ", ".join(f"{g.records} {g.label}" for g in impact.groups if g.records)
        facts.append(Claim(text=f"Of {impact.due} records due on {impact.day}: {counts}", evidence_ids=impact.evidence_ids))
    return facts


def from_template(run) -> WrittenReport:
    """The report when there is no LLM: our own claims, then what the verdict means."""
    return WrittenReport(written_by="template", sentences=[
        Claim(text=f.text.rstrip(".") + ".", evidence_ids=f.evidence_ids) for f in facts_of(run)] + [the_verdict(run)])


def the_verdict(run) -> Claim:
    """Always our own words, also at the end of a report that the LLM wrote."""
    verdict = run.verdict
    return Claim(text=f"The verdict is {verdict.verdict.value}: {VERDICT_MEANING[verdict.verdict]}",
                 evidence_ids=verdict.causal_chain[-1].evidence_ids)


def explain(log, llm: LLMClient) -> None:
    result = write_report(llm, log.run.verdict, facts_of(log.run))
    note_failure(log.run.assistant, "Writing the report", result)
    if result.output:
        log.run.report = WrittenReport(written_by="llm", sentences=[
            Claim(text=s.text, evidence_ids=s.evidence_ids) for s in result.output.sentences]
            + [the_verdict(log.run)])
