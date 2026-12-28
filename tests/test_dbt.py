"""The small ferry's pipeline as a real dbt project, run by the real dbt in Docker. Everything about the runs and the SQL must come from dbt's own files."""
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

import ferry
import fleet
from faultline.connectors.base import PlatformUnavailable
from faultline.connectors.dbt import DbtConnector
from faultline.investigate import investigate
from fleet import READER_URL
from kit import blamed, check_evidence

IMAGE, JOB = "faultline-test-dbt", "ferry_job"
DOCKERFILE = """# dbt does not support the newest Python, so it has its own small image.
FROM python:3.12-slim
RUN pip install --no-cache-dir "dbt-core==1.10.*" "dbt-postgres==1.9.*"
WORKDIR /project
ENTRYPOINT ["dbt"]
"""
PROJECT = {
    "dbt_project.yml": "name: ferry\nversion: '1.0.0'\nprofile: ferry\nmodel-paths: [models]\nflags: {send_anonymous_usage_stats: false}\nmodels: {+materialized: table}\n",
    "profiles.yml": f"""ferry:
  target: company
  outputs:
    company: {{type: postgres, host: "{{{{ env_var('DBT_HOST') }}}}", port: "{{{{ env_var('DBT_PORT') | int }}}}", user: pipeline, password: pipeline, dbname: "{{{{ env_var('DBT_NAME') }}}}", schema: ferry_build, role: {JOB}, threads: 1}}
""",
    "models/sources.yml": "version: 2\nsources:\n  - {name: ferry_ops, schema: ferry_ops, tables: [{name: crossings}, {name: allowed}]}\n",
}


def as_dbt(text: str) -> str:
    """The same SQL with dbt's source and ref in place of the table names. Comments stay as they are."""
    text = re.sub(r"(?m)^(?!--)(.*)$", lambda line: re.sub(r'"?\bferry_ops\b"?\."?(crossings|allowed)\b"?(?=[\s])', r"{{ source('ferry_ops', '\1') }}", line[0]), text)
    return re.sub(r"\b(FROM|JOIN)(\s+)ferry_build\.(\w+)", r"\1\2{{ ref('\3') }}", text)


def dbt_run(conn, folder: Path, day) -> bool:
    """One dbt run with the newest SQL. dbt's two files are kept, as a company would keep them. Returns whether every step worked."""
    project = folder / "project"
    (project / "models").mkdir(parents=True, exist_ok=True)
    for name, text in PROJECT.items():
        (project / name).write_text(text, encoding="utf-8", newline="\n")
    for step in ferry.STEPS:
        text = conn.execute("SELECT body FROM ferry_control.versions WHERE step = %s ORDER BY version DESC LIMIT 1", (step,)).fetchone()[0]
        (project / "models" / f"{step.split('.')[-1]}.sql").write_text(as_dbt(text), encoding="utf-8", newline="\n")
    conn.commit()
    at = urlsplit(fleet.OWNER_URL)
    began = datetime(day.year, day.month, day.day, 22, tzinfo=timezone.utc)
    done = subprocess.run(["docker", "run", "--rm", "--memory", "512m", "-v", f"{project}:/project", "-e", "DBT_HOST=host.docker.internal", "-e", f"DBT_PORT={at.port}", "-e", f"DBT_NAME={at.path.strip('/')}",
                           "-e", f"DBT_ENV_CUSTOM_ENV_RUN_FOR={began.isoformat()}", IMAGE, "run", "--profiles-dir", "."], capture_output=True, text=True, timeout=300)
    results = project / "target" / "run_results.json"
    assert done.returncode in (0, 1) and results.exists(), done.stdout[-1500:] + done.stderr[-500:]          # 1: dbt worked, and a step failed
    kept = folder / "history" / f"{len(list((folder / 'history').glob('*'))) + 1:04d}"
    kept.mkdir(parents=True)
    for name in ("manifest.json", "run_results.json"):
        shutil.copy(project / "target" / name, kept / name)
    results.unlink()
    return all(row["status"] == "success" for row in json.loads((kept / "run_results.json").read_text(encoding="utf-8"))["results"])


class DbtFerry(DbtConnector, ferry.Ferry):
    """The numbers, the records and the settings are read from the database as before."""
    name, job_account = "ferry_dbt", JOB

    def changes(self, since, until):
        """The log knows what people wrote. dbt's checksums show which SQL really changed, also when nobody wrote it down."""
        fact = ferry.Ferry.changes(self, since, until)
        logged = [{"ref": row["ref"], "target": row["target"].split(".")[-1], "summary": row["summary"], "effective_at": row["effective_at"]} for row in fact.result if row["layer"] == "code"]
        rows, request = self.sql_changes(logged, since, until)
        fact.result = [row for row in fact.result if row["layer"] != "code"] + rows
        fact.request += f"\n-- and: {request}"
        return fact


@pytest.fixture(scope="module", autouse=True)
def dbt():
    if subprocess.run(["docker", "info"], capture_output=True).returncode:
        pytest.skip("Docker is needed to run dbt")
    subprocess.run(["docker", "build", "--quiet", "-t", IMAGE, "-"], input=DOCKERFILE.encode(), check=True, capture_output=True)


@pytest.fixture
def company(tmp_path, monkeypatch):
    """Healthy data and yesterday's dbt run. Our own records of the runs are removed, so nobody can say that FAULTLINE read them."""
    folder = tmp_path / "dbt"
    monkeypatch.setenv("CONNECT_DBT", str(folder / "history"))
    with fleet.connect() as conn:
        ferry.build(conn)
        conn.execute(f"""DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{JOB}') THEN CREATE ROLE {JOB} NOLOGIN; END IF; END $$;
DROP TABLE ferry_build.crossings, ferry_build.punctual, ferry_build.daily CASCADE; GRANT USAGE ON SCHEMA ferry_ops TO {JOB}; GRANT SELECT ON ALL TABLES IN SCHEMA ferry_ops TO {JOB};
GRANT USAGE, CREATE ON SCHEMA ferry_build TO {JOB}; GRANT CREATE ON DATABASE "{conn.info.dbname}" TO {JOB}; ALTER DEFAULT PRIVILEGES FOR ROLE {JOB} IN SCHEMA ferry_build GRANT SELECT ON TABLES TO faultline_reader""")
        assert dbt_run(conn, folder, ferry.TODAY - timedelta(days=1))

        def today(change) -> bool:
            change(conn)
            worked = dbt_run(conn, folder, ferry.TODAY)
            conn.execute("TRUNCATE ferry_control.runs")
            conn.commit()
            return worked
        yield conn, today, folder
        conn.execute(ferry.GONE)


def look(folder):
    with DbtFerry(READER_URL) as connector:
        run = investigate(connector, "in_time_pct", folder)
    check_evidence(folder / f"{run.incident_id}.json")
    return run


def test_two_changes_are_proven_from_dbts_own_files(company, tmp_path):
    conn, today, folder = company

    def both(conn):
        ferry.write_in_minutes(conn)
        ferry.deploy(conn, "punctual", ferry.NO_UNIT, "F-2")
    assert today(both)
    run = look(tmp_path)
    assert run.verdict.verdict == "PROVEN" and blamed(run) == ["F-1", "F-2"]
    from_dbt = [e.request for e in run.evidence if e.source == "dbt files"]
    assert any("depends_on" in r for r in from_dbt) and any("run_results.json" in r for r in from_dbt)

    # Nobody wrote the new SQL down. The checksums in dbt's files still show it.
    conn.execute("DELETE FROM ferry_control.log WHERE layer = 'code'")
    conn.commit()
    again = look(tmp_path)
    assert again.verdict.verdict == "PROVEN" and "unlogged punctual v2" in blamed(again)

    # A half-written or missing file is said, and nothing is guessed.
    newest = sorted((folder / "history").iterdir())[-1]
    whole = (newest / "manifest.json").read_text(encoding="utf-8")
    (newest / "manifest.json").write_text(whole[:5000], encoding="utf-8")
    with pytest.raises(PlatformUnavailable, match="not finished"):
        DbtFerry.newest_run()
    shutil.rmtree(folder / "history")
    with pytest.raises(PlatformUnavailable, match="no folder"):
        DbtFerry.newest_run()


def test_an_error_of_a_dbt_step_is_read_from_its_run_results(company, tmp_path):
    _, today, _ = company

    def take_a_right(conn):
        conn.execute(f"REVOKE SELECT ON ferry_ops.allowed FROM {JOB}")
        conn.execute("INSERT INTO ferry_control.log VALUES ('F-3', 'permission', 'allowed', %s, 'read', 'none', '2030-03-11 05:00Z')", (f"Read access to allowed removed from {JOB}",))
    assert not today(take_a_right)
    run = look(tmp_path)
    assert run.detection.actual is None and "permission denied" in run.detection.jobs
    assert run.verdict.verdict == "SUPPORTED" and blamed(run) == ["F-3"]


def test_the_dbt_project_is_the_same_sql_as_our_own_runner():
    names = {"{{ source('ferry_ops', 'crossings') }}": "ferry_ops.crossings", "{{ source('ferry_ops', 'allowed') }}": "ferry_ops.allowed", "{{ ref('crossings') }}": "ferry_build.crossings", "{{ ref('punctual') }}": "ferry_build.punctual"}
    for text in ferry.STEPS.values():
        again = as_dbt(text)
        for reference, name in names.items():
            again = again.replace(reference, name)
        assert again == text.replace('"ferry_ops"."allowed"', "ferry_ops.allowed")
