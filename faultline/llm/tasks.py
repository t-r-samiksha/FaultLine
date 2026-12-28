"""Four things we ask the LLM to do during an investigation. The others: file_reader.py and fix_writer.py. Each returns an LLMResult and never raises because of the model."""
from faultline.formats import Claim, Verdict
from faultline.llm import prompts
from faultline.llm.client import LLMClient
from faultline.llm.formats import (AllowedCheck, ExtractedChanges, FirstGuess, FoundInstruction, LLMResult, NextCheck, Report,
                                   ReportText, SourceText)
from faultline.llm.safety import (Rejected, as_data, check_ids, check_no_judgement, check_quote, check_sentence,
                                  mask_source, mask_text, scan_for_orders)

MAX_IDEAS = 5
MAX_REASON = 300


def extract_changes(client: LLMClient, texts: list[SourceText]) -> LLMResult:
    """Read messy text and list the changes it describes.

    These are leads only. They are not suspects, and no check may use them until our own code confirms them."""
    texts = [mask_source(text) for text in texts]

    def check(answer: ExtractedChanges) -> None:
        for change in answer.changes:
            check_ids(change.evidence_ids, texts)
            check_quote(change.quote, change.evidence_ids, texts)
            check_no_judgement([change.summary])
        check_no_judgement(answer.missing_information)

    prompt = prompts.EXTRACT_CHANGES.format(data=as_data(texts))
    return run(client, "extract_changes", prompt, ExtractedChanges, check, texts)


def suggest_next_check(client: LLMClient, situation: list[SourceText], checks: list[AllowedCheck]) -> LLMResult:
    """Suggest what might explain an unresolved case, and pick one of our own read-only checks by its ID."""
    situation = [mask_source(text) for text in situation]
    allowed = {check.check_id for check in checks}
    checks = [c.model_copy(update={"description": mask_text(c.description)}) for c in checks]

    def check(answer: NextCheck) -> None:
        if len(answer.ideas) > MAX_IDEAS:
            raise Rejected(f"it gave more than {MAX_IDEAS} ideas")
        if {answer.next_check_id, *(idea.check_id for idea in answer.ideas)} - allowed - {None}:
            raise Rejected("it named a check that is not in the allowed list")
        for idea in answer.ideas:
            check_ids(idea.evidence_ids, situation)
        check_no_judgement([idea.idea for idea in answer.ideas] + [answer.reason] + answer.missing_information)

    prompt = prompts.SUGGEST_NEXT_CHECK.format(checks=as_data(checks), data=as_data(situation))
    return run(client, "suggest_next_check", prompt, NextCheck, check, situation)


def name_first_suspicion(client: LLMClient, facts: list[SourceText], suspects: list[str]) -> LLMResult:
    """Before any replay: which of these changes would you look at first?"""
    facts = [mask_source(fact) for fact in facts]

    def check(answer: FirstGuess) -> None:
        if answer.suspect_id not in suspects:
            raise Rejected("it named a change that is not in the list")
        if len(answer.reason) > MAX_REASON:
            raise Rejected(f"its reason was longer than {MAX_REASON} characters")
        check_ids(answer.evidence_ids, facts)
        check_no_judgement([answer.reason])

    return run(client, "first_suspicion", prompts.FIRST_SUSPICION.format(suspects=", ".join(suspects), data=as_data(facts)), FirstGuess, check, facts)


def write_report(client: LLMClient, verdict: Verdict, facts: list[Claim]) -> LLMResult:
    """Explain a verdict that our rules already chose. The LLM sees the facts, not the raw logs."""
    sources = [mask_source(SourceText(kind="fact", evidence_ids=fact.evidence_ids, text=fact.text)) for fact in facts]
    if not sources:
        return LLMResult(status="unavailable", message="LLM unavailable", reason="there are no facts to explain")

    def check(answer: ReportText) -> None:
        for sentence in answer.sentences:
            check_ids(sentence.evidence_ids, sources)
            check_sentence(sentence.text, sentence.evidence_ids, sources, verdict.verdict)

    prompt = prompts.WRITE_REPORT.format(verdict=verdict.verdict.value, data=as_data(sources),
                                         meaning=prompts.VERDICT_MEANING[verdict.verdict])
    return run(client, "write_report", prompt, ReportText, check, sources, keep=lambda answer: Report(
        verdict=verdict.verdict, finding=verdict.finding, sentences=answer.sentences,
        missing=[mask_text(text) for text in verdict.missing],
        would_settle=[mask_text(text) for text in verdict.would_settle]))


def run(client: LLMClient, task: str, prompt: str, answer_format, check, sources: list[SourceText],
        keep=lambda answer: answer) -> LLMResult:
    """Ask, check, and add any instructions that were found in the data. Our own scan runs even with the LLM off."""
    def check_all(answer) -> None:
        for item in answer.suspicious_instructions:
            check_ids(item.evidence_ids, sources)
            check_quote(item.quote, item.evidence_ids, sources)
        check(answer)

    first, found = len(client.calls), scan_for_orders(sources)
    answer, why_not = client.ask(task, prompt, answer_format, check_all)
    calls = client.calls[first:]
    if answer is None:
        return LLMResult(status="unavailable", message="LLM unavailable", reason=why_not, instructions_found=found,
                         calls=calls)
    found += [FoundInstruction(quote=item.quote, evidence_ids=item.evidence_ids, found_by="llm")
              for item in answer.suspicious_instructions]
    return LLMResult(status="ok", message="ok", output=keep(answer), instructions_found=found, calls=calls)
