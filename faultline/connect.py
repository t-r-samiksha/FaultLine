"""Check a real connection to a platform, and say which verdicts are possible with what was found.

faultline check [--connector company_connector:Connector]

It only reads. Every line comes from a real question to the platform or the sandbox. The login comes from .env, never from a page.
"""
import argparse
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

import psycopg
from pydantic import BaseModel

from faultline.connectors.base import Fact, NotAvailable, PlatformError, PlatformUnavailable
from faultline.connectors.storage import Storage
from faultline.engine.detect import MIN_PAST_VALUES, rounded, same_weekdays
from faultline.engine.locate import steps_in_order
from faultline.engine.measure import day_text, measure_of, show as write
from faultline.engine.newest import Runs, usual
from faultline.engine.story import title_in
from faultline.env import load_env
from faultline.hints import HINTS, Hint
from faultline.load import ConnectorProblem, load_connector
from faultline.sandbox import SANDBOX_URL, Sandbox, SandboxError, open_sandbox
from faultline.security.masking import mask

DAYS = 57                       # enough for eight earlier values of the same weekday
LOOK_BACK = timedelta(days=30)
KINDS = {"code": "SQL", "config": "settings"}


class Item(BaseModel):
    name: str
    state: Literal["ready", "missing", "not possible"]
    text: str
    hint: Hint | None = None    # only when it is not ready


class System(BaseModel):
    """One connector that exists, used now or not."""
    name: str
    kind: str                   # the product it reads
    state: Literal["connected", "not connected", "cannot be read"]
    text: str
    tested: str                 # what we tested it against
    best: str                   # the best verdict it can lead to


class Connection(BaseModel):
    platform: str
    platform_title: str
    items: list[Item] = []
    best: list[str] = []        # the best verdict that is possible, for each kind of change
    can_start: bool = False
    systems: list[System] = []


class Missing(Exception):
    """The platform does not have this. It can be added later."""


class NotPossible(Exception):
    """FAULTLINE will not work like this."""


def check_connection(connector, url: str | None = None, sandbox_url: str = SANDBOX_URL) -> Connection:
    """connector is a class. Every question gets its own connection, so one that fails cannot spoil the next."""
    found, facts = Connection(platform=connector.name, platform_title=connector.title, systems=all_systems(connector)), {}
    broken: list[str] = []

    def ask(name: str, question) -> bool:
        hint = HINTS.get(name)
        try:
            with connector(url) as platform:
                state, text = "ready", question(platform)
        except (Missing, NotAvailable) as problem:
            state, text = "missing", str(problem)
        except (NotPossible, PlatformError, SandboxError) as problem:
            state, text = "not possible", str(problem)
            hint = HINTS["The address"] if isinstance(problem, PlatformUnavailable) else hint
        except psycopg.Error as error:
            state, text = "missing", f"The platform answered: {error.diag.message_primary or type(error).__name__}"
        except Exception as error:      # another database has errors of its own. After a part that cannot be read, they only follow from it
            if not broken:
                raise
            state, text = "missing", f"The platform answered: {str(error).splitlines()[0]}"
        found.items.append(Item(name=name, state=state, text=text, hint=None if state == "ready" else hint))
        return state == "ready"

    if not ask("Read-only login", only_reads):
        found.best = ["None. FAULTLINE does not start without a login that can read and cannot write"]
        return found
    with connector(url) as platform:
        broken = getattr(platform, "broken_parts", list)()
    if broken:                      # said first, because every answer below depends on them
        found.items.append(Item(name="The parts of the connector", state="missing", text=". ".join(broken), hint=HINTS["The parts of the connector"]))
    number = ask("The number", lambda p: the_number(p, facts))
    if number:
        ask("Days without a number", lambda p: no_day_left_out(p, facts))
    ask("The number as first published", first_published)
    runs = ask("Pipeline runs", lambda p: pipeline_runs(p, facts))
    steps = ask("Steps and what they read", steps_and_inputs)
    kept = [kind for kind in KINDS if ask(f"Earlier versions of {KINDS[kind]}", lambda p, kind=kind: earlier_versions(p, kind))]
    log = ask("Change log", lambda p: change_log(p, facts))
    ask("Team notes", lambda p: team_notes(p, facts))
    sandbox = ask("Sandbox", lambda p: separate_sandbox(p, sandbox_url))
    found.can_start = number and steps
    sandbox = ask("Test run in the sandbox", lambda p: test_run(p, facts, sandbox_url)) and sandbox
    found.best = best_verdicts(found.can_start, sandbox, kept, runs and log)
    return found


def all_systems(watched) -> list[System]:
    """The connector that is used now, and the other systems that it can read. One without an address is simply not connected, which is no problem."""
    say = lambda name, otherwise: getattr(watched, name, otherwise)      # noqa: E731
    found = [System(name=say("role", "Main database"), kind=say("kind", "Not named"), state="connected", tested=say("tested", "Not named"),
                    best=say("can_prove", "See the list above"), text="FAULTLINE watches it now. The check above shows each part")]
    for system in (*getattr(watched, "other_systems", ()), Storage):
        state, text = "not connected", f"To use it: put {system.address} in .env"
        if address := os.getenv(system.address):
            try:
                opened = system(address) if system is Storage else system(address, lambda record: record)
                try:
                    state, text = "connected", opened.about()
                finally:
                    opened.close()
            except PlatformError as problem:
                state, text = "cannot be read", str(problem)
        found.append(System(name=system.title, kind=system.kind, state=state, text=text, tested=system.tested, best=system.can_prove))
    found.append(System(name="Incident files", kind="Folder or ZIP", state="connected", text="Always ready, on the page Open files", tested="A real export of a broken run, two logs, and a messy folder",
                        best="PROVEN when the files hold the SQL and the input tables"))
    return found


# The questions. Each returns what it found, or raises Missing or NotPossible.

def gone(fact: Fact) -> bool:
    """The connector says so in the request when a table does not exist. The first question of a fact is the one we ask about."""
    return fact.why_empty() is not None


def count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def only_reads(platform) -> str:
    """The connector has already tried one harmless write, and would not have opened if it was allowed."""
    writable = getattr(platform, "writable_tables", list)()
    if writable:
        raise NotPossible(f"This login can write to {', '.join(writable[:5])}. FAULTLINE needs a read-only login")
    return "It can read. A write was tried and refused, and it has no right to write to any table"


def newest_day(facts: dict) -> date:
    if "day" not in facts:
        raise Missing("Without a number we do not know which days to look at")
    return facts["day"]


def window(facts: dict) -> tuple[datetime, datetime]:
    start = datetime.combine(newest_day(facts), time(), timezone.utc)
    return start - LOOK_BACK, start + timedelta(days=2)


def the_number(platform, facts: dict) -> str:
    fact = platform.metric_history(platform.main_metric, DAYS)
    values = {date.fromisoformat(row["day"]): row["value"] for row in fact.result}
    if not values:
        raise Missing(f"No values of {title_in(platform, platform.main_metric)}")
    facts["day"], facts["values"] = max(values), values
    day = facts["day"]
    past = sum(values.get(d) is not None for d in same_weekdays(day))
    if past < MIN_PAST_VALUES:
        raise Missing(f"{title_in(platform, platform.main_metric)} has only {count(past, 'earlier value')} for the same weekday. {MIN_PAST_VALUES} are needed")
    return f"{title_in(platform, platform.main_metric)}, {count(len(values), 'day')} up to {day_text(day)}, now {'no value' if values[day] is None else in_words(platform, platform.main_metric, values[day])}"


def in_words(platform, metric: str, value: float) -> str:
    measure = measure_of(platform, metric, value)
    return write(rounded(value, measure), measure)


def no_day_left_out(platform, facts: dict) -> str:
    """A connector that leaves out a day without a number makes the day before look like the newest one."""
    newest, values = newest_day(facts), facts["values"]
    history = {day: value for day, value in values.items() if value is not None}
    ask_for = "Its metric_history must give such a day with the value null, and not leave it out"
    runs = Runs(platform)
    found = runs.judge(platform.main_metric, history, newest)
    if found.day not in values:
        raise Missing(f"The newest pipeline run failed, and the connector left out {day_text(found.day)}, which has no number. {ask_for}")
    gaps = [day for n in range(1, (newest - min(values)).days) if (day := min(values) + timedelta(days=n)) not in values and usual(day, history)]
    if gaps:
        raise Missing(f"The connector left out {count(len(gaps), 'day')}, the newest is {day_text(gaps[-1])}. {ask_for}")
    if found.may_miss:
        raise Missing(f"The newest number is for {day_text(newest)}, but the pipeline also ran on {day_text(runs.newest.at.date())}. If {day_text(found.may_miss)} should have a number by now, the connector left it out. {ask_for}")
    return "Every day has a row, also a day without a number"


def first_published(platform) -> str:
    ask = getattr(platform, "published_history", None)
    fact = ask(platform.main_metric, DAYS) if ask else None
    if fact is None or not fact.result:
        raise Missing("Not kept. A change that also rewrites past days can then look normal")
    return f"Kept for {count(len(fact.result), 'day')}"


def pipeline_runs(platform, facts: dict) -> str:
    fact = platform.job_runs(*window(facts))
    if not fact.result:
        raise Missing("No record of the runs, so a failed job cannot be explained")
    jobs = {row["job"] for row in fact.result}
    every = getattr(platform, "run_every", None)
    late = f". It warns when none has started for {count(round((every + platform.run_grace).total_seconds() / 3600), 'hour')}" if every else ""
    return f"{count(len(fact.result), 'run')} of {count(len(jobs), 'step')} in the last 30 days. The watcher sees a new run by itself{late}"


def steps_and_inputs(platform) -> str:
    pairs = platform.lineage().result
    order = steps_in_order(pairs, platform.metric_step(platform.main_metric))
    inputs = {source for source, step in pairs if step in order} - set(order)
    if not order or not inputs:
        raise Missing("The steps that make the number were not found")
    return f"{' > '.join(order)}. They read {count(len(inputs), 'source table')}"


def earlier_versions(platform, kind: str) -> str:
    ask = getattr(platform, "kept_versions", None)
    row = next((r for r in ask().result if r["kind"] == kind), None) if ask else None
    if row is None:
        raise Missing(f"Not kept, so a change of {KINDS[kind]} cannot be undone in the sandbox")
    if row["versions"] <= row["things"]:
        return f"There is only one version of each {'step' if kind == 'code' else 'setting'}. Either nothing has changed yet, or the earlier ones are gone. Then a change cannot be undone"
    return f"Kept. {count(row['versions'], 'version')} of {count(row['things'], 'step' if kind == 'code' else 'setting')} so far"


def change_log(platform, facts: dict) -> str:
    fact = platform.changes(*window(facts))
    if gone(fact):
        raise Missing("Not found. Only changes that the platform's own tables show can be named")
    logged = sum(bool(row["logged"]) for row in fact.result)
    more = len(fact.result) - logged
    unknown = sorted({row["own_layer"] for row in fact.result if row.get("own_layer")})
    note = f". The guide has no layer {', '.join(unknown[:5])}, so such a change counts as able to alter anything" if unknown else ""
    return f"{count(logged, 'change')} in the last 30 days" + (f", and {more} that nobody logged" if more else "") + note


def team_notes(platform, facts: dict) -> str:
    ask = getattr(platform, "notes", None)
    fact = ask(*window(facts)) if ask else None
    if fact is None or gone(fact):
        raise Missing("None that we can read. This changes no verdict")
    return f"{count(len(fact.result), 'note')} in the last 30 days. They are treated as data, never as orders"


def separate_sandbox(platform, sandbox_url: str) -> str:
    """A copy to break things in. It must be another server, and its login must have no way out of it."""
    with Sandbox(sandbox_url) as sandbox:
        ask = lambda query: sandbox.conn.execute(query).fetchone()[0]      # noqa: E731
        here = str(ask("SELECT pg_postmaster_start_time()"))
        if here == getattr(platform, "server_started", lambda: None)():
            raise NotPossible("The sandbox is on the platform's own server. It must be a separate one")
        if ask("SELECT rolsuper OR pg_has_role(rolname, 'pg_execute_server_program', 'USAGE') FROM pg_roles WHERE rolname = current_user"):
            raise NotPossible("The sandbox login has too many rights: it could run programs and leave the sandbox")
        ways_out = ask("SELECT count(*) FROM pg_extension WHERE extname IN ('dblink', 'postgres_fdw')")
        for name in ("dblink", "postgres_fdw"):
            try:
                with sandbox.conn.transaction(force_rollback=True):
                    sandbox.conn.execute(f"CREATE EXTENSION {name}")
                ways_out += 1
            except psycopg.Error:
                continue                    # refused, or not installed
        if ways_out:
            raise NotPossible("The sandbox login could open a connection to another database")
    return "Reached. It is a separate server, and its login cannot open a connection to another database"


def test_run(platform, facts: dict, sandbox_url: str) -> str:
    """Run the SQL that the pipeline used last, once, on copies. If the sandbox cannot repeat the platform's own number, it can prove nothing."""
    day = max((day for day, value in facts.get("values", {}).items() if value is not None), default=None)
    if day is None:
        raise Missing("Not done, because there is no number to compare with")
    pairs, code = platform.lineage().result, platform.code_that_ran()
    order = steps_in_order(pairs, platform.metric_step(platform.main_metric))
    if clock := [step for step in order if step in code and platform.uses_current_time(code[step])]:
        raise Missing(f"Not done, because the current time is used by {', '.join(clock)}. Such SQL gives another answer on another day")
    if not (steps := [(step, code[step]) for step in order if step in code]):
        raise Missing("Not done, because the SQL that ran is not known")
    metrics = platform.watched_metrics(platform.main_metric)
    with open_sandbox(platform, sandbox_url) as sandbox:
        sandbox.load(platform, sorted({source for source, step in pairs if step in order} - set(order)), same_weekdays(day) + [day])
        sandbox.load_needed([])
        try:
            histories, records = sandbox.run(steps, [], {name: platform.metric_sql(name) for name in metrics}, platform.record_results_sql(), day)
        except SandboxError as problem:
            raise Missing(f"The sandbox could not run the pipeline. {problem.step or 'A question about the result'} stopped with: {mask(problem.error or str(problem))[:300]}") from None
    for name in metrics:
        shown = {row["day"]: row["value"] for row in platform.metric_history(name, DAYS).result}.get(day.isoformat())
        here = histories[name].get(day)
        if shown is not None and (here is None or abs(here - shown) > measure_of(platform, name, shown).gap):
            raise Missing(f"The sandbox gives {'no value' if here is None else in_words(platform, name, here)} for {title_in(platform, name)} on {day_text(day)}, but the platform shows {in_words(platform, name, shown)}, so a replay could not be trusted")
    if not records:
        raise Missing("The numbers are the same, but record_results_sql could not be read in the sandbox, so no fix could be tested")
    return f"The SQL that ran last was run on copies. {', '.join(title_in(platform, name) for name in metrics)} on {day_text(day)}: the same as on the platform"


def best_verdicts(can_start: bool, sandbox: bool, kept: list[str], can_compare: bool) -> list[str]:
    if not can_start:
        return ["INSUFFICIENT_EVIDENCE, until the number and its steps can be read"]
    proven = " and ".join(KINDS[kind] for kind in kept) if sandbox else ""
    best = [f"PROVEN for changes of {proven}"] if proven else []
    weaker = "permissions and servers" if proven else "any change"
    best.append(f"SUPPORTED at best for {weaker}" if can_compare else f"INSUFFICIENT_EVIDENCE for {weaker}")
    return best


def show(found: Connection) -> None:
    print(f"\nConnection to {found.platform_title}\n")
    for item in found.items:
        print(f"  {item.state.upper():<13} {item.name}: {item.text}")
        if item.hint:
            print(f"{'':<16}Good for: {item.hint.good_for}\n{'':<16}Write:    {item.hint.write}\n{'':<16}Example:  {item.hint.example}")
    print("\n  Best verdict that is possible")
    for text in found.best:
        print(f"    {text}")
    print("\n  Every connector")
    for system in found.systems:
        print(f"  {system.state.upper():<15} {system.name} ({system.kind}): {system.text}\n{'':<18}Tested with: {system.tested}. Best: {system.best}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the connection to a platform")
    parser.add_argument("--connector", metavar="MODULE:CLASS", help="the company's connector, instead of the setting FAULTLINE_CONNECTOR")
    args = parser.parse_args()
    load_env()
    try:
        found = check_connection(load_connector(args.connector))
    except ConnectorProblem as problem:
        sys.exit(str(problem))
    show(found)
    sys.exit(0 if found.can_start else 1)


if __name__ == "__main__":
    main()
