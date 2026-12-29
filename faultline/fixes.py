"""Level 2: draft fixes for a proven cause, test each one in the sandbox, and put the result in a package for a person.

A draft comes from fixed rules, from the AI or from an engineer. The five tests are the same for all of them.

faultline fix INC-0007                                  draft, test and save a package
faultline fix INC-0007 --try order_results=my_fix.sql   also test your own SQL for a step

FAULTLINE never applies a fix. It hands over a patch file, and afterwards it only looks whether the number recovered.
"""
import argparse
import difflib
import hashlib
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from faultline.connectors.base import Fact, PlatformError, SettingFix
from faultline.engine.chains import with_later
from faultline.engine.detect import compare_days, detect, rounded
from faultline.engine.example import Example, example_of
from faultline.engine.impact import same_number, values_of, wrong_records
from faultline.engine.evidence import FILE_LOCK, EvidenceLog
from faultline.engine.measure import day_text, show
from faultline.engine.locate import steps_in_order
from faultline.engine.records import same_records
from faultline.engine.replay import Runner
from faultline.engine.seen import FirstSeen
from faultline.engine.story import how_many, title_in
from faultline.engine.suspects import list_suspects
from faultline.env import load_env
from faultline.formats import DetectionStatus, Evidence, Investigation, ReplayOutcome, Suspect
from faultline.investigate import RUNS
from faultline.llm.client import LLMClient
from faultline.llm.fix_writer import new_fixed_values, not_one_select, write_fixes
from faultline.llm.formats import CallRecord, LLMResult
from faultline.load import ConnectorProblem, connector_of
from faultline.names import columns_of
from faultline.sandbox import SANDBOX_URL, SandboxError, open_sandbox, pipeline_with
from faultline.security.masking import mask

# COALESCE(x, TIME '10:30') AS name: the fixed value that a step uses when it finds nothing.
DEFAULT = re.compile(r"(?:SELECT|,)\s*COALESCE\(\s*[\w.]+\s*,\s*((?:TIME|DATE)?\s*'[^']*'|\d+(?:\.\d+)?)\s*\)\s+AS\s+(\w+)", re.IGNORECASE)
WRITTEN_BY = {"faultline": "Fixed rules", "ai": "AI", "person": "Engineer"}
OTHER_DEFAULTS = 2      # how many other values to try for each fixed value


class CannotFix(Exception):
    """There is nothing to draft or test. The message says why."""


class Test(BaseModel):
    passed: bool
    text: str
    records: int | None = None


class HealedCopy(BaseModel):
    """What the sandbox showed with a fix, next to today."""
    shown: str
    today: str
    repaired: int           # records that were wrong and are right with the fix
    stay_bad: int           # records that really were bad and stay bad
    still_wrong: int = 0    # records that a smaller mistake keeps wrong. This fix does not touch it
    example: Example | None = None


class Fix(BaseModel):
    fix_id: str
    title: str
    drafted_by: Literal["faultline", "ai", "person"]
    kind: Literal["sql", "setting"] = "sql"
    step: str               # the step, or the setting
    file: str
    patch: str
    patch_sha256: str
    before_sha256: str | None = None    # what ran when the fix was made. None in older packages
    after_sha256: str       # the SQL or the value as it must be after the patch, so the recovery check knows what ran
    changed_lines: int = 0
    before: str | None = None           # the whole SQL or setting before and after, to hand it over. None in older packages
    after: str | None = None
    healed: HealedCopy | None = None    # None when it could not be run
    would: str | None = None            # for a rejected fix: what it would hide or leave broken
    risks: list[str] = []
    value: float | None = None
    tests: dict[str, Test] = {}
    result: Literal["pass", "reject"] = "reject"
    evidence_id: str | None = None


class AIDrafts(BaseModel):
    """What the AI did for the fixes. Without it the other drafts are the same."""
    status: Literal["ok", "off", "unavailable"]
    reason: str | None = None
    drafts: int = 0
    asked_again: bool = False           # a failed draft and its reason went back once
    calls: list[CallRecord] = []


class Decision(BaseModel):
    decision: Literal["approve", "reject", "send_back"]
    name: str | None = None     # typed by the person, and not verified. Older packages have none
    package_version: int
    patch_sha256: str | None
    note: str | None
    at: datetime


class Recovery(BaseModel):
    result: Literal["waiting", "resolved", "partly", "not_recovered"]     # partly: the number is normal, but a smaller mistake is still there
    text: str
    checks: dict[str, Test] = {}
    evidence: list[Evidence] = []
    at: datetime | None = None          # None in older packages
    another_way: bool = False           # repaired, but not with the approved fix
    run_key: str | None = None          # the pipeline run that was judged


class Package(BaseModel):
    incident_id: str
    platform: str
    version: int = 1
    created_at: datetime
    status: Literal["no_fix", "awaiting_approval", "approved", "rejected", "sent_back", "verifying", "resolved", "partly", "not_recovered"]
    summary: str
    causes: list[str]
    severity: str | None = None         # None in older packages
    domains: list[str] = []             # which part of the platform failed
    root_cause: str | None = None       # do the causes work together, or each alone
    confidence: str | None = None
    impact: list[str] = []
    how_validated: list[str] = []       # what was done in the sandbox before anybody decides
    validate_after: list[str] = []      # what a person can look at once the fix runs
    causal_chain: list[dict]            # the claims of the verdict, each with its evidence IDs
    fixes: list[Fix]
    recommended: str | None = None      # a fix_id
    left: str | None = None             # what is still wrong after this fix, because a smaller mistake needs a repair of its own
    not_drafted: list[str] = []         # causes for which no patch makes sense, and why
    rollback: list[str] = []
    past_data: str = ""
    unknowns: list[str] = []
    evidence: list[Evidence] = []       # what was retrieved to test the fixes
    decisions: list[Decision] = []      # also those of earlier versions
    run_key: str | None = None          # the newest pipeline run when the fixes were tested
    recovery: Recovery | None = None
    ai: AIDrafts | None = None          # None in older packages

    def chosen(self) -> Fix | None:
        return next((fix for fix in self.fixes if fix.fix_id == self.recommended), None)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Draft:
    title: str
    by: str
    step: str
    after: str                  # the SQL, or the text of the setting's file
    risks: list[str]
    undoes: Suspect | None = None       # for a setting: the cause that this takes back
    setting: SettingFix | None = None


def make_patch(step: str, before: str, after: str, file: str | None = None) -> str:
    """A normal diff, which `git apply` understands."""
    file = file or f"models/{step}.sql"
    lines = difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"a/{file}", f"b/{file}")
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


class Bench:
    """The sandbox, loaded with the platform's inputs as they are now. Use it with `with`."""

    def __init__(self, connector, report: Investigation, sandbox_url: str, corrected: str | None = None):
        """`corrected`: the setting whose approved value is in use. That is a later change of the same setting, and it must not be taken back with the cause."""
        self.connector, self.sandbox_url, self.corrected, self.report = connector, sandbox_url, corrected, report
        self.folder = tempfile.TemporaryDirectory()
        self.log = EvidenceLog(Path(self.folder.name))      # goes on with the evidence numbers of the report
        self.log.run.evidence, self.known = list(report.evidence), len(report.evidence)
        self.metric, self.day = report.detection.metric, report.detection.day
        self.numbers = [detect(connector, self.log, name, report.detection.wrong_days, seen=FirstSeen.of(report)) for name in connector.watched_metrics(self.metric)]
        self.live = next(n for n in self.numbers if n.metric == self.metric)
        if self.live.day != self.day:
            raise CannotFix(f"The platform's newest day is now {day_text(self.live.day)}, and this incident is about {day_text(self.day)}")
        lineage = connector.lineage(all_versions=True)
        self.log.record(lineage)
        self.lineage = lineage.result
        self.order = steps_in_order(lineage.result, connector.metric_step(self.metric))
        self.tables = sorted({source for source, step in lineage.result if step in self.order} - set(self.order))
        suspects, self.undos = list_suspects(connector, self.log, self.metric, self.day, report.location, lineage.result, self.order,
                                              tuple(c.change_ref for c in report.sent_back.points_to) if report.sent_back else (), self.live)
        self.suspects = suspects
        self.causes = self.main = self.found(report.verdict.cause_ids)
        self.harm = [self.found(ids) for ids in report.replay.also_harm] if report.replay else []       # the smaller mistakes next to the causes
        self.code = connector.code_that_ran()
        self.others = [n for n in self.numbers if n is not self.live]

    def __enter__(self):
        self.sandbox = open_sandbox(self.connector, self.sandbox_url).__enter__()
        try:
            self.log.record(self.sandbox.load(self.connector, self.tables, compare_days(self.live) + [self.day]))
            for fact in self.sandbox.load_needed(self.undos.values()):
                self.log.record(fact)
            self.good = self.without(self.main, "Every cause undone: the comparison for every fix")
            self.right = self.without(self.main + [s for part in self.harm for s in part], "Every change that did harm undone") if self.harm else self.good
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.sandbox.__exit__()
        self.folder.cleanup()

    def found(self, ids: list[str]) -> list[Suspect]:
        """The same changes as in the report. They can have other suspect IDs now."""
        blamed = {s.change_ref for s in self.report.suspects if s.suspect_id in ids}
        now = [s for s in self.suspects if s.change_ref in blamed]
        if {s.change_ref for s in now} != blamed or any(s.suspect_id not in self.undos for s in now):
            raise CannotFix("The platform no longer has the changes that caused this incident")
        return now

    def without(self, changes: list[Suspect], purpose: str) -> dict:
        run = self.run(purpose, undone=[s.suspect_id for s in changes])
        if run["error"] or run["records"] is None:
            raise CannotFix(f"The sandbox cannot run the pipeline with the causes undone{': ' + run['error'] if run['error'] else ''}")
        return run

    def in_place(self, now: dict) -> list[list[Suspect]]:
        """The smaller mistakes that still do harm in this run. One that was repaired since changes nothing when it is undone."""
        return [part for part in self.harm if not same_records(now["records"], self.without(part, f"Without {' and '.join(s.change_ref for s in part)}")["records"])]

    def turn_to(self, part: list[Suspect]) -> None:
        """The causes are repaired, and now this smaller mistake is."""
        self.causes = part
        self.good = self.without(self.main + part, f"Without {' and '.join(s.change_ref for s in part)}: the comparison for every fix")

    def columns(self, step: str) -> dict[str, list[str]]:
        """The inputs of a step and their columns, read from the sandbox and not from the platform."""
        found = {}
        for table in sorted({source for source, to in self.lineage if to == step}):
            names = self.run(f"Which columns does {table} have?", undone=[s.suspect_id for s in self.causes],
                             ask="SELECT column_name::text, ordinal_position, %s FROM information_schema.columns "
                                 f"WHERE {columns_of(self.sandbox.places, table)} ORDER BY 2")
            found[table] = list(dict.fromkeys(row[0] for row in names["records"] or []))
        return found

    def run(self, purpose: str, undone: list[str] = (), change: dict[str, str] | None = None, ask: str | None = None) -> dict:
        """Run the pipeline once, with some changes undone, or with other SQL for a step."""
        steps, repairs = pipeline_with(self.order, self.code, self.undos, set(self.undos) - self.taken_back(undone))
        steps = [(step, (change or {}).get(step, text)) for step, text in steps]
        try:
            histories, records = self.sandbox.run(steps, repairs, {n.metric: self.connector.metric_sql(n.metric) for n in self.numbers},
                                                  ask or self.connector.record_results_sql(), self.day)
        except SandboxError as problem:
            return {"value": None, "shown": "missing", "is_bad": None, "error": mask(problem.error or str(problem)), "records": None, "histories": {},
                    "evidence_id": self.save(purpose, {"error": problem.error or str(problem)})}
        same_rule = Runner(None, [], self.live, self.log, ReplayOutcome(), self.others)
        values = {name: history.get(self.day) for name, history in histories.items()}
        return {"value": values[self.metric], "shown": self.write(values[self.metric]), "is_bad": same_rule.judge(histories), "error": None, "records": records,
                "histories": histories, "past_change": {n.metric: n.measure.past_change for n in self.numbers}, "evidence_id": self.save(purpose, {"values": values})}

    def taken_back(self, undone: list[str]) -> set[str]:
        found = {i for i in undone for i in with_later(self.suspects, [i])}
        return {s.suspect_id for s in self.suspects if s.suspect_id in found and (s.suspect_id in undone or self.corrected is None or s.target != self.corrected)}

    def write(self, value: float | None) -> str:
        return show(rounded(value, self.live.measure), self.live.measure)

    def save(self, purpose: str, result: dict) -> str:
        return self.log.record(Fact("sandbox", f"Run the pipeline. {purpose}", result))

    def new_evidence(self) -> list[Evidence]:
        return self.log.run.evidence[self.known:]


def results_of(run: dict) -> dict[str, str]:
    """What happened to each record. A run that lists a record twice is wrong, so it cannot be compared."""
    if run["records"] is None or len({row[0] for row in run["records"]}) != len(run["records"]):
        raise CannotFix("The records of this run cannot be compared")
    return {row[0]: row[2] for row in run["records"]}


def compare(run: dict, good: dict, words: dict, before: dict | None = None, all_right: dict | None = None, why: str = "") -> dict[str, Test]:
    """Four of the five tests in section 11.1. `good` is the same data without the causes, `before` is the broken run.

    all_right: the data without the smaller mistakes too. This fix does not have to repair those, but it must not hide that they are there."""
    if run["error"]:
        return {"recovered": Test(passed=False, text=f"The pipeline failed: {run['error']}")}
    now, right = results_of(run), results_of(good)
    broken = results_of(before) if before else {}
    values, right_values = values_of(run["records"]), values_of(good["records"])
    wrong = [r for r in right if right[r] != "bad" and now.get(r) != right[r] or now.get(r) == right[r] and not same_number(values.get(r), right_values.get(r))]
    hidden = [r for r in right if right[r] == "bad" and now.get(r) != "bad"]
    harmed = [r for r in wrong + hidden if broken.get(r) == right[r]] + sorted(set(now) - set(right))
    past = sorted(day for name, history in good["histories"].items() for day, value in history.items()
                  if day != max(history) and (day not in run["histories"][name] or abs(run["histories"][name][day] - value) > good["past_change"][name]))
    normal = {True: "is still wrong", False: "is normal again", None: "cannot be judged, because it is missing or another number is wrong"}
    left = len(all_wrong(run, all_right)) if all_right else 0
    word = words["records"]
    still = f"{how_many(len(wrong), word)} still {'has' if len(wrong) == 1 else 'have'} a wrong result"
    if left > len(wrong):
        still = f"{how_many(left, word)} still {'has' if left == 1 else 'have'} a wrong result because of {why}. This fix does not touch that"
    contained = f"{how_many(len(harmed), word, other=True)} changed" + (f", and the number of {len(set(past))} past days" if past else "")
    return {
        "recovered": Test(passed=run["is_bad"] is False, text=f"The number is {run.get('shown', run['value'])} and {normal[run['is_bad']]}"),
        "repaired": Test(passed=not wrong, records=len(wrong), text=still),
        "honest": Test(passed=not hidden, records=len(hidden), text=f"{how_many(len(hidden), word)} that really were {words['bad']} {'is' if len(hidden) == 1 else 'are'} hidden"),
        "contained": Test(passed=not harmed and not past, records=len(harmed), text=contained),
    }


def all_wrong(run: dict, right: dict) -> set[str]:
    """Every record that does not have the result that it has without any harmful change."""
    now, should, values, right_values = results_of(run), results_of(right), values_of(run["records"]), values_of(right["records"])
    return {r for r in {*now, *should} if now.get(r) != should.get(r) or not same_number(values.get(r), right_values.get(r))}


def named(changes: list[list[Suspect]]) -> str:
    return " and ".join(f"“{s.summary}”" for part in changes for s in part)


def setting_text(setting: SettingFix, value: str) -> str:
    """The file that shows one setting. The company's own system checks it before it changes anything."""
    return f"{value}\nvalid from {setting.since}\n"


def draft(bench: Bench, report: Investigation) -> tuple[list[Draft], list[str]]:
    """The drafts, and the causes for which there is no patch.

    Three kinds, all without knowing the incident: put the earlier SQL back, put the earlier value of a setting back, and change a
    fixed value in the SQL, as a hurried person would."""
    drafts, none = [], []
    for cause in bench.causes:
        undo = bench.undos[cause.suspect_id]
        if undo.setting:
            in_force = next(s for s in bench.suspects if not s.replaced_by and s.suspect_id in with_later(bench.suspects, [cause.suspect_id]))
            newest = bench.undos[in_force.suspect_id].setting or undo.setting
            setting = SettingFix(newest.file, newest.now, undo.setting.earlier, newest.since)
            drafts.append(Draft(f"Put back {setting.earlier}, the value from before {cause.change_ref}", "faultline", cause.target,
                                setting_text(setting, setting.earlier),
                                [f"What {cause.change_ref} ({cause.summary}) was meant to improve is lost"], cause, setting))
        elif undo.version is None:
            none.append(f"{cause.change_ref} ({cause.summary}): not a change of SQL or of a setting. Whether to take it back is the company's decision")
        else:
            drafts.append(Draft(f"Put back the SQL of {undo.name} from before {cause.change_ref}", "faultline", undo.name, undo.sql,
                                [f"What {cause.change_ref} ({cause.summary}) was meant to improve is lost"]))
    steps = list(dict.fromkeys([d.step for d in drafts if not d.setting] + [report.location.first_bad_step]))
    for step in [s for s in steps if s in bench.code]:
        for found in DEFAULT.finditer(bench.code[step]):
            old, column = found[1], found[2]
            used = bench.run(f"Which values does {step}.{column} have?", undone=[s.suspect_id for s in bench.causes],
                             ask=f"SELECT {column}::text, count(*), %s FROM {step} WHERE {column} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1")
            values = [row[0] for row in used["records"] or [] if not same_value(row[0], old)]
            for value in values[:OTHER_DEFAULTS]:
                new = re.sub(r"'[^']*'|\d+(?:\.\d+)?$", lambda _: f"'{value}'" if "'" in old else value, old)
                drafts.append(Draft(f"Use {value} instead of {old.strip()} when {column} is not found", "faultline", step, bench.code[step].replace(old, new),
                                    ["It treats every record without a value the same, also where the old value was right"]))
    return drafts, none


def ask_ai(bench: Bench, report: Investigation, llm: LLMClient, failed: list[dict]) -> tuple[list[Draft], LLMResult]:
    """Up to two drafts for the step that broke. With `failed`, the AI gets its own drafts back with the tests they did not pass."""
    undone = [(cause, bench.undos[cause.suspect_id]) for cause in bench.causes]
    code = next((undo for _, undo in undone if undo.version is not None), None)
    step = code.name if code else report.location.first_bad_step
    answer = write_fixes(llm, step, bench.code[step], code and code.sql, [f"{c.summary}. Undoing it: {undo.label}" for c, undo in undone],
                         bench.columns(step), failed)
    drafts = []
    for found in answer.output.drafts if answer.output else []:
        fixed = new_fixed_values(found.sql, bench.code[step], code.sql if code else "")
        drafts.append(Draft(mask(found.title.strip())[:120], "ai", step, found.sql.strip().rstrip(";").rstrip() + "\n",
                            ["Written by the AI. Read every line, because only the five tests were done"]
                            + ([f"It holds fixed values that were not in the SQL before: {', '.join(fixed)[:200]}"] if fixed else [])))
    return drafts, answer


def same_value(value: str, literal: str) -> bool:
    """10:30:00 and TIME '10:30' are the same."""
    text = literal.split("'")[1] if "'" in literal else literal
    return value == text or value == f"{text}:00"


def propose(connector, report: Investigation, sandbox_url: str = SANDBOX_URL, own: list[tuple[str, str]] = (),
            earlier: Package | None = None, llm: LLMClient | None = None) -> Package:
    """Draft and test. `own` holds (step, SQL) from a person, which must pass the same tests. So must every draft of the AI."""
    llm = llm or LLMClient.off()
    if not report.verdict or report.verdict.verdict != "PROVEN":
        raise CannotFix("Only a proven cause gets a fix, because otherwise we would be guessing")
    if report.detection.actual is None:
        raise CannotFix("Fixes for a failed job are not built. The report names the change to look at")
    words, newest = connector.record_words, connector.last_run()
    with Bench(connector, report, sandbox_url) as bench:
        if bench.good["is_bad"] is not False:
            raise CannotFix("The number is not normal any more with the causes undone, so there is nothing to compare a fix with")
        before = bench.run("As it is now, without a fix")
        remaining = bench.in_place(before) if bench.harm and before["records"] is not None else []
        second = before["is_bad"] is False and bool(remaining)      # the causes are repaired, and a smaller mistake is still there
        if before["is_bad"] is not True and not second or abs(before["value"] - bench.live.actual) > bench.live.measure.gap:
            raise CannotFix(f"The problem is not there any more: the platform shows {show(bench.live.actual, bench.live.measure)}")
        if second:
            bench.turn_to(remaining[0])
        later = remaining[1:] if second else remaining              # what this fix does not repair
        drafts, none = draft(bench, report)
        for step, sql in own:
            if step not in bench.code:
                raise CannotFix(f"The pipeline has no step called {step}")
            drafts.append(Draft(f"Your own SQL for {step}", "person", step, sql, ["Written by a person. Only the five tests were done"]))
        fixes, seen = [], set()

        def test_all(found: list[Draft]) -> list[dict]:
            """Test each draft. Returns those that did not pass, with the reason."""
            failed = []
            for item in found:
                setting = item.setting
                old = setting_text(setting, setting.now) if setting else bench.code[item.step]
                patch = make_patch(item.step, old, item.after, setting and setting.file)
                if not patch or patch in seen or mask(patch) != patch:
                    why = ("it changes nothing" if not patch else "the same as another draft" if patch in seen
                           else "the patch holds something that looks secret, so it is not saved")
                    none.append(f"{item.title}: {why}")
                    failed.append({"sql": item.after, "why": why})
                    continue
                seen.add(patch)
                fix = Fix(fix_id=f"FIX-{chr(65 + len(fixes))}", title=item.title, drafted_by=item.by, kind="setting" if setting else "sql", step=item.step,
                          file=setting.file if setting else f"models/{item.step}.sql", patch=patch, patch_sha256=sha(patch), before=old, after=item.after,
                          before_sha256=sha(setting.now if setting else bench.code[item.step]), after_sha256=sha(setting.earlier if setting else item.after), risks=item.risks,
                          changed_lines=sum(line[0] in "+-" for line in patch.splitlines()[2:]))
                fixes.append(test_fix(bench, fix, item, before, words, named(later)))
                if fix.result == "reject":
                    failed.append({"sql": item.after, "why": "; ".join(f"{name}: {test.text}" for name, test in fix.tests.items() if not test.passed)})
            return failed

        test_all(drafts)
        ai = draft_with_ai(bench, report, llm, connector, test_all)
        passed = [fix for fix in fixes if fix.result == "pass"]
        # The smallest change is the easiest to read and the least likely to do something else. A tie: fixed rules, then a person, then the AI.
        good = min(passed, key=lambda fix: (fix.changed_lines, ["faultline", "person", "ai"].index(fix.drafted_by)), default=None)
        names = [f"{s.change_ref} ({s.summary})" for s in bench.causes]
        n = len(all_wrong(bench.good, bench.right)) if later else 0
        left = f"{how_many(n, words['records'])} {'is' if n == 1 else 'are'} still wrong after this fix, because of {named(later)}. That needs a repair of its own. FAULTLINE can draft it as soon as this fix works" if later else None
        return Package(
            incident_id=report.incident_id, platform=connector.name, version=earlier.version + 1 if earlier else 1,
            created_at=datetime.now(timezone.utc), status="awaiting_approval" if good else "no_fix", causes=names,
            summary=f"{title_in(connector, bench.metric)} shows {bench.write(bench.live.actual)} for {day_text(bench.day)}. Without the causes it is {bench.good['shown']}",
            severity=report.detection.severity, domains=[d.name for d in report.domains], root_cause="The main cause is repaired. This smaller mistake was made at the same time, and records are still wrong because of it" if second else report.story and report.story.causes, left=left, confidence=report.verdict.confidence, impact=impact_lines(report, words),
            how_validated=how_validated(good, words) if good else [], validate_after=validate_after(good, bench, words) if good else [],
            causal_chain=[claim.model_dump() for claim in report.verdict.causal_chain], fixes=fixes,
            recommended=good and good.fix_id, not_drafted=none,
            rollback=[f"Give {good.step} its present value again" if good.kind == "setting" else
                      f"Take the patch back: git apply -R, or deploy the SQL of {good.step} that runs now again", "Run the pipeline again"] if good else [],
            past_data=past_data(report), decisions=earlier.decisions if earlier else [],
            unknowns=["The sandbox used copies of the days that the check needs, not the whole history",
                      "Nobody has checked whether another team depends on what is changed"], ai=ai, evidence=bench.new_evidence(), run_key=newest and newest.key)


def impact_lines(report: Investigation, words: dict) -> list[str]:
    impact = report.impact
    if not impact or not impact.available:
        return impact.reasons if impact else []
    names = {s.suspect_id: s.change_ref for s in report.suspects}
    lines = [f"{g.records} {words['records']} {g.label}" for g in impact.groups if g.records and g.name != "correct"] or [impact.summary or ""]
    if len(impact.causes + impact.also) > 1:
        lines += [f"{' and '.join(names[i] for i in cause.cause_ids)} alone: {cause.records} {words['records']} with a wrong result" for cause in impact.causes + impact.also]
    return lines + ([impact.past_summary] if impact.past_days else [])


def how_validated(fix: Fix, words: dict) -> list[str]:
    return [f"The whole pipeline ran again on a copy of the company's data with {fix.fix_id}. The real system was not touched",
            f"Every one of the {words['records']} was compared with the same data without the causes"] + [test.text for test in fix.tests.values()]


def validate_after(fix: Fix, bench: Bench, words: dict) -> list[str]:
    return [f"Run the pipeline. {title_in(bench.connector, bench.metric)} for {day_text(bench.day)} should then be {bench.write(fix.value)}",
            f"FAULTLINE sees the new run by itself, compares the {words['records']} again and shows Recovered or Not recovered",
            "If it says Not recovered, take the fix back"]


def draft_with_ai(bench: Bench, report: Investigation, llm: LLMClient, connector, test_all) -> AIDrafts:
    """The AI drafts, our code tests. A draft that fails goes back once, with its reasons."""
    if llm.model is None:
        return AIDrafts(status="off" if llm.is_off else "unavailable", reason=llm.why_off)
    if report.location.first_bad_step is None and all(bench.undos[cause.suspect_id].version is None for cause in bench.causes):
        return AIDrafts(status="unavailable", reason="no SQL was changed, and the first wrong step is not known")
    getattr(connector, "release", lambda: None)()       # or waiting for the AI would keep the pipeline waiting too
    drafts, answer = ask_ai(bench, report, llm, [])
    done = AIDrafts(status=answer.status, reason=answer.reason, drafts=len(drafts), calls=answer.calls)
    if failed := test_all(drafts):
        drafts, answer = ask_ai(bench, report, llm, failed)
        for item in drafts:
            item.title += " (second try)"
        test_all(drafts)
        done.asked_again, done.drafts, done.calls = True, done.drafts + len(drafts), done.calls + answer.calls
    return done


def test_fix(bench: Bench, fix: Fix, item: Draft, before: dict, words: dict, later: str = "") -> Fix:
    """All five tests must pass. They are the same for every fix, and never loosened."""
    if item.by == "ai" and (why := not_one_select(item.after)):
        fix.tests = {"recovered": Test(passed=False, text=f"It was not run, because {why}")}
        return fix
    if fix.kind == "sql" and bench.connector.uses_current_time(item.after):
        fix.tests = {"recovered": Test(passed=False, text="It uses the current time, so the sandbox cannot test it")}
        return fix
    run = (bench.run(f"With {fix.fix_id}: {fix.title}", undone=[item.undoes.suspect_id]) if item.undoes else
           bench.run(f"With {fix.fix_id}: {fix.title}", change={fix.step: item.after}))
    fix.value, fix.evidence_id = run["value"], run["evidence_id"]
    fix.tests = compare(run, bench.good, words, before, bench.right if later else None, later)
    again = bench.run(f"After {fix.fix_id} was taken back")
    fix.tests["reversible"] = Test(passed=again["value"] == before["value"], text=f"Without it the number is {again['shown']} again")
    fix.result = "pass" if len(fix.tests) == 5 and all(test.passed for test in fix.tests.values()) else "reject"
    fix.healed, fix.would = healed_copy(run, before, bench, words), None if fix.result == "pass" else what_it_would_do(fix.tests, words)
    return fix


def healed_copy(run: dict, before: dict, bench: Bench, words: dict) -> HealedCopy | None:
    if None in (run["records"], before["records"]):
        return None
    good = bench.good["records"]
    was, still = wrong_records(before["records"], good), wrong_records(run["records"], good) if len(run["records"]) == len(good) else None
    if still is None:
        return None
    now, right = results_of(run), results_of(bench.right)
    return HealedCopy(shown=run["shown"], today=before["shown"], repaired=len(was - still), stay_bad=sum(right[r] == "bad" == now.get(r) for r in right),
                      still_wrong=len(all_wrong(run, bench.right)) if bench.harm else len(still),
                      example=example_of(before["records"], run["records"], good, bench.live.measure))


def what_it_would_do(tests: dict[str, Test], words: dict) -> str:
    """One sentence for a person who asks why not this one."""
    failed = {name: test for name, test in tests.items() if not test.passed}
    if "honest" in failed:
        return f"It would hide {failed['honest'].records} {words['records']} that really were {words['bad']}"
    if "repaired" in failed:
        return f"It would leave {failed['repaired'].records} {words['records']} with a wrong result"
    if "contained" in failed and failed["contained"].records:
        return f"It would change {failed['contained'].records} other {words['records']}"
    return next(iter(failed.values())).text if failed else "Not every test could be run"


def past_data(report: Investigation) -> str:
    changed = report.impact.past_days if report.impact else []
    since = min([day.day for day in changed] + [report.detection.day])
    return f"Run the pipeline again for every day since {day_text(since)}. The fix corrects only the days that are built again"


def check_recovery(connector, report: Investigation, package: Package, sandbox_url: str = SANDBOX_URL) -> Recovery:
    """Read-only. Has a new pipeline run used exactly the approved SQL, and are the number and the records right again?"""
    newest, fix = connector.last_run(), package.chosen()
    if newest is None or not newest.finished or newest.key == package.run_key:
        return Recovery(result="waiting", text="Waiting for a pipeline run that uses the approved " + ("setting" if fix.kind == "setting" else "SQL"))
    if package.recovery and package.recovery.run_key == newest.key:
        return package.recovery             # this run was judged already
    used = connector.setting_now(fix.file) if fix.kind == "setting" else connector.code_that_ran().get(fix.step)
    if sha(used or "") != fix.after_sha256:
        what = f"{fix.step} does not have the approved value" if fix.kind == "setting" else f"the SQL of {fix.step} is not the approved one"
        changed_since = fix.before_sha256 is not None and sha(used or "") != fix.before_sha256
        return repaired_another_way(connector, report, sandbox_url, newest.key, what, changed_since)
    with Bench(connector, report, sandbox_url, corrected=fix.step if fix.kind == "setting" else None) as bench:
        run = bench.run("What runs now")
        checks = compare(run, bench.right, connector.record_words)
        live, wrong = bench.live.actual, [n.metric for n in bench.numbers if n.status != DetectionStatus.NORMAL]
        checks["recovered"] = Test(passed=not wrong, text=f"The platform shows {live}" + (f". Not normal: {', '.join(wrong)}" if wrong else ", which is normal"))
        measure = bench.live.measure
        unit = "points" if measure.kind == "percent" else measure.unit or ""
        gap = None if live is None or run["value"] is None else round(abs(live - run["value"]), bench.live.measure.digits)
        checks["matches_sandbox"] = Test(passed=gap is not None and gap <= bench.live.measure.gap, text=f"The platform and the sandbox differ by {gap} {unit}".rstrip())
        good, partly = all(check.passed for check in checks.values()), only_the_smaller(bench, run, checks)
        return Recovery(at=datetime.now(timezone.utc), run_key=newest.key, result="resolved" if good else "partly" if partly else "not_recovered", checks=checks, evidence=bench.new_evidence(),
                        text="The number and the records are right again" if good else partly or "Take the patch back and investigate again")


def only_the_smaller(bench: Bench, run: dict, checks: dict[str, Test]) -> str | None:
    """What to say when the number is normal and only the smaller mistakes are left. None when something else is wrong too."""
    if not bench.harm or run["records"] is None or not all(checks[name].passed for name in ("recovered", "matches_sandbox") if name in checks):
        return None
    wrong, parts = all_wrong(run, bench.right), bench.in_place(run)
    if not parts or not wrong <= all_wrong(bench.good, bench.right):
        return None
    many = f"{len(wrong)} {bench.connector.record_words['records']} are" if len(wrong) > 1 else f"1 of the {bench.connector.record_words['records']} is"
    return f"The number is normal again, but {many} still wrong because of {named(parts)}"


def repaired_another_way(connector, report: Investigation, sandbox_url: str, run_key: str, what: str, changed_since: bool) -> Recovery:
    """The approved fix does not run. Is the number right all the same? The approval says nothing about what runs now, so only the results count."""
    numbers = [detect(connector, EvidenceInMemory(report), name, report.detection.wrong_days, seen=FirstSeen.of(report)) for name in connector.watched_metrics(report.detection.metric)]
    main = next(n for n in numbers if n.metric == report.detection.metric)
    wrong = [n.metric for n in numbers if n.status != DetectionStatus.NORMAL]
    about = {"at": datetime.now(timezone.utc), "run_key": run_key, "another_way": True}
    if main.day != report.detection.day or (wrong and not changed_since):
        return Recovery(result="waiting", text=f"A new pipeline run has ended, but {what}")
    recovered = Test(passed=not wrong, text=f"The platform shows {show(main.actual, main.measure)}" + (f". Not normal: {', '.join(title_in(connector, name) for name in wrong)}" if wrong else ", which is normal"))
    if wrong:
        return Recovery(result="not_recovered", checks={"recovered": recovered}, **about, text=f"Something else was tried: {what}. The number is still wrong")
    first = f"It was repaired in another way than the approved one: {what}. The approval does not count for what runs now. "
    try:
        with Bench(connector, report, sandbox_url) as bench:
            if bench.good["is_bad"] is not False:
                raise CannotFix("the copy without the causes is not normal itself")
            run = bench.run("What runs now")
            checks = compare(run, bench.right, connector.record_words) | {"recovered": recovered}
            partly = only_the_smaller(bench, run, checks)
            evidence = bench.new_evidence()
    except (CannotFix, SandboxError) as problem:
        more = named_in(report)
        return Recovery(result="partly" if more else "resolved", checks={"recovered": recovered}, **about,
                        text=f"{first}The number is normal again. The {connector.record_words['records']} could not be compared ({problem}), so only the number was checked" + (f". Records may still be wrong because of {more}" if more else ""))
    good = all(check.passed for check in checks.values())
    return Recovery(result="resolved" if good else "partly" if partly else "not_recovered", checks=checks, evidence=evidence, **about,
                    text=first + ("The number and the records are right again" if good else partly or "The number looks normal, but the records are not right"))


def named_in(report: Investigation) -> str:
    """The smaller mistakes of a report, without asking the platform."""
    harm = [i for part in report.replay.also_harm for i in part] if report.replay else []
    return " and ".join(f"“{s.summary}”" for s in report.suspects if s.suspect_id in harm)


class EvidenceInMemory:
    """Look at a number again without writing a report."""

    def __init__(self, report: Investigation):
        self.count, self.trace = len(report.evidence), self

    def record(self, fact) -> str:
        self.count += 1
        return f"EV-{self.count:04d}"

    def rule(self, *_, **__) -> None:
        pass


def new_round_since(package: Package, report: dict) -> bool:
    """Was the incident investigated again after the last decision? Then a rejected fix does not stand in the way of a new one."""
    asked = report.get("sent_back")
    return bool(asked and package.decisions) and datetime.fromisoformat(asked["at"]) > package.decisions[-1].at


class Packages:
    """One file for each incident, next to the reports."""

    def __init__(self, runs: Path):
        self.folder = runs / "packages"

    def read(self, incident_id: str) -> Package | None:
        path = self.folder / f"{incident_id}.json"
        with FILE_LOCK:
            return Package.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None

    def status(self, incident_id: str) -> str | None:
        package = self.read(incident_id)
        return package and package.status

    def waiting(self) -> list[str]:
        """Incidents with a decision that are not over, newest first. "Not recovered" and "partly" are not final: the next run can be right."""
        found = sorted((path.stem for path in self.folder.glob("INC-*.json")), reverse=True)
        return [incident_id for incident_id in found if self.status(incident_id) in ("approved", "verifying", "partly", "not_recovered")]

    def save(self, package: Package) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with FILE_LOCK:
            (self.folder / f"{package.incident_id}.json").write_text(package.model_dump_json(indent=2), encoding="utf-8")


def as_markdown(package: Package) -> str:
    """The same package for a person. Text from the platform is escaped, so it cannot change the page."""
    clean = lambda text: re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", str(text)).replace("\n", " ")
    chosen = package.chosen()
    lines = [f"# Fix for {package.incident_id}, version {package.version}", "", f"Status: {package.status}. {clean(package.summary)}", "",
             "FAULTLINE has changed nothing. A person decides, and a person applies the patch.", "", "## Cause: PROVEN", ""]
    lines += [f"- {clean(cause)}" for cause in package.causes]
    lines += ["", clean(package.root_cause)] if package.root_cause else []
    lines += ["", f"Severity: {clean(package.severity)}"] if package.severity else []
    lines += ["", f"What failed: {clean(', '.join(package.domains))}"] if package.domains else []
    lines += ["", "## Confidence", "", f"{package.confidence}. Replay broke the number with the cause and repaired it without the cause."] if package.confidence else []
    lines += ["", "## Still wrong after this fix", "", f"{clean(package.left)}."] if package.left else []
    lines += ["", "## Impact", ""] + [f"- {clean(line)}" for line in package.impact] if package.impact else []
    lines += ["", "## Recommended change", "", f"{chosen.fix_id}: {clean(chosen.title)}"] if chosen else []
    lines += ["", "## Evidence", ""]
    lines += [f"- {clean(claim['text'])} ({', '.join(claim['evidence_ids'])})" for claim in package.causal_chain]
    lines += ["", "## Fixes that were tested", "", "| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for fix in package.fixes:
        failed = "; ".join(f"{name}: {test.text}" for name, test in fix.tests.items() if not test.passed)
        lines.append(f"| {fix.fix_id} {clean(fix.title)} | {WRITTEN_BY[fix.drafted_by]} | {fix.changed_lines} | {fix.value} | {'RECOMMENDED' if fix is chosen else fix.result} | {clean(failed) or 'none'} | {fix.evidence_id} |")
    if chosen:
        lines += ["", f"## Patch of {chosen.fix_id}", "", f"SHA-256: `{chosen.patch_sha256}`", "", "````diff", chosen.patch.rstrip("\n"), "````"]
    if package.decisions:
        lines += ["", "## Decisions", "", "Names are typed by the person who decides. FAULTLINE does not verify them.", ""]
        lines += [f"- Version {d.package_version}: {d.decision.replace('_', ' ')} by {clean(d.name or 'nobody named')}, {d.at:%Y-%m-%d %H:%M} UTC" + (f'. "{clean(d.note)}"' if d.note else "")
                  for d in package.decisions]
    for title, items in (("Risks", chosen.risks if chosen else []), ("How it was validated", package.how_validated),
                         ("How to validate it after applying", package.validate_after), ("How to take it back", package.rollback), ("Past data", [package.past_data]),
                         ("No patch for", package.not_drafted), ("Unknown", package.unknowns)):
        lines += ["", f"## {title}", ""] + [f"- {clean(item)}" for item in items] if items else []
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft and test fixes for a proven incident")
    parser.add_argument("incident_id")
    parser.add_argument("--try", dest="own", action="append", default=[], metavar="STEP=FILE", help="test your own SQL for a step")
    args = parser.parse_args()
    path = RUNS / f"{args.incident_id}.json"
    if not re.fullmatch(r"INC-\d{4,9}", args.incident_id) or not path.exists():
        sys.exit("No such incident in runs/")
    report, packages = Investigation.model_validate_json(path.read_text(encoding="utf-8")), Packages(RUNS)
    if report.platform == "files":
        sys.exit("This incident came from files, so there is no system on which a fix could be tested")
    load_env()
    own = [(step, Path(file).read_text(encoding="utf-8")) for step, _, file in (text.partition("=") for text in args.own)]
    try:
        with connector_of(report)() as connector:
            package = propose(connector, report, own=own, earlier=packages.read(args.incident_id), llm=LLMClient.from_env())
    except (ConnectorProblem, CannotFix, PlatformError, SandboxError) as error:
        sys.exit(str(error))
    packages.save(package)
    print(as_markdown(package))
    print(f"Saved to runs/packages/{package.incident_id}.json")


if __name__ == "__main__":
    main()
