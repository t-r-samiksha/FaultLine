"""Check the latest number. If it looks wrong, find where it goes wrong which changes caused it, and how sure we are.

faultline investigate [--connector company_connector:Connector]
"""
import argparse
import sys
import time
from datetime import datetime, timezone
from datetime import time as day_time
from pathlib import Path

from faultline.assistant import assist
from faultline.connectors.base import Fact, NotAvailable, PlatformError
from faultline.engine.breaks import find_break
from faultline.engine.checks import read_jobs, run_checks
from faultline.engine.advice import next_steps
from faultline.engine.detect import compare_days, detect, severity, severity_share, values_needed, wrong_days_in
from faultline.engine.domain import find_domains
from faultline.engine.evidence import EvidenceLog, UnknownEvidence, reject_unknown_ids
from faultline.engine.impact import measure_impact
from faultline.engine.locate import locate, steps_in_order
from faultline.engine.measure import day_text
from faultline.engine.newest import Runs, earlier_reports
from faultline.engine.replay import Search, label_suspects
from faultline.engine.story import headline, how_causes_work, how_counts_add_up, names_of, what_else_did_harm
from faultline.engine.seen import FirstSeen
from faultline.engine.suspects import LOOK_BACK_FURTHER, list_suspects
from faultline.engine.timeline import explain_clock, timeline
from faultline.engine.trace import TracedConnector
from faultline.engine.verdict import conclude, decide_verdict
from faultline.env import load_env
from faultline.copies import Recorder
from faultline.first_suspicion import FirstSuspicion
from faultline.formats import DetectionStatus, Investigation, ReplayOutcome, Story, SuspectStatus, VerdictType
from faultline.llm.client import LLMClient
from faultline.load import ConnectorProblem, load_connector
from faultline.next_checks import look_further
from faultline.recovery import healed
from faultline.memory import seen_before
from faultline.sandbox import SANDBOX_URL, SandboxError, open_sandbox, pipeline_with

RUNS = Path("runs")        # in the folder where FAULTLINE was started
VERDICT_INPUTS = {"ran", "reproduced_live", "still_bad_with_all_undone", "undone_matches_live", "confirmed_both_ways",
                  "confirmed_separately", "could_not_undo", "not_ruled_out", "no_live_number"}


def investigate(connector, metric: str, folder: Path = RUNS, sandbox_url: str = SANDBOX_URL,
                log: EvidenceLog | None = None, llm: LLMClient | None = None) -> Investigation:
    """The API brings its own log, because it needs the incident ID before the investigation starts.

    Without an LLM client the LLM is off. Use a new client for each investigation, because it holds the limits."""
    log = log or EvidenceLog(folder)
    log.run.platform, log.run.platform_title, log.run.names = connector.name, connector.title, names_of(connector)
    newest = getattr(connector, "last_run", lambda: None)()
    log.run.run_key = newest and newest.key
    log.trace.state("detecting")
    try:
        run_steps(TracedConnector(connector, log.trace), log, metric, sandbox_url, llm or LLMClient.off())
    except Exception as error:
        log.trace.state("failed", error=f"{type(error).__name__}: {error}")
        log.save()
        raise
    return log.run


def run_steps(connector, log, metric: str, sandbox_url: str, llm: LLMClient) -> None:
    run, results, histories, due, guess = log.run, {}, {}, None, FirstSuspicion()
    earlier = earlier_reports(log.path.parent, connector.name)
    wrong, runs = wrong_days_in(earlier), Runs(connector, earlier)
    seen = FirstSeen(log.path.parent, connector.name, earlier)
    numbers = [detect(connector, log, name, wrong.get(name, ()), runs, seen) for name in connector.watched_metrics(metric)]
    if all(n.status != DetectionStatus.INCIDENT for n in numbers):
        seen.keep()
    # Investigate the first number that is wrong. The others must be normal before anything counts as fixed.
    found = next((n for status in (DetectionStatus.INCIDENT, DetectionStatus.UNCERTAIN) for n in numbers
                  if n.status == status), numbers[0])
    run.run_at = runs.finished_at
    run.detection, run.watched, metric = found, [n for n in numbers if n is not found], found.metric
    if found.status == DetectionStatus.NORMAL:
        log.trace.state("closed_false_alarm")
    else:
        log.trace.state("investigating", step="jobs")
        jobs = read_jobs(connector, log, found, runs.until)
        log.trace.state("investigating", step="locate")
        run.location = locate(connector, log, metric, found.day, past_changed=bool(found.changed_days),
                              past=compare_days(found), needed=values_needed(found))
        if found.status == DetectionStatus.INCIDENT:
            count_priority(connector, log, [found.metric] + [n.metric for n in run.watched if n.status == DetectionStatus.INCIDENT])
            affected = 100 if found.actual is None else max(
                severity_share(n.change, n.expected, n.measure) for n in numbers if n.status == DetectionStatus.INCIDENT and n.change is not None)
            found.severity = severity(affected, run.location.priority_bad, connector.priority_limit)
            log.trace.rule("severity", affected_pct=affected, priority_bad=run.location.priority_bad,
                           priority_limit=connector.priority_limit, result=found.severity)
            results, histories, due = find_cause(connector, log, metric, sandbox_url, jobs, llm, guess)
        log.trace.state("investigating", step="verdict")
        began = time.monotonic()
        conclude(run)
        if run.verdict.verdict != VerdictType.PROVEN and hasattr(connector, "not_given"):
            missing, settle_it = connector.not_given()
            run.verdict.missing += missing
            run.verdict.would_settle += settle_it
        log.trace.add("rule", "decide_verdict", {
            "result": run.verdict.verdict, "finding": run.verdict.finding, "cause_ids": run.verdict.cause_ids}
            | (run.replay.model_dump(include=VERDICT_INPUTS) if run.replay else {}), began)
        log.trace.state("investigating", step="impact")
        run.healed = healed(run, results, histories)
        began, saved = time.monotonic(), len(run.evidence)
        run.impact = measure_impact(connector, log, results, histories, due)
        counted = log.trace.add("rule", "measure_impact", {
            "available": run.impact.available, "compared_runs": run.impact.compared_runs, "reasons": run.impact.reasons,
            "summary": run.impact.summary, "groups": {g.name: g.records for g in run.impact.groups},
            "results": {r.label: {g.name: g.records for g in r.groups} for r in run.impact.results},
            "not_compared": run.impact.not_compared, "past_days": run.impact.past_summary}, began)
        counted.saved_as += [e.evidence_id for e in run.evidence[saved:] if e.source == "sandbox"]
        run.domains, run.story = find_domains(run), Story(causes=how_causes_work(run), counts=how_counts_add_up(run), also=what_else_did_harm(run))
        log.trace.rule("failure_domain", result=[d.name for d in run.domains])
        assist(connector, log, llm)         # after the verdict. The AI can choose what to check next. It never decides the verdict
        guess.take(last=True)
        report_on_note(run)
        run.next_steps = next_steps(run)
        run.timeline = explain_clock(timeline(run))
        log.trace.state("verdict_ready")
    run.story = run.story or Story()
    run.story.headline = headline(run)
    reject_unknown_ids(run)
    run.complete = True
    log.save()


def report_on_note(run: Investigation) -> None:
    """For each change that the engineer pointed to: what testing it showed. Read from the suspects, never from the note."""
    found = {s.change_ref: s for s in run.suspects}
    for change in run.sent_back.points_to if run.sent_back else ():
        suspect = found.get(change.change_ref)
        change.result = (f"{suspect.suspect_id}, {'part of the cause' if suspect.status == SuspectStatus.CAUSE else suspect.status.value.replace('_', ' ')}. {suspect.reason}"
                         if suspect else "Not found again in the platform's records")


def count_priority(connector, log, wrong: list[str]) -> None:
    """Locate looks at one number. When more are wrong, count the bad priority records of all of them, each once."""
    run = log.run
    if len(wrong) == 1 or run.detection.actual is None:
        return
    group = run.location.shared_by_affected[0] if run.location.shared_by_affected else None
    fact = connector.priority_bad(wrong, run.detection.day, group and group.field, group and group.value)
    run.location.evidence_ids.append(log.record(fact))
    if fact.result:
        run.location.priority_bad = fact.result[0]["priority_bad"]


def find_cause(connector, log, metric: str, sandbox_url: str, jobs: dict, llm: LLMClient, guess: FirstSuspicion) -> tuple[dict, dict, tuple[Fact, str] | None]:
    """List the suspects, copy the inputs to the sandbox, replay, and check further if the case is still open.

    Returns every record's result in each run, every number by day in each run, and how many records were due if that was read."""
    results, by_run, due = {}, {}, None
    log.trace.state("investigating", step="suspects")
    run, day, others = log.run, log.run.detection.day, log.run.watched
    lineage = connector.lineage(all_versions=True)
    lineage_id = log.record(lineage)
    # Every number that is watched is counted again in the sandbox, so every step that one of them needs runs there.
    order = list(dict.fromkeys(step for name in [metric] + [other.metric for other in others] for step in steps_in_order(lineage.result, connector.metric_step(name))))
    inputs = {source for source, step in lineage.result if step in order}
    noted = tuple(change.change_ref for change in run.sent_back.points_to) if run.sent_back else ()
    run.suspects, undos = list_suspects(connector, log, metric, day, run.location, lineage.result, order, noted, run.detection)
    oldest = datetime.combine(run.detection.since or day, day_time(), timezone.utc) - LOOK_BACK_FURTHER
    run.not_looked_at = [f"Changes from before {day_text(oldest)}. FAULTLINE looks back {LOOK_BACK_FURTHER.days} days, and tests an older change only when a person names it"]
    run.seen_before = seen_before(log.path.parent, run)
    if alike := run.seen_before:
        log.trace.rule("seen_before", incident_id=alike.incident_id, step=alike.step, groups=alike.groups, suspect_ids=alike.suspect_ids)
    code, metric_sql = connector.code_that_ran(), {
        d.metric: connector.metric_sql(d.metric) for d in [run.detection] + others}

    clock_steps = [step for step in order if step in code and connector.uses_current_time(code[step])]
    if run.detection.actual is None and run.detection.failed_error is None:
        run.replay = no_replay(run, "There is no live number to reproduce", lineage_id)
        return results, by_run, settle(connector, log, metric, jobs, llm)
    if why := getattr(connector, "why_no_replay", lambda: None)():
        run.replay = no_replay(run, why, lineage_id)
        return results, by_run, settle(connector, log, metric, jobs, llm)
    if clock_steps:
        run.replay = no_replay(run, f"Not reliably replayable, because the current time is used by: "
                               f"{', '.join(clock_steps)}", lineage_id)
        return results, by_run, settle(connector, log, metric, jobs, llm)
    log.trace.state("investigating", step="replay")
    guess.start(log, llm)
    recorder = Recorder(connector, log.path.parent, run.incident_id)
    try:
        with open_sandbox(connector, sandbox_url) as sandbox:
            began = time.monotonic()
            copied = sandbox.load(connector if connector.name == "files" else recorder, sorted(inputs - set(order)), compare_days(run.detection) + [day])
            copied_id = log.record(copied)
            log.trace.add("tool_call", "sandbox_load", {"tables": copied.result}, began).saved_as.append(copied_id)
            more_ids = [log.record(fact) for fact in sandbox.load_needed(undos.values())]

            def run_with(on: set[str]) -> dict:
                histories, results[frozenset(on)] = sandbox.run(
                    *pipeline_with(order, code, undos, on), metric_sql, connector.record_results_sql(), day)
                by_run[frozenset(on)] = histories
                return histories if others else histories[metric]

            first = (alike.suspect_ids, f"Undo first what is like the cause of {alike.incident_id}") if alike and alike.suspect_ids else None
            search = Search(run.suspects, run_with, run.detection, log, others, first, results.get)
            run.replay = search.outcome
            guess.take()
            run.replay.evidence_ids = [lineage_id, copied_id, *more_ids]
            due = settle(connector, log, metric, jobs, llm, search)
            find_break(run, log, connector, sandbox, order, code, undos, results)
            run.no_copy = "This incident came from files, and they are never saved" if connector.name == "files" else recorder.finish(
                sandbox, undos, results, day if decide_verdict(run.replay, run.checks)[0] == VerdictType.PROVEN else None, order=order, code=code, metrics=metric_sql, records=connector.record_results_sql(), day=day.isoformat())
    except (SandboxError, NotAvailable) as error:
        log.trace.add("tool_call", "sandbox", {"error": str(error)})
        run.replay = no_replay(run, str(error), lineage_id)
        recorder.forget()
        due = settle(connector, log, metric, jobs, llm)
    return results, by_run, due


def settle(connector, log, metric: str, jobs: dict, llm: LLMClient, search: Search | None = None) -> tuple[Fact, str] | None:
    """What still has to be asked before the verdict.

    An open case gets up to three further checks. A proof, or "no known change", is final only after the older changes were tested."""
    run, due = log.run, None
    run.replay.not_read = list(getattr(connector, "not_read", ())) + log.changes_not_read
    if not run.replay.proven:
        log.trace.state("investigating", step="checks")
        run.checks = run_checks(connector, log, metric, jobs)
    if decide_verdict(run.replay, run.checks)[0] == VerdictType.INSUFFICIENT_EVIDENCE:
        due = look_further(connector, log, llm, search)
    if search and decide_verdict(run.replay, run.checks)[0] != VerdictType.INSUFFICIENT_EVIDENCE:
        search.test_older(search.waiting())
    return due


def no_replay(run: Investigation, why: str, evidence_id: str) -> ReplayOutcome:
    outcome = ReplayOutcome(missing=[f"Replay did not run. {why}"], evidence_ids=[evidence_id])
    label_suspects(run.suspects, outcome)
    return outcome


def show(run: Investigation) -> None:
    found, where = run.detection, run.location
    print(f"\n{run.incident_id}  {found.metric} on {found.day}: {'NO NUMBER' if found.actual is None else found.actual}")
    if found.actual is None:
        print(f"  Normal is {found.expected}")
    elif found.expected is not None:
        print(f"  Normal is {found.expected}, change {found.change:+}, score {found.score}")
    print(f"  Result: {found.status.upper()}  {found.severity or ''}  {found.evidence_ids}")
    for other in run.watched:
        print(f"  Also checked: {other.metric} {other.actual}, normal is {other.expected}: {other.status.upper()}")
    for number in [found] + run.watched:
        print(f"  Past days, {number.metric}: {number.past_check}")
    if found.jobs:
        print(f"  Jobs: {found.jobs}")
    if where:
        print("\n  Steps")
        for step in where.steps:
            mark = {True: "ok ", False: "BAD", None: "?  "}[step.ok] if step.has_checks else "-  "
            print(f"    {mark} {step.name}  {step.evidence_ids}")
            for text in [step.finding] if step.finding else []:
                print(f"          {text}")
            for text in step.notes:
                print(f"          note: {text}")
        print(f"\n  First bad step: {where.first_bad_step or 'unknown'}")
        for item in where.shared_by_affected:
            print(f"  Affected records share: {item.field} = {item.value} "
                  f"({item.bad} of {item.records} bad, explains {item.explains_pct}% of the extra)")
        several = any(n.status == DetectionStatus.INCIDENT for n in run.watched)
        if where.priority_bad is not None:
            print(f"  Bad priority records {'for every wrong number' if several else 'in that group' if where.shared_by_affected else 'that day'}: {where.priority_bad}")
        for text in where.missing:
            print(f"  Missing: {text}")
    if run.suspects:
        print("\n  Suspects")
        for s in run.suspects:
            print(f"    {s.suspect_id} {s.status.upper():<8}{s.change_ref}  {s.summary}")
            print(f"           {s.reason}")
    if run.replay:
        print("\n  Replay")
        for r in run.replay.runs:
            result = {True: "BAD", False: "ok ", None: "?  "}[r.is_bad]
            print(f"    {r.run_id} {result} {r.metric_value}  on: {', '.join(r.changes_on) or 'nothing'}"
                  f"  ({r.purpose}, {r.duration_ms} ms)  {r.evidence_id}")
            if r.error:
                print(f"           {r.failed_step or 'the result'}: {r.error}")
        print(f"\n  Cause found by replay: {' + '.join(run.replay.cause_ids) or 'none'}")
        separate = "yes, as separate causes" if run.replay.confirmed_separately else "no"
        print(f"  Confirmed both ways: {'yes' if run.replay.confirmed_both_ways else separate}")
        if run.replay.still_bad_with_all_undone:
            print("  The number is still bad with every replayable change undone")
    if run.checks:
        print("\n  Evidence checks")
        for c in run.checks:
            if c.result != "unknown":
                print(f"    {c.result.upper():<11} {c.suspect_id or 'records'}  {c.kind}: {c.text}  {c.evidence_ids}")
        print(f"    ({sum(c.result == 'unknown' for c in run.checks)} more could not tell)")
    if run.rounds:
        print("\n  Further checks, before the verdict")
        for r in run.rounds:
            print(f"    Round {r.number}. Unknown: {r.unknown}")
            print(f"      Chosen by the {'AI' if r.chosen_by == 'ai' else 'fixed order'}: {r.question}. {r.why}")
            print(f"      {r.came_back[:160]}. {r.changed}  {r.evidence_ids}")
    if run.verdict:
        print(f"\n  VERDICT: {run.verdict.verdict}, confidence {run.verdict.confidence}" + (f", {run.verdict.finding}" if run.verdict.finding else ""))
        print(f"  Failure domain: {', '.join(d.name for d in run.domains)}")
        if run.story and run.story.causes:
            print(f"  {run.story.causes}")
        for text in run.story.also if run.story else ():
            print(f"  Also did harm: {text}")
        for claim in run.verdict.causal_chain:
            print(f"    - {claim.text}  {claim.evidence_ids}")
        for text in run.verdict.missing:
            print(f"    Missing: {text}")
        for text in run.verdict.would_settle:
            print(f"    Would settle it: {text}")
    if run.impact:
        show_impact(run.impact)
    if run.assistant:
        show_assistant(run)
    totals = run.trace.totals
    print(f"\n  Trace: {len(run.trace.items)} steps, {totals.tool_calls} tool calls, {totals.replay_runs} of them replay runs, "
          f"{totals.llm_calls} LLM calls with {totals.tokens_in + totals.tokens_out} tokens")
    print()


def show_assistant(run: Investigation) -> None:
    part = run.assistant
    print(f"\n  AI assistant: suggestions, not proof. {part.status.upper()}{f', {part.reason}' if part.reason else ''}")
    for lead in part.leads:
        print(f"    Lead, {lead.status}: {lead.summary.rstrip(".")}. {lead.why}  {lead.suspect_id or ''}  {lead.evidence_ids}")
    for found in part.instructions_found:
        print(f"    Ignored an instruction in a note ({found.found_by}): {found.quote}  {found.evidence_ids}")
    for idea in part.ideas:
        print(f"    Idea: {idea.text}  {idea.evidence_ids}")
    print(f"\n  Report, written by the {'LLM' if run.report.written_by == 'llm' else 'template'}")
    for sentence in run.report.sentences:
        print(f"    {sentence.text}  {sentence.evidence_ids}")


def show_impact(impact) -> None:
    print(f"\n  Impact on {impact.day}  {impact.evidence_ids}")
    for reason in impact.reasons:
        print(f"    {reason}")
    if impact.summary:
        print(f"    {impact.summary}")
    if impact.groups:
        show_groups(impact.groups)
    else:
        for result in impact.results:
            print(f"    Compared with {result.label}  ({result.run_id})")
            show_groups(result.groups)
        if impact.results:
            print("    The right count depends on which change was intended. We do not know which")
    for text in impact.not_compared if impact.available else ():
        print(f"    {text}")
    if impact.available:
        print(f"    {impact.due:>5} due in total")
    if impact.past_days:
        print(f"    {impact.past_summary}")


def show_groups(groups) -> None:
    for group in groups:
        split = ", ".join(f"{count} {priority}" for priority, count in group.by_priority.items())
        print(f"    {group.records:>5} {group.label}" + (f" ({split})" if split else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate the newest number of a platform")
    parser.add_argument("--connector", metavar="MODULE:CLASS", help="the company's connector, instead of the setting FAULTLINE_CONNECTOR")
    args = parser.parse_args()
    load_env()
    try:
        chosen = load_connector(args.connector)
        with chosen() as connector:
            run = investigate(connector, chosen.main_metric, llm=LLMClient.from_env())
    except (ConnectorProblem, PlatformError, UnknownEvidence) as error:
        sys.exit(str(error))
    show(run)
    print(f"  Saved to runs/{run.incident_id}.json\n")


if __name__ == "__main__":
    main()
