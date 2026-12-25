"""Open an incident that somebody gave us as files.

python -m faultline.open_files incident_files/complete.zip                  say what each file is, and investigate when the layout is the standard one
python -m faultline.open_files storage:complete                              the same, from the connected file storage
python -m faultline.open_files incident_files/messy                         other names: writes a suggestion for a person to check
python -m faultline.open_files incident_files/messy --plan plan.json --name "Asha"      investigate with the checked plan

The files are only read. A plan says which file is what. In the standard layout our rules write it. Otherwise rules and the AI suggest it, and
nothing is investigated before a person has confirmed it.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from pydantic import ValidationError

from faultline.connectors.base import PlatformError, PlatformUnavailable
from faultline.connectors.bundle import Bundle
from faultline.connectors.files import (LAYERS, NAME, NEEDED, OPTIONAL, About, BadFiles, FileRole, FilesConnector, FoundInLog, Plan, guess_layer,
                                        guess_target, moment)
from faultline.connectors.storage import Storage
from faultline.env import load_env
from faultline.investigate import RUNS, investigate, show
from faultline.llm.client import LLMClient
from faultline.llm.file_reader import changes_in_logs, guess_files

STANDARD = {"metric.csv": "metric", "runs.csv": "runs", "changes.csv": "changes", "records.csv": "records", "steps.csv": "steps",
            "settings.csv": "settings", "notes.csv": "notes"}
OUTSIDE = {"incident.json", "README.md", "README.txt", "tables/types.json"}       # these are not data
# Other names that people use for our columns. Only a suggestion: a person confirms it.
ALSO_CALLED = {
    "day": "date dt report_date business_date datum", "value": "pct percent rate number score", "metric": "kpi measure_name", "first": "first_published first_value", "job": "task model pipeline_step process",
    "status": "state outcome", "started_at": "start began start_time started begin", "finished_at": "end ended end_time finished stop", "version": "build ver revision",
    "message": "log error error_message msg", "account": "user login", "ref": "id change_id ticket change ref_no", "layer": "kind type category area", "target": "object component what touches",
    "summary": "description title details note", "before_ref": "before old old_value was from_value", "after_ref": "after new new_value became to_value",
    "effective_at": "when time at changed_at deployed_at date_time timestamp ts went_live", "record": "record_id tracking parcel order", "result": "outcome status ok on_time", "priority": "tier class",
    "step": "job model stage", "measure": "check name", "at": "time ts timestamp when written_at", "text": "note message comment", "author": "who by user"}
# What each kind of table holds, for the AI.
MEANING = {
    "metric": "the number for each day. day: the date. value: the number",
    "runs": "when each job of the pipeline ran and how it ended. job: its name. status: how it ended. started_at: when it began",
    "changes": "a list of things that people changed, did or deployed. summary: what was done, in words. effective_at: when. target: the table or system. "
               "before_ref, after_ref: the old and new value. ref: the number of the ticket",
    "records": "one row for each record, such as an order. day: its date. record: its number. result: good, bad or missing",
    "steps": "checks of each pipeline step for each day. measure: the name of the check",
    "settings": "where each changed setting is stored: the table, the column and the row",
    "notes": "messages that people wrote. at: when. text: the message"}
A_CHANGE = re.compile(r"\b(?:changed|updated|deployed|released|rolled out|revoked|granted|removed|renamed|lowered|raised|moved|migrated|switched|set to|now uses|may no longer)\b", re.IGNORECASE)
MOST_FOUND = 40


def storage() -> Storage | None:
    """The connected file storage, or None when there is none."""
    url = os.getenv(Storage.address)
    return Storage(url) if url else None


def from_storage(name: str) -> Bundle:
    connected = storage()
    if connected is None:
        raise PlatformUnavailable("No file storage is connected. Set CONNECT_STORAGE")
    try:
        return connected.open(name)
    finally:
        connected.close()


def make_plan(bundle: Bundle, llm: LLMClient | None = None) -> tuple[Plan, list[str], list[str]]:
    """The plan, the files that are not in the standard layout, and what the AI did."""
    plan, unknown, said = Plan(about=about_of(bundle)), [], []
    for file in sorted(bundle.files):
        parts = file.split("/")
        if file in OUTSIDE:
            continue
        if file in STANDARD and has_columns(bundle, file, STANDARD[file], {}):
            plan.files.append(FileRole(file=file, role=STANDARD[file]))
        elif len(parts) == 3 and parts[0] == "sql" and file.endswith(".sql"):
            plan.files.append(FileRole(file=file, role="sql", name=parts[1], version=parts[2][:-4]))
        elif len(parts) == 2 and parts[0] == "tables" and re.fullmatch(NAME, parts[1].rpartition(".")[0]):
            plan.files.append(FileRole(file=file, role="table", name=parts[1].rpartition(".")[0]))
        elif parts[0] == "logs" or file.endswith(".log"):
            plan.files.append(FileRole(file=file, role="log"))
        else:
            unknown.append(file)
    if unknown:
        guessed = {file: guess_by_rules(bundle, file) for file in unknown}
        left = {file: look(bundle, file) for file, guess in guessed.items() if guess.role == "ignore" and bundle.table(file)}
        if left and llm and llm.model:
            answer = guess_files(llm, left, "\n".join(f"- {role}: {MEANING[role]}. Must have: {', '.join(NEEDED[role])}. May have: {', '.join(OPTIONAL[role]) or 'nothing more'}" for role in NEEDED))
            said.append(f"The AI looked at {len(left)} files that our rules did not recognise: {answer.reason or 'answered'}")
            for guess in answer.output.files if answer.output else []:
                columns = {pair.ours: pair.theirs for pair in guess.columns}
                if guess.file in left and guess.role in NEEDED and has_columns(bundle, guess.file, guess.role, columns):
                    guessed[guess.file] = FileRole(file=guess.file, role=guess.role, columns={k: v for k, v in columns.items() if k in NEEDED[guess.role] + OPTIONAL[guess.role]})
        plan.files += guessed.values()
    for item in plan.files:         # a file that names its number, when incident.json does not
        if item.role == "metric" and plan.about.metric == About().metric and (column := item.columns.get("metric", "metric")) in bundle.table(item.file).columns:
            name = re.sub(r"\W+", "_", (bundle.table(item.file).rows or [{}])[-1].get(column) or "")
            if re.fullmatch(NAME, name):
                plan.about.metric = name
    plan.found, more = read_logs(bundle, plan, llm)
    return plan, unknown, said + more


def about_of(bundle: Bundle) -> About:
    if "incident.json" not in bundle.files:
        return About(title=re.sub(r"[_-]+", " ", bundle.name)[:80] or "Files")
    try:
        return About.model_validate_json(bundle.text("incident.json"))
    except ValidationError as error:
        first = error.errors()[0]
        raise BadFiles(f"incident.json: {'.'.join(map(str, first['loc'])) or 'the file'} is wrong ({first['msg'][:100]})") from None


def has_columns(bundle: Bundle, file: str, role: str, columns: dict[str, str]) -> bool:
    table = bundle.table(file)
    return table is not None and all(columns.get(name, name) in table.columns for name in NEEDED[role]) and set(columns.values()) <= set(table.columns)


def look(bundle: Bundle, file: str) -> str:
    """The columns and the first two rows, for the AI and for the person who confirms."""
    table = bundle.table(file)
    if table is None:
        return "\n".join(bundle.text(file).splitlines()[:5])[:600]
    return f"columns: {', '.join(table.columns)}\n" + "\n".join(json.dumps(row, ensure_ascii=False)[:300] for row in table.rows[:2])


def guess_by_rules(bundle: Bundle, file: str) -> FileRole:
    """The kind of table whose columns fit best. Without a table: SQL, or a log when its lines have times."""
    text = bundle.text(file)
    if file.lower().endswith(".sql"):
        found = re.fullmatch(r"(.*?)[_.-]?(v?\d+|old|new|before|after)?", Path(file).stem, re.IGNORECASE)
        return FileRole(file=file, role="sql", name=re.sub(r"\W", "_", found[1]), version={"old": "1", "before": "1", "new": "2", "after": "2"}.get((found[2] or "1").lower(), found[2] or "1"))
    table = bundle.table(file)
    if table is None:
        lines = [line for line in text.splitlines() if line.strip()]
        timed = sum(moment(line, None) is not None for line in lines)
        return FileRole(file=file, role="log" if lines and timed >= len(lines) / 2 else "ignore")
    simple = {re.sub(r"\W+", "_", column.lower()).strip("_"): column for column in table.columns}
    best, score = FileRole(file=file, role="ignore"), 0
    for role in NEEDED:
        columns = {}
        for ours in NEEDED[role] + OPTIONAL[role]:
            theirs = next((simple[name] for name in [ours, *ALSO_CALLED.get(ours, "").split()] if name in simple and simple[name] not in columns.values()), None)
            if theirs:
                columns[ours] = theirs
        points = len(columns) + (2 if role in file.lower() else 0)
        if all(name in columns for name in NEEDED[role]) and points > score:
            best, score = FileRole(file=file, role=role, columns={k: v for k, v in columns.items() if k != v}), points
    return best


def read_logs(bundle: Bundle, plan: Plan, llm: LLMClient | None) -> tuple[list[FoundInLog], list[str]]:
    """The changes that logs describe. Each must be one whole line of the file, with its own time. The time is read by our code, not by the AI."""
    zone, known = FilesConnector(bundle, Plan(about=plan.about)).zone, {item.name for item in plan.files if item.name}
    found, rest, said = {}, {}, []
    for item in plan.files:
        if item.role != "log":
            continue
        for number, line in enumerate(bundle.text(item.file).splitlines(), 1):
            at = moment(line, zone)
            if at and A_CHANGE.search(line) and not re.search(r"\b(?:ERROR|FATAL|FAILED|CRITICAL)\b", line):
                found[item.file, number] = FoundInLog(file=item.file, line=number, quote=line.strip()[:300], layer=guess_layer(line), target=guess_target(line, known), at=at, found_by="rules")
            elif line.strip():
                rest.setdefault(item.file, []).append(line)
    if rest and llm and llm.model:
        answer = changes_in_logs(llm, {file: "\n".join(lines) for file, lines in rest.items()})
        used = 0
        for change in answer.output.changes if answer.output else []:
            place = find_line(bundle.text(change.file), change.quote) if change.file in rest else None
            at = place and moment(place[1], zone)
            if at and (change.file, place[0]) not in found and change.layer.lower() in LAYERS.values() and change.target and change.target in place[1]:
                found[change.file, place[0]] = FoundInLog(file=change.file, line=place[0], quote=place[1].strip()[:300], layer=change.layer.lower(), target=change.target[:100], at=at, found_by="ai")
                used += 1
        named = len(answer.output.changes) if answer.output else 0
        said.append(f"The AI read the logs: {answer.reason or f'{named} changes named, {used} kept, because our code found the exact line and its time'}")
    return [found[key] for key in sorted(found)][:MOST_FOUND], said


def find_line(text: str, quote: str) -> tuple[int, str] | None:
    """The one line that holds this quote, word for word. Spaces may differ."""
    wanted = " ".join(quote.split())
    hits = [(number, line) for number, line in enumerate(text.splitlines(), 1) if len(wanted) >= 15 and wanted in " ".join(line.split())]
    return hits[0] if len(hits) == 1 else None


def confirmed(bundle: Bundle, plan: Plan, name: str) -> Plan:
    """What a person confirmed, checked again by our code. The AI's finds in logs are read again from the files, never taken from outside."""
    for item in plan.files:         # "" is a column that the person said is not in the file
        item.columns = {ours: theirs for ours, theirs in item.columns.items() if theirs}
    found, _ = read_logs(bundle, plan, None)
    lines = {(item.file, item.line) for item in found}
    logs = {item.file for item in plan.files if item.role == "log"}
    for item in plan.found:
        place = find_line(bundle.text(item.file), item.quote) if item.file in logs else None
        at = place and moment(place[1], FilesConnector(bundle, Plan(about=plan.about)).zone)
        if at and (item.file, place[0]) not in lines and item.layer in LAYERS.values() and item.target in place[1]:
            found.append(item.model_copy(update={"line": place[0], "quote": place[1].strip()[:300], "at": at}))
    return plan.model_copy(update={"confirmed_by": name, "found": found, "about": plan.about})


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate an incident that was given as files")
    parser.add_argument("path", help="a folder, a ZIP file, or storage:NAME for an incident in the connected file storage")
    parser.add_argument("--plan", type=Path, help="which file is what, after a person has checked it")
    parser.add_argument("--name", help="who checked the plan. Needed with --plan, saved, and not verified")
    args = parser.parse_args()
    load_env()
    llm = LLMClient.from_env()
    try:
        bundle = from_storage(args.path[8:]) if args.path.startswith("storage:") else Bundle(Path(args.path))
        if args.plan:
            if not args.name:
                sys.exit("Say who checked the plan: --name")
            plan = confirmed(bundle, Plan.model_validate_json(args.plan.read_text(encoding="utf-8")), args.name)
        else:
            plan, unknown, said = make_plan(bundle, llm)
            for item in plan.files:
                print(f"  {item.role:<9} {item.file}" + (f"  {item.columns}" if item.columns else ""))
            print("\n".join(said))
            if unknown:
                path = RUNS / "files" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', bundle.name)}-plan.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
                print(f"\nThis is not the standard layout: {', '.join(unknown)}\nCheck {path}, correct it, and run this again with --plan and --name")
                return
        with FilesConnector(bundle, plan) as connector:
            show(investigate(connector, connector.main_metric, llm=llm))
    except (PlatformError, ValidationError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
