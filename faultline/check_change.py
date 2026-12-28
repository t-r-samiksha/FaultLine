"""Check a change before it goes live. A person gives the new SQL of one step, and FAULTLINE runs it on today's data and on every saved incident.

faultline check-change STEP FILE.sql

It compares record by record. Fixed rules choose the answer, and it never says "safe": it knows only today's data and past incidents.
Nothing is changed in the company's system."""
import argparse
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from faultline.connectors.base import PlatformError
from faultline.copies import NoCopy
from faultline.engine.detect import compare_days, detect
from faultline.engine.evidence import EvidenceLog
from faultline.engine.locate import steps_in_order
from faultline.engine.measure import day_text, show
from faultline.engine.story import names_of, title_of
from faultline.formats import Measure, Names
from faultline.investigate import RUNS
from faultline.llm.fix_writer import not_one_select
from faultline.memory import Memories, Memory, Place, Result, Saved, different, moved_numbers, same
from faultline.sandbox import SANDBOX_URL, SandboxError, open_sandbox

MAX_SQL = 100_000
EXAMPLES = 3
REPEATS = 0.1       # an incident is back when at least this share of its wrong records gets the same wrong result again


class CannotCheck(Exception):
    """The change cannot be checked at all. The message says why."""


class Changed(BaseModel):
    """One record as an example. Its ID was replaced, so it is not shown."""
    priority: str | None
    before: str
    after: str


class Part(BaseModel):
    """What the new SQL does on one copy: today's data, or one saved incident."""
    incident_id: str | None = None      # None: today's data
    title: str
    result: Literal["same", "changes", "brings_back", "already", "not_tested", "failed"]
    text: str
    records: int = 0                    # records with another result
    of: int = 0
    repeats: int = 0                    # of the incident's wrong records, how many are wrong in the same way again
    number_before: str | None = None
    number_after: str | None = None
    examples: list[Changed] = []


class Answer(BaseModel):
    step: str
    step_title: str
    result: Literal["no_known_problem", "changes", "brings_back", "does_not_run"]
    headline: str
    text: str
    same_sql: bool
    parts: list[Part]
    at: datetime


class Checker:
    def __init__(self, connector, runs: Path, step: str, sql: str, sandbox_url: str):
        self.connector, self.runs, self.step, self.sql, self.sandbox_url = connector, runs, step, sql.strip().rstrip(";").rstrip() + "\n", sandbox_url
        self.names: Names = names_of(connector)
        metric = connector.main_metric
        self.metric, self.lineage = metric, connector.lineage().result
        self.order, self.code = steps_in_order(self.lineage, connector.metric_step(metric)), connector.code_that_ran()
        self.order = [name for name in self.order if name in self.code]
        if step not in self.order:
            raise CannotCheck(f"There is no step {step} that feeds {title_of(metric, self.names)}. The steps are: {', '.join(self.order)}")
        if len(sql) > MAX_SQL:
            raise CannotCheck(f"The SQL is longer than {MAX_SQL:,} characters")
        if why := not_one_select(sql):
            raise CannotCheck(f"The SQL of a step must be one SELECT, but {why}")
        if connector.uses_current_time(sql):
            raise CannotCheck("It uses the current time, so the same data can give another result tomorrow. The sandbox cannot test that")
        self.measures: dict[str, Measure] = {}

    def check(self) -> Answer:
        parts, memories = [self.today()], Memories(self.runs)
        for memory in memories.all():
            if memory.active and memory.usable and memory.platform == self.connector.name:
                parts.append(self.incident(memory))
                memories.used(memory.incident_id)
        return self.answer(parts)

    # --- On today's data ---

    def today(self) -> Part:
        with tempfile.TemporaryDirectory() as folder:
            log = EvidenceLog(Path(folder))         # detection writes its evidence somewhere. Nobody needs it here
            numbers = [detect(self.connector, log, name) for name in self.connector.watched_metrics(self.metric)]
        live = next(n for n in numbers if n.metric == self.metric)
        self.measures = {n.metric: n.measure for n in numbers}
        tables = sorted({source for source, step in self.lineage if step in self.order} - set(self.order))
        title = f"Today's data, {day_text(live.day)}"
        with Place(self.connector, open_sandbox(self.connector, self.sandbox_url), tables, compare_days(live) + [live.day], {}, self.order, self.code,
                   {name: self.connector.metric_sql(name) for name in self.measures}, self.connector.record_results_sql(), live.day) as place:
            now, new = place.run(set()), place.run(set(), {self.step: self.sql})
        if new.error:
            return Part(title=title, result="failed", text=self.stopped(new))
        if now.error:
            return Part(title=title, result="not_tested", text=f"There is nothing to compare with, because the pipeline also stops with today's SQL. With the new SQL it runs, and {self.numbers(new)}")
        return self.compared(Part(title=title, result="same", text=""), now, new, "today", {name: measure.gap for name, measure in self.measures.items()})

    def stopped(self, run: Result) -> str:
        where = "" if run.step == self.step else f"The step after it, “{title_of(run.step, self.names)}”, cannot use its result. " if run.step else ""
        return f"{where}The database says: {run.error}"

    def numbers(self, run: Result) -> str:
        return f"{title_of(self.metric, self.names)} is {self.value(run)}"

    def value(self, run: Result, name: str | None = None) -> str:
        name = name or self.metric
        value, measure = run.numbers.get(name), self.measures.get(name) or Measure()
        return "missing" if value is None else show(round(value, measure.digits), measure)

    def compared(self, part: Part, before: Result, after: Result, than: str, gaps: dict) -> Part:
        """Fill in what is different between two runs that both ended."""
        other = different(before, after)
        moved, days = moved_numbers(before, after, gaps), sorted({day for name, history in before.past.items() for day, value in history.items()
                                                                  if name in after.past and (day not in after.past[name] or abs(after.past[name][day] - value) > gaps.get(name, 0))})
        part.records, part.of, part.examples = len(other), len(before.records or {}), self.examples(before, after, other)
        name = moved[0] if moved and self.metric not in moved else self.metric
        part.number_before, part.number_after = self.value(before, name), self.value(after, name)
        if not other and not moved and not days:
            part.text = f"Every one of the {part.of:,} {self.names.records} has the same result as {than}" if before.records else "The number is the same. The single records could not be compared"
            return part
        part.result, said = "changes", []
        if other:
            said.append(f"{len(other):,} of {part.of:,} {self.names.records} {'gets' if len(other) == 1 else 'get'} another result than {than}")
        if moved:
            said.append(f"{title_of(name, self.names)} goes from {part.number_before} to {part.number_after}" + ("" if other else f", although no single one of the {self.names.records} changes"))
        if days:
            said.append(f"The number of {len(days)} earlier {'day' if len(days) == 1 else 'days'} changes too")
        part.text = ". ".join(said)
        return part

    def examples(self, before: Result, after: Result, records: list[str]) -> list[Changed]:
        """The rarest priority first, because people ask about those."""
        if not records:
            return []
        rare = Counter(rows[0][0] for rows in before.records.values())
        first = lambda record: (before.records.get(record) or after.records[record])[0][0]      # noqa: E731
        chosen = sorted(records, key=lambda record: (rare[first(record)], record))[:EXAMPLES]
        return [Changed(priority=first(record), before=self.in_words(before.records.get(record)), after=self.in_words(after.records.get(record))) for record in chosen]

    def in_words(self, rows: list | None) -> str:
        if not rows:
            return "not in the result"
        measure, word = self.measures.get(self.metric) or Measure(), {"good": self.names.good, "bad": self.names.bad}.get(rows[0][1], rows[0][1])
        value = "" if rows[0][2] is None else f", {show(round(rows[0][2], measure.digits), measure)}"
        return f"{word}{value}" + (f", counted {len(rows)} times" if len(rows) > 1 else "")

    # --- On one saved incident ---

    def incident(self, memory: Memory) -> Part:
        part = Part(incident_id=memory.incident_id, title=memory.title, result="not_tested", text="")
        try:
            saved = Saved(self.runs, memory)
            with Place.of_copy(saved.copy, self.sandbox_url) as place:
                return self.judge(part, saved, place)
        except (NoCopy, SandboxError, OSError, ValueError, KeyError) as problem:
            part.text = f"It could not be tested: {problem if isinstance(problem, (NoCopy, SandboxError)) else type(problem).__name__}"
            return part

    def judge(self, part: Part, saved: Saved, place: Place) -> Part:
        """First with the other steps as they were on that day. If that cannot run, with the other steps of today."""
        pipeline, new = None, None
        if self.step in place.order:
            new = place.run(saved.on, {self.step: self.sql})
        if new is None or new.error and not same(new, saved.broken, saved.gaps):
            pipeline = [(name, self.code[name]) for name in self.order]
            newer = place.run(saved.on, {self.step: self.sql}, pipeline)
            if newer.error:
                part.text = f"It could not be tested, because the new SQL does not fit the data of that day. {self.stopped(new or newer)}"
                return part
            new = newer
        if same(new, saved.right, saved.gaps):
            part.of = len(saved.right.records or {})
            part.result, part.text = "same", "Every result is right, as after the repair"
            return part
        repeats, back = self.is_back(new, saved)
        now = place.run(saved.on, {self.step: self.code[self.step]}, pipeline)
        already = same(now, new, saved.gaps)
        if new.error:
            part.text = self.stopped(new)
        else:
            self.compared(part, saved.right, new, "after the repair", saved.gaps)
        part.repeats = repeats
        if back:
            part.result = "brings_back"
            if repeats:
                part.text = f"{repeats:,} of the {saved.memory.wrong:,} {self.names.records} that were wrong in this incident are wrong in the same way again. {part.text}"
            part.text += ". Today's SQL does the same" if already else ""
        elif already:
            part.result = "already"
            part.text = f"This change is not the reason: today's SQL gives the same. {part.text}. If the rule was changed on purpose, retire this test"
        return part

    @staticmethod
    def is_back(new: Result, saved: Saved) -> tuple[int, bool]:
        """How many wrong records are wrong in the same way again, and whether that is the incident. Without single records, the number decides."""
        if new.error or saved.broken.error:
            return 0, same(new, saved.broken, saved.gaps)
        wrong = different(saved.broken, saved.right)
        if not wrong:
            moved = moved_numbers(saved.broken, saved.right, saved.gaps)
            return 0, bool(moved) and not set(moved) & set(moved_numbers(new, saved.broken, saved.gaps))
        still = set(different(new, saved.broken))
        repeats = sum(record not in still for record in wrong)
        return repeats, repeats >= max(1, REPEATS * len(wrong))

    # --- The answer ---

    def answer(self, parts: list[Part]) -> Answer:
        today, incidents = parts[0], parts[1:]
        back = [part for part in incidents if part.result == "brings_back"]
        changed = [part for part in parts if part.result == "changes"]
        untested = [part for part in parts if part.result == "not_tested"]
        tested = len([part for part in incidents if part.result != "not_tested"])
        known = f"FAULTLINE knows only today's data and {tested} past {'incident' if tested == 1 else 'incidents'}"
        if today.result == "not_tested":
            known = f"Today's data could not be compared. FAULTLINE knows only {tested} past {'incident' if tested == 1 else 'incidents'}"
        if skipped := len([part for part in untested if part.incident_id]):
            known += f". {skipped} more could not be tested"
        if back:
            result, headline = "brings_back", f"This brings back {' and '.join(part.incident_id for part in back)}"
            text = {"same": "On today's data nothing changes", "changes": f"On today's data, {today.text}"}.get(today.result, f"On today's data it was not possible to compare: {today.text}")
            text += ". On the data of the incident, the old mistake is there again"
        elif today.result == "failed":
            result, headline, text = "does_not_run", "The new SQL does not run", today.text
        elif changed:
            result, headline, text = "changes", "This changes results", changed[0].text if changed[0] is today else f"Not on today's data, but on {changed[0].incident_id}: {changed[0].text}"
        else:
            result, headline, text = "no_known_problem", "No known problem found", known
        return Answer(step=self.step, step_title=title_of(self.step, self.names), result=result, headline=headline, text=text, parts=parts,
                      same_sql=self.sql.strip() == self.code[self.step].strip().rstrip(";").rstrip(), at=datetime.now(timezone.utc))


def check_change(connector, runs: Path, step: str, sql: str, sandbox_url: str = SANDBOX_URL) -> Answer:
    return Checker(connector, runs, step, sql, sandbox_url).check()


def as_text(answer: Answer) -> str:
    lines = [answer.headline, answer.text, ""]
    for part in answer.parts:
        lines.append(f"{part.incident_id or 'Today'}  {part.title}\n    {part.result.replace('_', ' ')}: {part.text}")
        lines += [f"    example{f' ({e.priority})' if e.priority else ''}: {e.before} -> {e.after}" for e in part.examples]
    return "\n".join(lines)


def main() -> None:
    from faultline.load import ConnectorProblem, load_connector
    parser = argparse.ArgumentParser(description="Run the new SQL of a step on today's data and on every saved incident. Ends with 0 only when no known problem was found")
    parser.add_argument("step")
    parser.add_argument("file", type=Path, help="a file with the new SQL")
    parser.add_argument("--connector", help="module:Class. Default: FAULTLINE_CONNECTOR")
    args = parser.parse_args()
    try:
        with load_connector(args.connector)() as connector:
            answer = check_change(connector, RUNS, args.step, args.file.read_text(encoding="utf-8"))
    except (ConnectorProblem, CannotCheck, PlatformError, SandboxError, OSError) as error:
        sys.exit(str(error))
    print(as_text(answer))
    sys.exit({"no_known_problem": 0, "changes": 2, "brings_back": 3, "does_not_run": 4}[answer.result])


if __name__ == "__main__":
    main()
