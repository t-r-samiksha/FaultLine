"""The agent's notebook: the whole investigation in simple sentences.

Every line is made from one real step of the trace and names it. Nothing is added that the trace or the report does not hold.
Each line says who did it: the code or the AI. It works in the middle of an investigation, and with the AI off."""
import re
from typing import Literal

from pydantic import BaseModel

from faultline.engine.measure import day_text, show
from faultline.engine.story import no_number, title_of
from faultline.formats import Investigation, Measure, Names

READS = {"job_history": "the job runs of the last seven days", "older_changes": "the older changes", "records_due": "how many {records} were due",
         "records_due_a_week_before": "how many {records} were due a week earlier", "affected_groups": "which groups of {records} are affected",
         "system_inventory": "the list of the company's systems", "test_noted_change": "the older change that a team note points to", "test_older_changes": "all older changes together"}


class Line(BaseModel):
    step_id: int                        # the step in the trace
    by: Literal["AI", "code"]
    kind: Literal["noticed", "suspects", "tested", "wrong", "next", "stopped", "wrote"]
    text: str
    evidence_ids: list[str] = []


class Notebook:
    def __init__(self, run: Investigation, steps: list[dict]):
        self.run, self.steps, self.lines = run, steps, []
        self.names = run.names or Names(records="records", good="good", bad="bad", titles={})
        self.numbers = {n.metric: n for n in [run.detection, *run.watched] if n}
        self.changes = {s.suspect_id: s for s in run.suspects}
        self.first_wrong = self.unknown = None      # the first wrong step, and what was open in the round before

    def title(self, name: str) -> str:
        return title_of(name, self.names)

    def change(self, suspect_id: str) -> str:
        found = self.changes.get(suspect_id)
        return f"“{found.summary}”" if found else suspect_id

    def all_of(self, ids: list[str]) -> str:
        words = [self.change(i) for i in ids]
        return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}" if words else "none of the changes"

    def value(self, value, metric: str | None = None) -> str:
        found = self.numbers.get(metric) if metric else self.run.detection
        return "no number" if value is None else show(value, found.measure if found else Measure())

    def add(self, step: dict, text: str | None, kind: str, by: str = "code", evidence_ids=None) -> None:
        if text:
            text = self.in_words(text).rstrip(". ")     # the page adds the full stop
            self.lines.append(Line(step_id=step["step_id"], by=by, kind=kind, text=text[0].upper() + text[1:], evidence_ids=step.get("saved_as") or [] if evidence_ids is None else evidence_ids))

    def in_words(self, text: str) -> str:
        """Names instead of codes: the summary of a change, and the plain name of a step or a number."""
        text = re.sub(r"\bSUS-\d+\b", lambda found: self.change(found[0]), text)
        return re.sub(r"\b\w+_\w+\b", lambda found: f"“{self.names.titles[found[0]]}”" if found[0] in self.names.titles else found[0], text)

    def write(self) -> list[Line]:
        for step in self.steps:
            tell = getattr(self, f"on_{step['kind']}_{step['name'].replace(': ', '_')}", None)
            if tell:
                tell(step, step["detail"])
        return self.lines

    # --- What it noticed ---

    def on_rule_compare_with_past(self, step, d):
        words = {"incident": "That is far outside of what is normal", "normal": "That is normal", "uncertain": "It cannot be said yet whether that is normal"}
        usual = f". On the same weekday it is normally {self.value(d.get('expected'), d['metric'])}" if d.get("expected") is not None else ""
        self.add(step, f"{self.title(d['metric'])} is {self.value(d['actual'], d['metric'])}{usual}. {words.get(d['result'], '')}".rstrip(". "), "noticed", evidence_ids=self.evidence_of(d["metric"]))

    def on_rule_missing_number(self, step, d):
        self.add(step, f"{no_number(self.title(d['metric']))} for {self.day(d['day'])}. A missing number is a problem of its own", "noticed", evidence_ids=self.evidence_of(d["metric"]))

    def day(self, text: str) -> str:
        found = next((n for n in self.numbers.values() if n.day.isoformat() == str(text)), None)
        return day_text(found.day) if found else str(text)

    def evidence_of(self, metric: str) -> list[str]:
        found = self.numbers.get(metric)
        return found.evidence_ids if found else []

    def on_state_investigating(self, step, d):
        found = self.run.detection
        if d.get("step") == "locate" and found and found.job_error:
            self.add(step, f"the step “{self.title(found.job_error.job)}” stopped: {found.job_error.text}", "noticed", evidence_ids=[found.jobs_evidence] if found.jobs_evidence else [])
        if d.get("step") in ("replay", "checks") and self.changes and not any(line.kind == "suspects" for line in self.lines):
            self.add(step, self.suspects_found(), "suspects", evidence_ids=sorted({i for s in self.changes.values() for i in s.evidence_ids[:1]}))
        if d.get("step") == "checks" and self.run.replay and not self.run.replay.ran and self.run.replay.missing:
            self.add(step, f"running the pipeline again was not possible. {self.run.replay.missing[0]}. So it looked for other signs", "next", evidence_ids=[])

    def suspects_found(self) -> str:
        """From the steps so far, because the report changes later, when the replays have named the cause."""
        gone = [s["detail"]["suspect_id"] for s in self.steps if s["name"] == "drop_suspect" and s["detail"].get("result")]
        left = [i for i in self.changes if i not in gone]
        many = f"{len(self.changes)} changes were" if len(self.changes) != 1 else "one change was"
        away = f". {'One' if len(gone) == 1 else len(gone)} of them cannot have done it and {'was' if len(gone) == 1 else 'were'} put aside" if gone else ""
        return f"{many} made in the time before{away}. " + ("None is left" if not left else f"{'This one stays' if len(left) == 1 else 'These stay'} suspicious: {self.all_of(left)}" if len(left) <= 4 else f"{len(left)} stay suspicious")

    def on_rule_check_step(self, step, d):
        name, ids = self.title(d["step"]), next((s.evidence_ids for s in self.run.location.steps if s.name == d["step"]), []) if self.run.location else []
        if d["ok"] is True:
            self.add(step, f"the step “{name}” looks normal", "noticed", evidence_ids=ids)
        elif d["ok"] is False and self.first_wrong is None:
            self.first_wrong = name
            self.add(step, f"the step “{name}” is the first that looks wrong: {d['finding']}", "noticed", evidence_ids=ids)
        elif d["ok"] is False:
            self.add(step, f"the step “{name}” comes later and looks wrong too", "noticed", evidence_ids=ids)

    def on_rule_find_shared_value(self, step, d):
        shared = self.run.location.shared_by_affected if self.run.location else []
        if shared:
            self.add(step, f"the wrong {self.names.records} have something in common: {' and '.join(f'{self.title(s.field)} {s.value}' for s in shared)}", "noticed", evidence_ids=shared[0].evidence_ids)

    def on_rule_seen_before(self, step, d):
        same = ([f"the first wrong step is the same, “{self.title(d['step'])}”"] if d["step"] else []) + (["the same group of " + self.names.records + " is wrong"] if d["groups"] else []) \
            + (["the same kind of change was made"] if d["suspect_ids"] else [])
        self.add(step, f"this looks like {d['incident_id']}: {' and '.join(same)}. That is only a hint" + (", so that kind of change is tested first" if d["suspect_ids"] else ""), "suspects")

    # --- What the AI suspects ---

    def on_rule_first_suspicion_asked(self, step, d):
        self.add(step, "before the first test, the AI was asked which change it suspects most. The tests do not wait for its answer", "next")

    def on_rule_first_suspicion(self, step, d):
        if d.get("answered"):
            guess = self.run.first_suspicion
            self.add(step, f"my first suspicion, before any test, was {self.change(d['suspect_id'])}. {d['reason']}", "suspects", by="AI", evidence_ids=guess.evidence_ids if guess else [])
        else:
            self.add(step, f"there is no first suspicion of the AI: {d.get('why')}", "next")

    def on_llm_call_extract_changes(self, step, d):
        if d.get("outcome") == "ok" and (part := self.run.assistant):
            follow = [lead for lead in part.leads if lead.status == "confirmed"]
            self.add(step, f"I read the team's notes. {len(part.leads) or 'None'} of them {'speaks' if len(part.leads) == 1 else 'speak'} of a change" + (f". The code found {len(follow)} of these in the company's records" if part.leads else ""), "suspects", by="AI", evidence_ids=part.evidence_ids[:1])

    # --- What it tested ---

    def on_tool_call_sandbox_load(self, step, d):
        rows = sum(t.get("rows") or 0 for t in d.get("tables") or [])
        self.add(step, f"copied {rows:,} rows to a private sandbox, to run the pipeline there again", "next")

    def on_tool_call_replay_run(self, step, d):
        on = d.get("changes_on") or []
        undone = next((e.result.get("undone") for e in self.run.evidence if e.evidence_id in (step.get("saved_as") or []) and isinstance(e.result, dict)), None) or []
        how = ("with every change in place" if not undone else "without any of the changes" if not on else
               f"with only {self.all_of(on)} in place" if len(on) <= len(undone) else f"without {self.all_of(undone)}")
        if d.get("error"):
            result = f"stopped, as in the company: {d['error']}" if d["is_bad"] else f"did not work: {d['error']}"
        else:
            result = f"gave {self.value(d['value'])}, which " + {True: "is still wrong" if undone else "is wrong", False: "is normal", None: "cannot be judged"}[d["is_bad"]]
        self.add(step, f"ran the pipeline {how}. It {result}", "tested")

    def on_rule_sandbox_matches_live(self, step, d):
        if step["step_id"] == next((s["step_id"] for s in self.steps if s["name"] == "sandbox_matches_live"), None):
            self.add(step, "the sandbox shows the same as the company, so its results can be trusted" if d["result"] else "the sandbox does not show the same as the company, so its results are not trusted", "tested" if d["result"] else "wrong")

    def on_rule_confirm_causes(self, step, d):
        ids = d["cause_ids"]
        if step["step_id"] != max(s["step_id"] for s in self.steps if s["name"] == "confirm_causes"):
            return                              # it searched again later, so this result did not last
        if ids and (d["confirmed_both_ways"] or d["confirmed_separately"]):
            each = "Each of them breaks the number alone, and only undoing all of them repairs it" if d["confirmed_separately"] else "Undoing it repairs the number, and putting it back breaks it again" if len(ids) == 1 else "Undoing them repairs the number, and putting them back breaks it again"
            self.add(step, f"it is {self.all_of(ids)}. {each}", "tested", evidence_ids=[r.evidence_id for r in self.run.replay.runs[:2]] if self.run.replay else [])
        elif not ids and self.run.replay and self.run.replay.still_bad_with_all_undone:
            self.add(step, "none of these changes explains it: the number stays wrong without all of them. So the first idea was wrong", "wrong", evidence_ids=[])

    def on_rule_check_timing(self, step, d):
        self.sign(step, d)
    on_rule_check_audit = on_rule_check_comparison = on_rule_check_timing

    def sign(self, step, d):
        if d["result"] == "unknown":
            return
        ids = next((c.evidence_ids for c in self.run.checks if c.suspect_id == d["suspect_id"] and c.text == d["text"]), [])
        self.add(step, f"{'a sign for' if d['result'] == 'supports' else 'a sign against'} {self.change(d['suspect_id'])}: {d['text']}", "tested" if d["result"] == "supports" else "wrong", evidence_ids=ids)

    # --- What it did next, and why it stopped ---

    def on_rule_next_check(self, step, d):
        made = next((r for r in self.run.rounds if r.number == d["number"]), None)
        what = READS.get(d["check_id"], d["check_id"].replace("_", " ")).format(records=self.names.records)
        ai, unknown = d["chosen_by"] == "ai", ""
        if made and made.unknown != self.unknown:
            self.unknown, unknown = made.unknown, f"still open: {made.unknown}. "
        self.add(step, unknown + (f"I chose to look at {what}. {made.why if made else ''}" if ai else f"The next check in the fixed order was {what}"), "next", by="AI" if ai else "code", evidence_ids=[])
        came = f"{made.rows} {'row' if made.rows == 1 else 'rows'} came back" if made and d["check_id"] in READS and not d["check_id"].startswith("test_") else d["came_back"]
        self.add(step, f"{came}. {d['changed']}", "tested", evidence_ids=made.evidence_ids if made else [])

    def on_rule_decide_verdict(self, step, d):
        verdict = self.run.verdict
        reason = {"PROVEN": "the cause is proven", "SUPPORTED": "several signs point to the same change, but it could not be proven by running the pipeline",
                  "NOT_CAUSED_BY_KNOWN_CHANGE": "no known change caused it" + (f": {d['finding']}" if d.get("finding") else ""),
                  "INSUFFICIENT_EVIDENCE": "the evidence does not settle it, and guessing would be worse"}[d["result"]]
        gap = f". What is missing: {verdict.missing[0]}" if d["result"] == "INSUFFICIENT_EVIDENCE" and verdict and verdict.missing else ""
        self.add(step, f"stopped here, because {reason}{gap}", "stopped", evidence_ids=[])

    def was_it_right(self, step) -> None:
        guess, verdict = self.run.first_suspicion, self.run.verdict
        if guess is None or verdict is None:
            return
        if verdict.verdict != "PROVEN":
            text, kind = "nothing was proven, so nobody can say whether the AI's first suspicion was right", "stopped"
        elif guess.suspect_id in verdict.cause_ids:
            also = [i for i in verdict.cause_ids if i != guess.suspect_id]
            text, kind = "the AI's first suspicion was right" + (f", but not complete: {self.all_of(also)} {'belongs' if len(also) == 1 else 'belong'} to it too" if also else ""), "tested"
        else:
            text, kind = f"the AI's first suspicion was wrong. It was not {self.change(guess.suspect_id)} but {self.all_of(verdict.cause_ids)}", "wrong"
        self.add(step, text, kind, evidence_ids=[])

    def on_llm_call_write_report(self, step, d):
        if d.get("outcome") == "ok":
            self.add(step, "I put the finished result into plain words. I cannot change it", "wrote", by="AI")

    def on_state_verdict_ready(self, step, d):
        self.was_it_right(step)

    def on_state_failed(self, step, d):
        self.add(step, f"the investigation stopped because of an error: {d.get('error')}", "stopped")

    def on_state_closed_false_alarm(self, step, d):
        self.add(step, "nothing is wrong, so there was nothing to investigate", "stopped")


def notebook(report: dict, steps: list[dict]) -> list[Line]:
    """report is what is saved so far. steps are those of the trace so far."""
    return Notebook(Investigation.model_validate(report), steps).write()
