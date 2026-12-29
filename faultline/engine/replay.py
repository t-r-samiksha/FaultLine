"""Find the changes that cause the problem by re-running the pipeline without some of them."""
import time
from contextlib import contextmanager
from datetime import date
from typing import Callable

from faultline.connectors.base import Fact
from faultline.engine.chains import chains, with_earlier, with_later
from faultline.engine.detect import compare_with
from faultline.engine.measure import show
from faultline.engine.records import same_records
from faultline.formats import (Detection, DetectionStatus, Layer, Moved, ReplayOutcome, ReplayRun, Suspect,
                               SuspectStatus)
from faultline.sandbox import SandboxError
from faultline.security.masking import mask

MAX_RUNS = 60
MAX_SECONDS = 600
FEW_ENOUGH = 20     # with more changes, every run is needed for the search, so a hint gets none of its own
# Changes of these kinds can be undone, as long as the old version is still known.
CAN_BE_UNDONE = {Layer.CODE, Layer.CONFIG, Layer.SCHEMA, Layer.SOURCE, Layer.NETWORK}


class LimitReached(Exception):
    pass


class Runner:
    """Runs each set of changes at most once, and records every run."""

    def __init__(self, run: Callable[[set[str]], dict], ids: list[str],
                 detection: Detection, log, outcome: ReplayOutcome, others: list[Detection], suspects: list[Suspect] = (),
                 records: Callable[[frozenset], list | None] | None = None):
        """records gives the result of each record of a run that was made, if they could be read."""
        self.records = records or (lambda _: None)
        self.run, self.ids, self.detection, self.others, self.suspects = run, ids, detection, others, list(suspects)
        self.log, self.outcome = log, outcome
        self.done: dict[frozenset, ReplayRun] = {}
        self.seconds = 0.0                  # of replay. Waiting for the AI between two runs does not count
        self.stay_on: list[str] = []        # older changes, while they are on in every run

    def try_set(self, on: list[str], purpose: str) -> ReplayRun:
        key = frozenset(with_earlier(self.suspects, set(on) | set(self.stay_on)))
        if key in self.done:
            return self.done[key]
        if len(self.done) >= MAX_RUNS:
            raise LimitReached(f"Stopped after {MAX_RUNS} replay runs")
        if self.seconds > MAX_SECONDS:
            raise LimitReached(f"Stopped after {MAX_SECONDS} seconds of replay")

        began, values, is_bad, step, error = time.monotonic(), {}, None, None, None
        try:
            histories = self.run(set(key))
            if not self.others:         # with one metric, run returns its history directly
                histories = {self.detection.metric: histories}
            values = {name: history.get(self.detection.day) for name, history in histories.items()}
            is_bad = self.judge(histories)
        except SandboxError as problem:
            step, error = problem.step, mask(problem.error or str(problem))[:300]
            is_bad = True if self.same_failure(problem) else None
        self.seconds += time.monotonic() - began
        value = values.get(self.detection.metric)
        changes_on = [i for i in self.ids if i in key and i not in self.stay_on]
        stay_on = list(self.stay_on)
        result = {"value": value, "is_bad": is_bad, "error": error,
                  "other_values": {d.metric: values.get(d.metric) for d in self.others}, "changes_on": changes_on,
                  "undone": [i for i in self.ids if i not in key]} | ({"older_on": stay_on} if stay_on else {}) | ({"step": step} if step else {})
        evidence_id = self.log.record(Fact("sandbox", f"Run the pipeline. {purpose}", result))
        replay_run = ReplayRun(run_id=f"RUN-{len(self.done) + 1:02d}", purpose=purpose, changes_on=changes_on, older_on=stay_on,
                               metric_value=value, is_bad=is_bad, failed_step=step, error=error, evidence_id=evidence_id,
                               duration_ms=round(1000 * (time.monotonic() - began)))
        self.log.trace.add("tool_call", "replay_run", {
            "run_id": replay_run.run_id, "purpose": purpose, "changes_on": changes_on, "value": value,
            "is_bad": is_bad, "error": error} | ({"step": step} if step else {}), began).saved_as.append(evidence_id)
        self.done[key] = replay_run
        self.outcome.runs.append(replay_run)
        return replay_run

    def same_failure(self, problem: SandboxError) -> bool:
        """When the live job failed, only the same error in the same step counts as the same problem."""
        live = self.detection
        return (live.failed_step is not None and problem.step == live.failed_step
                and problem.error is not None and mask(problem.error)[:300] == live.failed_error)

    def judge(self, histories: dict[str, dict[date, float]]) -> bool | None:
        """The same rule as detection, against the same past: as first published, or else as the platform shows it. The sandbox builds the past days
        again, so next to its own past a change that shifts every day would look normal here. Bad: a number is wrong the way it is live. Good: every number is normal.

        None: something else is wrong, such as records lost by an undo. That is neither proof nor a fix."""
        same_problem = another_problem = False
        for live in [self.detection] + self.others:
            history, day = histories[live.metric], self.detection.day
            if day not in history:
                return None
            result = compare_with(live, history[day], live.past or live.seen or history)
            if live.seen and not live.past and result.abnormal and live.change is not None and (result.change > 0) != (live.change > 0):
                result = compare_with(live, history[day], history)      # an undone change may have moved the platform's past days as well
            if result.abnormal is None:
                return None
            if result.abnormal and live.status == DetectionStatus.INCIDENT and live.change is not None \
                    and (result.change > 0) == (live.change > 0):
                same_problem = True
            elif result.abnormal:
                another_problem = True
        return True if same_problem else (None if another_problem else False)

    def values(self, run: ReplayRun) -> dict[str, float | None]:
        """Every watched number of one run."""
        saved = next(e for e in self.log.run.evidence if e.evidence_id == run.evidence_id)
        return {self.detection.metric: run.metric_value} | saved.result["other_values"]

    def same_results(self, one: list[str], other: list[str]) -> bool | None:
        """Do these two sets of changes give every record the same result, and the same numbers? None when a run failed."""
        first, second = (self.try_set(on, "Is anything still wrong?") for on in (one, other))
        if first.is_bad is None or second.is_bad is None:
            return None
        found = [self.records(frozenset(run.changes_on + run.older_on)) for run in (first, second)]
        return (None in found or same_records(*found)) and not moves([], first, second, self)

    def matches_live(self, run: ReplayRun) -> bool:
        """Does this run show what the platform shows?"""
        if self.detection.actual is None:
            same = run.is_bad is True
        else:
            shown = self.values(run)
            same = all(shown[d.metric] is not None and abs(shown[d.metric] - d.actual) <= d.measure.gap
                       for d in [self.detection] + self.others if d.actual is not None)
        self.log.trace.rule("sandbox_matches_live", run_id=run.run_id, sandbox=run.metric_value,
                            live=self.detection.actual, max_gap=self.detection.measure.gap, result=same)
        return same

    def is_bad(self, on: list[str], purpose: str = "Search for a smaller set") -> bool:
        """A failed run is unknown, so it never counts as bad."""
        return self.try_set(on, purpose).is_bad is True

    def is_good(self, on: list[str], purpose: str) -> bool:
        """A failed run never counts as good either."""
        return self.try_set(on, purpose).is_bad is False


def smallest_failing_set(changes: list[str], is_bad: Callable[[list[str]], bool]) -> list[str]:
    """Delta debugging: keep cutting the list while what is left still causes the problem."""
    current, parts = list(changes), 2
    while len(current) >= 2:
        size = max(1, len(current) // parts)
        chunks = [current[i:i + size] for i in range(0, len(current), size)]
        reduced = False
        for chunk in chunks:
            if len(chunk) < len(current) and is_bad(chunk):
                current, parts, reduced = chunk, 2, True
                break
        if not reduced:
            for chunk in chunks:
                rest = [c for c in current if c not in chunk]
                if rest and len(rest) < len(current) and is_bad(rest):
                    current, parts, reduced = rest, max(parts - 1, 2), True
                    break
        if not reduced:
            if parts >= len(current):
                break
            parts = min(len(current), parts * 2)
    return current


def replay(suspects: list[Suspect], run: Callable[[set[str]], dict],
           detection: Detection, log, others: list[Detection] | None = None, records: Callable[[frozenset], list | None] | None = None) -> ReplayOutcome:
    """The recent changes, and then the older ones."""
    search = Search(suspects, run, detection, log, others, records=records)
    search.test_older(search.waiting())
    return search.outcome


class Search:
    """First the recent changes, with the older ones left in place. After that, older changes can be tested too."""

    def __init__(self, suspects: list[Suspect], run: Callable[[set[str]], dict], detection: Detection, log,
                 others: list[Detection] | None = None, first: tuple[list[str], str] | None = None, records: Callable[[frozenset], list | None] | None = None):
        """others are further numbers that must be normal before a run counts as good.
        first: changes to undo before the search starts, and why. It only changes the order: the search is the same, and uses this result."""
        self.suspects, self.log = suspects, log
        self.outcome = outcome = ReplayOutcome(no_live_number=detection.actual is None)
        self.tested = [s.suspect_id for s in suspects if s.replayable and not s.older]
        older = [s.suspect_id for s in suspects if s.replayable and s.older]
        outcome.older_not_tested = [s.suspect_id for s in suspects if s.older]
        self.runner = Runner(run, self.tested + older, detection, log, outcome, others or [], suspects, records)
        self.runner.stay_on = older
        self.as_found = [(s, s.status, s.reason, list(s.evidence_ids)) for s in suspects]
        with self.limits():
            search([s for s in suspects if not s.older], self.tested, self.runner, detection, outcome, first)

    @contextmanager
    def limits(self):
        """Stop at a limit, and then say what every suspect's place is, from the start."""
        outcome = self.outcome
        try:
            yield
        except LimitReached as limit:
            outcome.missing.append(str(limit))
            if not outcome.proven:
                outcome.cause_ids = []
        outcome.ran = bool(outcome.runs)
        self.missing = list(outcome.missing)        # without what the labels add
        for suspect, status, reason, evidence_ids in self.as_found:
            suspect.status, suspect.reason, suspect.evidence_ids = status, reason, list(evidence_ids)
        label_suspects(self.suspects, outcome)
        self.log.trace.rule("confirm_causes", cause_ids=outcome.cause_ids, confirmed_both_ways=outcome.confirmed_both_ways,
                            confirmed_separately=outcome.confirmed_separately, could_not_undo=outcome.could_not_undo,
                            not_ruled_out=outcome.not_ruled_out)

    def waiting(self) -> list[str]:
        """Older changes that can still be tested."""
        found = self.outcome
        if not found.reproduced_live or found.could_not_undo or found.still_bad_with_all_undone is None:
            return []
        return [i for i in self.runner.stay_on if i in found.older_not_tested]

    def test_older(self, chosen: list[str]) -> bool | None:
        """Did one of these changes, harmless for more than a week, become part of the cause? None when a run failed.

        With a proven cause: does the cause alone still break the number when they are undone too? Then they do not matter.
        Without one: does undoing them as well fix the number? If they matter, search again among all changes."""
        if not chosen:
            return None
        answer, runner, outcome = None, self.runner, self.outcome
        outcome.missing, before = self.missing, runner.stay_on
        with self.limits():
            runner.stay_on = [i for i in before if i not in chosen]
            if outcome.proven:
                runs = [runner.try_set(with_later(self.suspects, cause), "Only the cause on, with older changes undone too") for cause in outcome.cause_sets]
                answer = None if any(r.is_bad is None for r in runs) else not all(r.is_bad for r in runs)
            else:
                undone = runner.try_set([], "Older changes undone too")
                answer = None if undone.is_bad is None else not undone.is_bad
                if undone.is_bad and runner.detection.actual is not None and not runner.matches_live(undone):
                    outcome.undone_matches_live = False
            if answer is None:
                runner.stay_on = before
            else:
                outcome.older_not_tested = [i for i in outcome.older_not_tested if i not in chosen]
                self.tested += chosen
            if answer:
                self.search_again(chosen)
        return answer

    def search_again(self, chosen: list[str]) -> None:
        """What was found without these changes is incomplete, so it is not kept if this search cannot finish."""
        outcome = self.outcome
        outcome.cause_ids, outcome.cause_sets, outcome.moved, outcome.also_moved, outcome.also_harm, outcome.missing = [], [], [], [], [], []
        outcome.also_harm_checked = False
        outcome.confirmed_both_ways = outcome.confirmed_separately = False
        outcome.still_bad_with_all_undone, outcome.undone_matches_live = False, True
        for run in outcome.runs:            # from now on they are changes like any other
            run.changes_on = [i for i in self.runner.ids if i in run.changes_on or (i in chosen and i in run.older_on)]
            run.older_on = [i for i in run.older_on if i not in chosen]
        find_causes(self.tested, self.runner, outcome)


def search(suspects: list[Suspect], ids: list[str], runner: Runner,
           detection: Detection, outcome: ReplayOutcome, first: tuple[list[str], str] | None = None) -> None:
    everything = runner.try_set(ids, "All replayable changes on")
    if everything.is_bad is None:
        outcome.missing.append(f"The sandbox could not run the pipeline{why_failed(everything)}")
        return
    if not everything.is_bad or not runner.matches_live(everything):
        outcome.missing.append(f"The sandbox gives {show(everything.metric_value, detection.measure)} but the live number is "
                               f"{show(detection.actual, detection.measure)}, so replay cannot be trusted")
        return
    outcome.reproduced_live = True

    undone = runner.try_set([], "All replayable changes undone")
    outcome.still_bad_with_all_undone = undone.is_bad
    if outcome.still_bad_with_all_undone is None:
        outcome.missing.append(f"With all replayable changes undone, the run failed or another number was wrong{why_failed(undone)}")
        return

    # A change that feeds the number but cannot be undone is present in every run, so it could be all
    # or half of the cause without us seeing it. Then we can neither blame the rest nor clear them.
    outcome.could_not_undo = [s.suspect_id for s in hidden_changes(suspects)]
    if outcome.still_bad_with_all_undone and detection.actual is not None and not runner.matches_live(undone):
        outcome.undone_matches_live = False
        measure_moves(ids, everything, runner, outcome)
    if not outcome.could_not_undo and not outcome.still_bad_with_all_undone:
        if first and len(ids) <= FEW_ENOUGH and (hinted := with_later(suspects, first[0])):
            runner.try_set([i for i in ids if i not in hinted], first[1])
        find_causes(ids, runner, outcome)


def why_failed(run: ReplayRun) -> str:
    """The step and the database's own words, if a run failed."""
    return "" if run.error is None else f". {run.failed_step or 'A question about the result'} stopped with: {run.error}"


def measure_moves(ids: list[str], everything: ReplayRun, runner: Runner, outcome: ReplayOutcome) -> None:
    """The number moved but is still bad. Undo each change alone, then all together, and note how far it moved."""
    for undone in chains(runner.suspects, ids) + ([ids] if len(ids) > 1 else []):
        run = runner.try_set([i for i in ids if i not in undone], f"Undo {' and '.join(undone)} only")
        outcome.moved += moves(undone, everything, run, runner)


def moves(undone: list[str], before: ReplayRun, after: ReplayRun, runner: Runner) -> list[Moved]:
    """How far each watched number is apart in these two runs, if that is more than a rounding difference."""
    if after.is_bad is None:
        return []
    then, now = runner.values(before), runner.values(after)
    gap = {d.metric: d.measure.gap for d in [runner.detection] + runner.others}
    return [Moved(suspect_ids=undone, metric=metric, before=then[metric], after=value, evidence_ids=[before.evidence_id, after.evidence_id])
            for metric, value in now.items() if then[metric] is not None and value is not None and abs(value - then[metric]) > gap[metric]]


def hidden_changes(suspects: list[Suspect]) -> list[Suspect]:
    return [s for s in suspects if s.status == SuspectStatus.OPEN and s.feeds_metric and not s.replayable]


def find_causes(ids: list[str], runner: Runner, outcome: ReplayOutcome) -> None:
    """Find each separate cause, then confirm every one of them with the others undone.

    Changes of the same thing are searched as one, because only the newest value is in force. After that, the one that broke it is named."""
    flat = lambda groups: [i for group in groups for i in group]       # noqa: E731
    breaks = lambda groups: runner.is_bad(flat(groups))                 # noqa: E731
    causes, rest = [], chains(runner.suspects, ids)
    while rest and breaks(rest):
        cause = smallest_failing_set(rest, breaks)
        causes.append(cause)
        rest = [group for group in rest if group not in cause]

    confirmed = runner.is_good(flat(rest), "Undo every cause found")
    found, blamed = [flat(cause) for cause in causes], []
    for cause in causes:
        others = set(flat(flat(other) for other in causes if other is not cause))
        base = [i for i in ids if i not in others]
        if not runner.is_bad(flat(cause), "Only this cause on") or not runner.is_bad(base, "Undo the other causes"):
            confirmed = False
        blamed.append([])
        for group in cause:
            without = [i for i in base if i not in group]
            if runner.is_good(without, f"Undo {' and '.join(group)}" + (" and the other causes" if others else " only")):
                broke = who_broke_it(group, base, runner)
                blamed[-1] += [broke] if broke else group
                confirmed = confirmed and broke is not None
                continue
            confirmed = False
            blamed[-1] += group
            if runner.is_bad(without):      # another set, sharing a change with this one, also breaks it
                overlap = flat(smallest_failing_set(chains(runner.suspects, without), breaks))
                if overlap not in found:
                    found.append(overlap)
                    blamed.append(overlap)

    outcome.cause_sets = blamed[:len(causes)] if confirmed else found[:len(causes)]
    named = outcome.cause_sets if confirmed else found
    outcome.cause_ids = [i for i in ids if any(i in cause for cause in named)]
    outcome.confirmed_both_ways = confirmed and len(causes) == 1
    outcome.confirmed_separately = confirmed and len(causes) > 1
    if confirmed:
        find_other_harm(ids, runner, outcome)
        run_what_is_counted(ids, runner, outcome)
    if not outcome.confirmed_both_ways:
        sets = " and ".join("+".join(cause) for cause in named)
        outcome.missing.append(f"No single undo fixes the number. Sets that each break it: {sets}")


def run_what_is_counted(ids: list[str], runner: Runner, outcome: ReplayOutcome) -> None:
    """The search undoes every change of a thing at once. The counts and the recovery check undo only the change that broke it and what came after it.

    Most of these runs were made before, and are not repeated."""
    causes, parts = outcome.cause_sets, outcome.cause_sets + outcome.also_harm
    if not runner.is_good(without(ids, runner, causes), "Undo only what broke it"):
        outcome.confirmed_both_ways = outcome.confirmed_separately = False      # together they are not normal, so this is no proof
        return
    runner.try_set(without(ids, runner, parts), "Undo every change that did harm")
    for part in parts:
        others = [other for other in parts if other is not part]
        for undone in [others] * bool(others) + [others + [[i]] for i in part] * (len(part) > 1 and part in causes):
            runner.try_set(without(ids, runner, undone), f"Undo {' and '.join(i for group in undone for i in group)}, to count the records")


def without(ids: list[str], runner: Runner, undone: list[list[str]]) -> list[str]:
    taken = with_later(runner.suspects, [i for group in undone for i in group])
    return [i for i in ids if i not in taken]


def who_broke_it(group: list[str], base: list[str], runner: Runner) -> str | None:
    """Step back from the newest change until the number is right. Older versions than that are not tried: they were replaced.

    None when a step in between could not be tested."""
    for number in range(len(group) - 1, 0, -1):
        run = runner.try_set([i for i in base if i not in group[number:]], f"Step back to before {group[number]}")
        if run.is_bad is None:
            return None
        if run.is_bad is False:
            return group[number]
    return group[0]


def find_other_harm(ids: list[str], runner: Runner, outcome: ReplayOutcome) -> None:
    """With the causes undone the number is normal, but is every record right? If not, find the changes that did the rest.

    The same search as for the causes. Here a set is harmful when some record has another result than without any change."""
    on = without(ids, runner, outcome.cause_sets)
    flat = lambda groups: [i for group in groups for i in group]                    # noqa: E731
    harmful = lambda groups: runner.same_results(flat(groups), []) is False         # noqa: E731
    healed, rest = runner.try_set(on, "Undo only what broke it"), chains(runner.suspects, on)
    while rest and harmful(rest):
        harm = smallest_failing_set(rest, harmful)
        rest = [group for group in rest if group not in harm]
        outcome.also_harm.append([who_did_it(group, [g for g in harm if g is not group], harmful) for group in harm])
    outcome.also_harm_checked = healed.is_bad is not None
    for harm in outcome.also_harm:
        run = runner.try_set([i for i in on if i not in with_later(runner.suspects, harm)], f"Undo every cause and {' and '.join(harm)}")
        outcome.also_moved += moves(harm, healed, run, runner)


def who_did_it(group: list[str], others: list[list[str]], harmful: Callable[[list[list[str]]], bool]) -> str:
    """Step back from the newest change of one thing until the harm is gone."""
    return next((group[number] for number in range(len(group) - 1, 0, -1) if not harmful(others + [group[:number]])), group[0])


def label_suspects(suspects: list[Suspect], outcome: ReplayOutcome) -> None:
    """Only a confirmed cause blames or clears anything. Otherwise every suspect stays open."""
    label_older([s for s in suspects if s.older], outcome)
    kept_it = set(with_later(suspects, outcome.cause_ids)) - set(outcome.cause_ids) if outcome.proven else set()
    small, moved_it = {i for harm in outcome.also_harm for i in harm}, {i for item in outcome.also_moved for i in item.suspect_ids}
    suspects = [s for s in suspects if not s.older]
    waiting, lost = [], [s for s in hidden_changes(suspects) if s.layer in CAN_BE_UNDONE]
    # A proven cause settles the question. Without one, a change that could be involved must stay open.
    doubtful = [] if outcome.proven else [s for s in suspects if not s.replayable and s.could_alter is not False]
    outcome.not_ruled_out = [s.suspect_id for s in doubtful]
    reopened = [s for s in doubtful if s.status == SuspectStatus.DROPPED]
    for suspect in reopened:
        suspect.status, suspect.reason = SuspectStatus.OPEN, f"{suspect.reason}, but it was not ruled out"
    moved = {i for item in outcome.moved if len(item.suspect_ids) == 1 for i in item.suspect_ids}
    outcome.lost_old_version = [s.suspect_id for s in lost]
    outcome.missing += [f"{s.suspect_id} feeds the number but could not be undone: {s.reason}" for s in lost]
    for suspect in suspects:
        if suspect.status != SuspectStatus.OPEN:
            continue
        if not outcome.proven:
            if suspect.suspect_id in outcome.cause_ids:
                suspect.reason = "Part of a set that breaks the number, but not confirmed"
            if suspect.suspect_id in moved:
                suspect.reason = "Undoing it moves the number but does not fix it"
            suspect.reason = suspect.reason or ("Replay could not decide" if outcome.ran else "Not tested")
            waiting += [] if suspect.replayable or suspect in reopened else [suspect.suspect_id]
            continue
        suspect.evidence_ids += [r.evidence_id for r in outcome.runs]
        if suspect.suspect_id in outcome.cause_ids:
            suspect.status, suspect.reason = SuspectStatus.CAUSE, "The number breaks with it and is fixed without it"
        elif suspect.suspect_id in kept_it:
            suspect.status, suspect.reason = SuspectStatus.CLEARED, "It changed the same thing later and did not repair it"
        elif suspect.suspect_id in small:
            suspect.status = SuspectStatus.ALSO_HARM
            suspect.reason = "Not the cause, but it did harm too. It still moves the number a little" if suspect.suspect_id in moved_it else "Not the cause, but it did harm too: some records are wrong because of it"
        elif suspect.replayable:
            suspect.status, suspect.reason = SuspectStatus.CLEARED, "The problem appears without this change"
        else:
            suspect.status, suspect.reason = SuspectStatus.CLEARED, "Not tested; the problem appears without it"
    if reopened:
        outcome.missing.append(f"Not tested, and not ruled out: {', '.join(s.suspect_id for s in reopened)}")
    if waiting:
        outcome.missing.append(f"Not tested, because they cannot be undone: {', '.join(waiting)}")


def label_older(older: list[Suspect], outcome: ReplayOutcome) -> None:
    """An older change is a cause only if replay confirmed it. If it could not be tested, that is said and nothing else changes."""
    tested = [r.evidence_id for r in outcome.runs]
    for suspect in older:
        if suspect.suspect_id in outcome.older_not_tested:
            why = f": {suspect.reason}" if suspect.reason else ""
            suspect.status, suspect.reason = SuspectStatus.DROPPED, f"Harmless for more than a week, but not tested{why}"
            continue
        suspect.evidence_ids += tested
        if outcome.proven and suspect.suspect_id in outcome.cause_ids:
            suspect.status, suspect.reason = SuspectStatus.CAUSE, "Harmless when it was made. Now the number breaks with it and is fixed without it"
        elif suspect.suspect_id in outcome.cause_ids:
            suspect.reason = "Part of a set that breaks the number, but not confirmed"
        elif outcome.proven:
            suspect.status, suspect.reason = SuspectStatus.CLEARED, "The problem appears without this change"
        elif outcome.still_bad_with_all_undone:
            suspect.reason = "The number is still wrong without it"      # only a confirmed cause clears a change
        else:
            suspect.reason = "Replay could not decide"
