"""Choose the verdict with fixed rules, and explain it with claims that point to evidence. No LLM here."""
from collections import defaultdict

from faultline.engine.chains import with_later
from faultline.engine.checks import STOPPED_BY
from faultline.engine.measure import day_text, moved_by, plain, show
from faultline.engine.story import title_of
from faultline.formats import (ChangedDay, CheckOutcome, CheckResult, Claim, DetectionStatus, Investigation, Measure, Names, ReplayOutcome,
                               Suspect, SuspectStatus, Verdict, VerdictType)

MIN_CHECKS = 2


def decide_verdict(replay: ReplayOutcome, checks: list[CheckResult]) -> tuple[VerdictType, list[str]]:
    """The first rule that fits wins. Returns the verdict and the changes to blame."""
    if replay.ran and not replay.reproduced_live:
        return VerdictType.INSUFFICIENT_EVIDENCE, []
    if replay.ran and replay.proven:
        return VerdictType.PROVEN, replay.cause_ids
    if stayed_bad(replay):
        hidden = replay.could_not_undo or replay.not_ruled_out or replay.not_read
        if replay.undone_matches_live and not hidden and explanations(checks):
            return VerdictType.NOT_CAUSED_BY_KNOWN_CHANGE, []
        return VerdictType.INSUFFICIENT_EVIDENCE, []
    best = best_supported(replay, checks)
    if len(best) == 1:
        return VerdictType.SUPPORTED, best
    return VerdictType.INSUFFICIENT_EVIDENCE, []


def confidence_of(run: Investigation, verdict: VerdictType) -> str:
    """High: replay showed it. Medium: independent checks agree, but replay did not show it. Low: it is not settled.

    "No known change caused it" is High only if every recorded change was really taken back in the sandbox. If one was ruled out
    only by what it can touch, the answer rests on the company's own list of its systems, so it is Medium."""
    if verdict == VerdictType.PROVEN:
        return "High"
    if verdict == VerdictType.NOT_CAUSED_BY_KNOWN_CHANGE:
        return "High" if all(s.replayable for s in run.suspects) and not run.replay.older_not_tested else "Medium"
    return "Medium" if verdict == VerdictType.SUPPORTED else "Low"


def stayed_bad(replay: ReplayOutcome) -> bool:
    """The sandbox produced a number, and it was still bad with every change undone."""
    return bool(replay.ran and replay.still_bad_with_all_undone and not replay.no_live_number)


def explanations(checks: list[CheckResult]) -> list[CheckResult]:
    """Checks on the records themselves that explain what happened. The connector lists the most serious first."""
    return [c for c in checks if c.finding and c.result == CheckOutcome.SUPPORTS]


def best_supported(replay: ReplayOutcome, checks: list[CheckResult]) -> list[str]:
    """Changes with the most kinds of check for them, at least two, and none against. More than one is a tie.

    A change that lost its old version is left out: that missing version is what we would need to know."""
    agreeing, against = defaultdict(set), set(replay.lost_old_version)
    for check in checks:
        if check.suspect_id and check.result == CheckOutcome.SUPPORTS:
            agreeing[check.suspect_id].add(check.kind)
        if check.suspect_id and check.result == CheckOutcome.CONTRADICTS:
            against.add(check.suspect_id)
    counts = {s: len(kinds) for s, kinds in agreeing.items() if s not in against and len(kinds) >= MIN_CHECKS}
    return [s for s, count in counts.items() if count == max(counts.values())]


def conclude(run: Investigation) -> None:
    """Decide, then write down why and what is missing."""
    if run.detection.status == DetectionStatus.UNCERTAIN:
        run.verdict = Verdict(verdict=VerdictType.INSUFFICIENT_EVIDENCE, confidence="Low", causal_chain=what_happened(run),
                              missing=[run.detection.why or "Too few past values to tell whether this number is wrong"],
                              would_settle=[f"Whether {day_text(run.detection.may_miss)} should already have a number. After the next runs FAULTLINE knows how long one usually takes"
                                            if run.detection.may_miss else "More past values of this number, from the same weekday"])
        return
    verdict, cause_ids = decide_verdict(run.replay, run.checks)
    chain, missing, finding = what_happened(run), list(run.replay.missing), None
    causes = [s for s in run.suspects if s.suspect_id in cause_ids]
    for s in causes:
        chain.append(Claim(text=f"{s.suspect_id}: {s.summary}", evidence_ids=s.evidence_ids[:1]))
        if s.commit:
            chain.append(Claim(text=f"{s.suspect_id} is commit {s.commit.commit[:8]} of {s.commit.author}. The pipeline ran exactly this SQL" if s.commit.found
                               else f"{s.suspect_id} has no commit in the code repository. {s.commit.why}", evidence_ids=[s.commit.evidence_id]))
    runs = [r.evidence_id for r in run.replay.runs]

    if verdict == VerdictType.PROVEN:
        text = ("The number breaks with this change, and undoing it fixes the number" if len(causes) == 1 else
                "The number breaks with these changes together, and undoing any one of them fixes it"
                if run.replay.confirmed_both_ways else
                "Each cause breaks the number alone, and only undoing all of them fixes it")
        chain.append(Claim(text=text, evidence_ids=runs))
        chain += kept_the_mistake(run, causes) + also_moves(run) + also_harmed(run)
        found, missing = about_older(run, causes)
        chain += found
    elif verdict == VerdictType.NOT_CAUSED_BY_KNOWN_CHANGE:
        clues = explanations(run.checks)
        chain += why_no_change(run) + [Claim(text=c.text, evidence_ids=c.evidence_ids) for c in clues]
        finding = clues[0].finding
    elif stayed_bad(run.replay):
        found, gaps = what_we_know(run)
        chain, missing = chain + found, missing + gaps
    elif verdict == VerdictType.SUPPORTED:
        for check in run.checks:
            if check.suspect_id in cause_ids and check.result == CheckOutcome.SUPPORTS:
                chain.append(Claim(text=f"{check.kind.capitalize()}: {check.text}", evidence_ids=check.evidence_ids))
        for suspect in causes:
            suspect.status, suspect.reason = SuspectStatus.CAUSE, "Several checks point to it, but replay did not prove it"
    else:
        tied = best_supported(run.replay, run.checks)
        missing.append(f"The checks point equally to {', '.join(tied)}" if len(tied) > 1
                       else f"No change is supported by {MIN_CHECKS} independent checks")
        if stopped := what_stopped_it(run):
            missing.append(f"No recorded change explains why {stopped}")
    missing += run.replay.not_read
    run.verdict = Verdict(verdict=verdict, confidence=confidence_of(run, verdict), finding=finding, cause_ids=cause_ids, causal_chain=chain, missing=missing,
                          would_settle=what_would_settle(run) if verdict == VerdictType.INSUFFICIENT_EVIDENCE else [])


def kept_the_mistake(run: Investigation, causes: list[Suspect]) -> list[Claim]:
    """Later changes of the same thing that did not repair it."""
    blamed = [s.suspect_id for s in causes]
    later = [s for s in run.suspects if s.suspect_id in with_later(run.suspects, blamed) and s.suspect_id not in blamed]
    return [Claim(text=f"{names(later)} changed the same thing later and did not repair it", evidence_ids=ids_of(later))] if later else []


def also_moves(run: Investigation) -> list[Claim]:
    return [Claim(text=f"With every cause undone, {' and '.join(m.suspect_ids)} still moves {title(run, m.metric)} from {show(m.after, measure_in(run, m.metric))} to {show(m.before, measure_in(run, m.metric))}. That alone is within the normal range",
                  evidence_ids=m.evidence_ids) for m in run.replay.also_moved]


def also_harmed(run: Investigation) -> list[Claim]:
    """Smaller mistakes that only the records show. Those that move the number are in also_moves."""
    said = [m.suspect_ids for m in run.replay.also_moved]
    return [Claim(text=f"With every cause undone, some records are still wrong because of {' and '.join(harm)}. The number does not show it", evidence_ids=[r.evidence_id for r in run.replay.runs])
            for harm in run.replay.also_harm if harm not in said]


def about_older(run: Investigation, causes: list[Suspect]) -> tuple[list[Claim], list[str]]:
    """What a proof says about changes that are more than a week old."""
    day, chain, missing = day_text(run.detection.day), [], []
    slept = [s for s in causes if s.older]
    for s in slept:
        chain.append(Claim(text=f"{s.suspect_id} was made on {day_text(s.effective_at)}. It was harmless when it was made, and harmful since {day}: "
                                "the number a week earlier was still normal", evidence_ids=s.evidence_ids[:1] + run.detection.evidence_ids))
    if slept and len(slept) == len(causes):
        chain.append(Claim(text=f"No cause was made close to {day}, so something that is not in the change log may also have changed",
                           evidence_ids=ids_of(slept)[:1] + run.replay.evidence_ids[:1] + [r.evidence_id for r in run.replay.runs[:1]]))
        missing.append(f"What else changed shortly before {day}. The change log does not say")
    waiting = [s for s in run.suspects if s.suspect_id in run.replay.older_not_tested and s.feeds_metric is not False]
    if waiting:
        chain.append(Claim(text=f"{names(waiting)}: older, touches the same steps, and was not tested. It may play a part too",
                           evidence_ids=ids_of(waiting)))
    return chain, missing


def why_no_change(run: Investigation) -> list[Claim]:
    """The reasons for saying that no known change caused it."""
    replay, undone = run.replay, run.replay.runs[0].changes_on
    also = f", and with {', '.join(undone)} undone" if undone else ""
    chain = [Claim(text=f"The sandbox gives {show(replay.runs[-1].metric_value, run.detection.measure)} and the live number is {show(run.detection.actual, run.detection.measure)}, "
                        f"without any of the untested changes{also}",
                   evidence_ids=[r.evidence_id for r in replay.runs])]
    untested = [s for s in run.suspects if not s.replayable and not s.older]
    still_open = [s for s in untested if s.status == SuspectStatus.OPEN]
    if still_open:
        chain.append(Claim(text=f"{count(still_open, 'This', 'These')} not tested: {names(still_open)}. "
                                f"The problem appears without {'it' if len(still_open) == 1 else 'them'}", evidence_ids=ids_of(still_open) + [replay.runs[-1].evidence_id]))
    if untested:
        targets = sorted({s.target for s in untested})
        chain.append(Claim(text="No untested change can alter the source data or the calculation, according to the "
                                f"system inventory and the lineage. They changed: {', '.join(targets)}",
                           evidence_ids=ids_of(untested) + replay.evidence_ids[:1]))
    return chain + about_older(run, [])[0]


def what_we_know(run: Investigation) -> tuple[list[Claim], list[str]]:
    """The number stayed bad but the reason is not certain. Say what was found, and what stands in the way."""
    replay, clues = run.replay, explanations(run.checks)
    hidden = [s for s in run.suspects if s.suspect_id in set(replay.not_ruled_out + replay.could_not_undo)]
    doubts = ([f"{len(hidden)} change{'s' if len(hidden) > 1 else ''} to {', '.join(sorted({s.target for s in hidden}))} "
               f"{'were' if len(hidden) > 1 else 'was'} not ruled out"] if hidden else [])
    if not replay.undone_matches_live:
        doubts.append("undoing changes also moved the number")
    if replay.not_read:
        doubts.append("not every system of the company could be asked")
    chain = [Claim(text=f"{c.text}, but {' and '.join(doubts)}",
                   evidence_ids=c.evidence_ids + ids_of(hidden) + ([] if replay.undone_matches_live else
                                                                   [r.evidence_id for r in replay.runs])) for c in clues]
    chain += [Claim(text=f"{s.suspect_id} was not tested and could be involved: {s.could_alter_reason}",
                    evidence_ids=s.evidence_ids + replay.evidence_ids[:1]) for s in hidden]
    for item in replay.moved:
        together = " together" if len(item.suspect_ids) > 1 else ""
        normal = any(r.is_bad is False and r.evidence_id in item.evidence_ids for r in replay.runs)
        end = ". The number was normal then, but that alone is no proof" if normal else f", but did not fix it. {'They are' if together else 'It is'} not the full cause"
        chain.append(Claim(text=f"Undoing {' and '.join(item.suspect_ids)}{together} moved {title(run, item.metric)} by "
                                f"{moved_by(item.after - item.before, measure_in(run, item.metric))}, from {show(item.before, measure_in(run, item.metric))} to {show(item.after, measure_in(run, item.metric))}{end}",
                           evidence_ids=item.evidence_ids))
    missing = [f"Not ruled out: {s.suspect_id} {s.change_ref}, {s.summary} (target: {s.target})" for s in hidden]
    if not replay.undone_matches_live:
        missing.append("What explains the rest of the change after every known change is undone")
    if not clues:
        asked = [c for c in run.checks if c.finding]
        chain += [Claim(text=f"This does not explain it: {c.text}", evidence_ids=c.evidence_ids) for c in asked]
        missing.append(f"No check on the records explains what happened. Checked: {', '.join(c.kind for c in asked)}"
                       if asked else "There is no check on the records that could explain this number")
    return chain, missing


def what_would_settle(run: Investigation) -> list[str]:
    """The information that would turn "we cannot tell" into an answer. Never empty."""
    replay = run.replay
    needed = [f"The changes that {text.split(' could not be read')[0]} holds" for text in replay.not_read]
    doubtful = set(replay.not_ruled_out + replay.could_not_undo + replay.lost_old_version)
    for suspect in run.suspects:
        if suspect.suspect_id in doubtful:
            what = suspect.would_settle or f"What {suspect.target} was before the change"
            old = f" ({suspect.before_ref})" if suspect.before_ref and suspect.suspect_id in replay.lost_old_version else ""
            needed.append(f"{suspect.suspect_id} {suspect.change_ref}: {what}{old}")
    if stopped := what_stopped_it(run):
        error = run.detection.job_error
        needed.append(f"What happened to {error.object} before {error.job} started, from its owner or its own log")
    elif not replay.ran:
        needed.append("A finished pipeline run, so there is a number to compare with" if run.detection.actual is None
                      else "A replay that can run. " + "; ".join(replay.missing[:1]))
    elif not replay.reproduced_live:
        needed.append("What is different between the sandbox and the live platform")
    elif stayed_bad(replay):
        if not explanations(run.checks):
            needed.append("Independent records of what really happened to the affected records")
        if not replay.undone_matches_live:
            needed.append("Anything else that happened that day and is not in the change log")
    tied = best_supported(replay, run.checks)
    if len(tied) > 1:
        needed.append(f"Evidence that separates {' and '.join(tied)}")
    return needed or ["A replay that finishes and confirms one set of changes both ways"]


def what_stopped_it(run: Investigation) -> str | None:
    """The thing outside the pipeline that a job could not use. A sandbox cannot repeat this, so replay never proves it."""
    error = run.detection.job_error
    return STOPPED_BY[error.kind].format(error.object) if error and error.object and error.kind in STOPPED_BY else None


def count(changes: list[Suspect], one: str, many: str) -> str:
    return f"{one} 1 change was" if len(changes) == 1 else f"{many} {len(changes)} changes were"


def names(changes: list[Suspect]) -> str:
    return ", ".join(s.suspect_id for s in changes)


def ids_of(changes: list[Suspect]) -> list[str]:
    return list(dict.fromkeys(i for s in changes for i in s.evidence_ids))


def title(run: Investigation, metric: str) -> str:
    return title_of(metric, run.names or Names())


def measure_in(run: Investigation, metric: str) -> Measure:
    return next((d.measure for d in [run.detection] + run.watched if d.metric == metric), run.detection.measure)


def how_far(days: list[ChangedDay], measure: Measure) -> str:
    """By how much past days moved since they were first published."""
    moves = sorted(round(d.now - d.first, measure.digits) for d in days if d.now is not None)
    if not moves:
        return "Their numbers are gone"
    write = (lambda v: f"{v:+}") if measure.kind in ("percent", "rate") else (lambda v: ("+" if v >= 0 else "") + plain(v))
    unit = " points" if measure.kind == "percent" else f" {measure.unit}" if measure.unit else ""
    return f"They moved by {write(moves[0])}" + (f" to {write(moves[-1])}" if moves[0] != moves[-1] else "") + unit


def field_name(field: str, words: Names) -> str:
    """The connector's label in the middle of a sentence. An abbreviation keeps its capitals."""
    label = words.titles.get(field, field)
    return label if label[:2].isupper() else label[:1].lower() + label[1:]


def what_happened(run: Investigation) -> list[Claim]:
    """The part of the story that is true whatever the cause is."""
    found, where = run.detection, run.location
    name, day = title(run, found.metric), day_text(found.day)
    said = f"{name} was {show(found.actual, found.measure)} on {day}" if found.actual is not None else f"{name} has no number for {day}" if found.shown is None else \
        f"{name} has no new number for {day}. The platform still shows {show(found.shown, found.measure)}, but the newest run stopped, so this may be an old number"
    chain = [Claim(text=f"{said}; {f'normal is {show(found.expected, found.measure)}' if found.expected is not None else 'what is normal is not known'}. Jobs: {found.jobs}",
                   evidence_ids=found.evidence_ids)]
    if stopped := what_stopped_it(run):
        error = found.job_error
        chain.append(Claim(text=f"The job {error.job} stopped because {stopped}" + (f" for {error.account}" if error.account else "")
                                + f". Its log says: {error.text}", evidence_ids=found.evidence_ids[-1:]))
    if found.looks_better:
        chain.append(Claim(text="The number is better than usual. That can be wrong too, so it is checked like any other unusual number", evidence_ids=found.evidence_ids[:1]))
    if found.warning:
        chain.append(Claim(text=found.warning, evidence_ids=found.evidence_ids[:1]))
    for other in run.watched:
        if other.status == DetectionStatus.INCIDENT and other.actual is not None:
            chain.append(Claim(text=f"{title(run, other.metric)} was also wrong: {show(other.actual, other.measure)}, normally {show(other.expected, other.measure)}",
                               evidence_ids=other.evidence_ids))
    for item in [found] + run.watched:
        if item.changed_days:
            chain.append(Claim(text=f"{item.past_check} ({title(run, item.metric)}). {how_far(item.changed_days, item.measure)}",
                               evidence_ids=item.evidence_ids[1:2]))
    if where.few_records:
        chain.append(Claim(text=where.few_records, evidence_ids=where.few_records_evidence))
    for step in where.steps:
        if step.name == where.first_bad_step:
            chain.append(Claim(text=f"It first shows at {step.name}: {step.finding}", evidence_ids=step.evidence_ids))
    for item in where.shared_by_affected[:1]:
        words = run.names or Names()
        chain.append(Claim(text=f"{plain(item.bad)} of the {plain(item.records)} {words.records} with {field_name(item.field, words)} {item.value} are {words.bad}",
                           evidence_ids=item.evidence_ids))
    return chain
