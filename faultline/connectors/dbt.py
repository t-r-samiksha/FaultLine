"""What every connector to a dbt project on PostgreSQL shares. What ran, in which version, from which inputs and with which error comes only from the
files that dbt writes for each run: manifest.json and run_results.json. The company's own class adds the numbers, the records and copy_table.

The company keeps the two files of every run in one folder for each run. The names of the folders sort by time, as 0001, 0002."""
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from ..names import Place, Places
from .base import Fact, LastRun, PlatformError, PlatformUnavailable, Undo
from .postgres import PostgresConnector, describe_error, in_utc

MOST_RUNS = 60
MAX_FILE = 50 * 1024 * 1024
STATES = {"success": "success", "error": "failed", "fail": "failed", "runtime error": "failed", "skipped": "skipped"}


class DbtRun:
    """One run, from its two files."""

    def __init__(self, folder: Path, schemas: list[str] = ()):
        """With more than one schema, each table keeps its schema in the SQL. With one, plain names are enough."""
        self.name, files, self.several = folder.name, {}, len(schemas) > 1
        for file in ("manifest.json", "run_results.json"):
            path = folder / file
            if not path.is_file() or path.stat().st_size > MAX_FILE:
                raise PlatformUnavailable(f"{folder.name}/{file} is missing or too large")
            try:
                files[file] = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                raise PlatformUnavailable(f"{folder.name}/{file} is not finished or no JSON") from None
        manifest, results = files.values()
        self.models = {node["name"]: node for node in manifest["nodes"].values() if node["resource_type"] == "model"}
        self.sources = {key: node["name"] for key, node in (manifest.get("sources") or {}).items()} | {
            key: node["name"] for key, node in manifest["nodes"].items() if node["resource_type"] in ("model", "seed", "snapshot")}
        self.tables = {node["relation_name"]: node["name"] for node in [*manifest["nodes"].values(), *(manifest.get("sources") or {}).values()] if node.get("relation_name")}
        nodes = manifest["nodes"] | (manifest.get("sources") or {})
        self.places: dict[str, Place] = {key: (node["schema"], node.get("identifier") or node.get("alias") or node["name"]) for key, node in nodes.items()
                                         if self.several and key in self.sources}
        self.models_at = {node["name"]: self.places[key] for key, node in nodes.items() if key in self.places and node["resource_type"] == "model"}
        if self.several:
            self.tables = {node["relation_name"]: self.places[key] for key, node in nodes.items() if key in self.places and node.get("relation_name")}
            self.by_name = {(node.get("source_name"), node["name"]): self.places[key] for key, node in nodes.items() if key in self.places}
        self.id, self.results = results["metadata"]["invocation_id"], {row["unique_id"].split(".")[-1]: row for row in results["results"]}
        # dbt keeps every DBT_ENV_CUSTOM_ENV_ value with a run. A company whose test data has a fixed date can write there what day the run was for.
        real = min((at for row in self.results.values() for at in [self._began(row)] if at), default=datetime.fromisoformat(results["metadata"]["generated_at"]))
        told = (results["metadata"].get("env") or {}).get("RUN_FOR")
        self.shift = datetime.fromisoformat(told) - real if told else timedelta(0)
        self.at = real + self.shift

    @staticmethod
    def _began(row: dict) -> datetime | None:
        times = [datetime.fromisoformat(part["started_at"]) for part in row.get("timing") or [] if part.get("started_at")]
        return min(times, default=None)

    def rows(self, account: str | None = None) -> list[dict]:
        """Each step in the order in which dbt reported it."""
        rows = []
        for step, row in self.results.items():
            began = self._began(row)
            at = began + self.shift if began else self.at
            message = " ".join(str(row.get("message") or "").split())
            state = STATES.get(row["status"], "failed")
            rows.append({"job": step, "status": state, "started_at": in_utc(at), "finished_at": in_utc(at + timedelta(seconds=row.get("execution_time") or 0)),
                         "error": describe_error(message, (self.models.get(step) or {}).get("config", {}).get("meta", {}).get("account") or account) if state == "failed" else None})
        return rows

    def sql(self, step: str) -> str:
        """The SQL that dbt sent, without the name of the database, and with plain table names if there is one schema. A skipped step has no compiled SQL."""
        node = self.models[step]
        if self.several:
            quoted = lambda place: ".".join(f'"{part}"' for part in place)      # noqa: E731
            text = node.get("compiled_code") or re.sub(
                r"\{\{\s*(?:ref|(source))\((?:[\"'](\w+)[\"']\s*,\s*)?[\"'](\w+)[\"']\s*\)\s*\}\}",
                lambda m: quoted(self.by_name[(m[2] if m[1] else None, m[3])]) if (m[2] if m[1] else None, m[3]) in self.by_name else m[0], node["raw_code"])
            for relation, place in sorted(self.tables.items(), key=lambda item: -len(item[0])):
                text = text.replace(relation, quoted(place))
            return text
        text = node.get("compiled_code") or re.sub(r"\{\{\s*(?:ref|source)\((?:[^()]*,\s*)?[\"'](\w+)[\"']\s*\)\s*\}\}", r'"\1"', node["raw_code"])
        for relation, name in sorted(self.tables.items(), key=lambda item: -len(item[0])):
            text = text.replace(relation, f'"{name}"')
        return text


def read_runs(folder: str, schemas: list[str] = ()) -> list[DbtRun]:
    """Oldest first."""
    if not folder or not Path(folder).is_dir():
        raise PlatformUnavailable("There is no folder with dbt's files. Set CONNECT_DBT")
    runs = [DbtRun(path, schemas) for path in sorted(Path(folder).iterdir()) if path.is_dir()][-MOST_RUNS:]
    if not runs:
        raise PlatformUnavailable("dbt has not run yet")
    return runs


class DbtConnector(PostgresConnector):
    kind, tested = "dbt on PostgreSQL", "A real dbt 1.10 project, run by dbt in Docker"
    can_prove = "PROVEN for changes of SQL that dbt's own files show"
    newest_run_sql, ended = "SELECT 'see dbt' AS status", set()     # never asked
    job_account: str | None = None      # the account that runs dbt, for an error that does not name one

    @classmethod
    def dbt_folder(cls) -> str:
        """One folder for each run, with its manifest.json and run_results.json."""
        return os.getenv("CONNECT_DBT", "")

    def _opened(self) -> None:
        super()._opened()
        self.runs = read_runs(self.dbt_folder(), self.schemas())
        self.versions: dict[str, list[tuple[str, DbtRun]]] = {}     # step -> each version: its checksum, and the first run that used it
        for run in self.runs:
            for step, node in run.models.items():
                found = self.versions.setdefault(step, [])
                if not found or found[-1][0] != node["checksum"]["checksum"]:
                    found.append((node["checksum"]["checksum"], run))

    def table_places(self) -> Places:
        """dbt's files say in which schema each model is, so a model may have the same name as a source."""
        found = super().table_places()
        return Places(found.schemas, found.tables, self.runs[-1].models_at)

    # --- The runs ---

    @classmethod
    def newest_run(cls, url: str | None = None) -> LastRun | None:
        run = read_runs(cls.dbt_folder())[-1]
        return LastRun(key=hashlib.sha256(run.id.encode()).hexdigest(), finished=True, at=run.at)       # dbt writes the file when it has ended

    def last_run(self) -> LastRun | None:
        return self.newest_run()

    def _files_fact(self, what: str, rows: list, runs: list[DbtRun]) -> Fact:
        return Fact("dbt files", f"{what} of the runs {runs[0].name} to {runs[-1].name}" if len(runs) > 1 else f"{what} of the run {runs[0].name}" if runs else what, rows)

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        chosen = [run for run in self.runs if since <= run.at < until]
        return self._files_fact("Read status, timing and message of each model in run_results.json", [row for run in chosen for row in run.rows(self.job_account)], chosen)

    def lineage(self, all_versions: bool = False) -> Fact:
        chosen = self.runs if all_versions else self.runs[-1:]
        places = self.table_places()
        named = lambda run, key: places.called(run.places[key]) if run.several else run.sources[key]      # noqa: E731
        pairs = {(named(run, key), step) for run in chosen for step, node in run.models.items() for key in node["depends_on"]["nodes"] if key in run.sources}
        return self._files_fact("Read depends_on of each model in manifest.json", [list(pair) for pair in sorted(pairs)], chosen)

    def step_state(self, step: str) -> str:
        """How this step ended in the newest run. After a failure its number is left over from an earlier run."""
        return STATES.get(self.runs[-1].results[step]["status"], "failed") if step in self.runs[-1].results else "skipped"

    # --- The SQL ---

    def code_that_ran(self) -> dict[str, str]:
        return {step: self.runs[-1].sql(step) for step in self.runs[-1].models}

    def sql_of(self, step: str, version: str | None) -> str | None:
        """The text as it is in the repository, for finding its commit."""
        found = self._version(step, version)
        return found and found.models[step]["raw_code"]

    def _version(self, step: str, version: str | None) -> DbtRun | None:
        number = int(version[1:]) if re.fullmatch(r"v\d+", version or "") else 0
        return self.versions[step][number - 1][1] if step in self.versions and 0 < number <= len(self.versions[step]) else None

    def kept_versions(self) -> Fact:
        """The SQL versions that dbt's files show, and the kept settings if the company's own class knows any."""
        code = self._files_fact("Count the different checksums of each model in manifest.json", [{
            "kind": "code", "things": len(self.versions), "versions": sum(map(len, self.versions.values()))}], self.runs)
        settings = getattr(super(), "kept_versions", lambda: None)()
        return code if settings is None else Fact(code.source, f"{code.request}\n-- and:\n{settings.request}",
                                                  code.result + [row for row in settings.result if row["kind"] == "config"])

    def sql_changes(self, logged: list[dict], since: datetime, until: datetime) -> tuple[list[dict], str]:
        """Every change of SQL that dbt's checksums show, also when nobody wrote it down, and how it was found.

        logged: what the company's change log says about its models, oldest first, as {ref, target, summary, effective_at}."""
        rows = []
        for step, versions in self.versions.items():
            for number in range(2, len(versions) + 1):
                run, before = versions[number - 1][1], self.runs[self.runs.index(versions[number - 1][1]) - 1]
                note = next((row for row in reversed(logged) if row["target"] == step and before.at < datetime.fromisoformat(row["effective_at"]) <= run.at), None)
                at = datetime.fromisoformat(note["effective_at"]) if note else run.at
                if since <= at < until:
                    rows.append({"ref": note["ref"] if note else f"unlogged {step} v{number}", "layer": "code", "target": step,
                                 "summary": note["summary"] if note else f"The SQL of {step} is different since dbt run {run.name}, and no log entry says so",
                                 "before_ref": f"v{number - 1}", "after_ref": f"v{number}", "effective_at": in_utc(at), "logged": bool(note), "ran": True})
        return rows, f"compare the checksum of each model in manifest.json of the runs {self.runs[0].name} to {self.runs[-1].name}"

    def changes(self, since: datetime, until: datetime) -> Fact:
        """Without a change log, dbt's files are all there is. A company with a log replaces this, and gives its rows to sql_changes."""
        rows, request = self.sql_changes([], since, until)
        return self._files_fact(request[0].upper() + request[1:], rows, [])

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        if change["layer"] != "code" or change.get("system"):
            other = getattr(super(), "undo", None)
            return other(change, days) if other else (None, "This kind of change cannot be undone in the sandbox", None)
        before = self._version(change["target"], change["before_ref"])
        if before is None:
            return None, f"dbt's files hold no earlier version of {change['target']}", None
        code = before.sql(change["target"])
        fact = self._files_fact(f"Read the compiled SQL of {change['target']} in manifest.json", [{"sql_sha256": hashlib.sha256(code.encode()).hexdigest()}], [before])
        if self.uses_current_time(code):
            return None, f"Not reliably replayable: the earlier version of {change['target']} uses the current time", fact
        return Undo(f"Run version {change['before_ref']} of {change['target']}", change["target"], code, version=int(change["after_ref"][1:])), "", fact
