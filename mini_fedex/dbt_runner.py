"""Run the company's pipeline with dbt instead of our own runner, and keep what dbt writes about each run.

dbt runs in a container, against the same database. FAULTLINE reads only the files that dbt writes: manifest.json and run_results.json."""
import json
import os
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from . import healthy, pipeline, settings
from .publish import publish

PROJECT = Path(__file__).parent.parent / "dbt_project"
IMAGE = "faultline-dbt"
SOURCES = "raw_scans|shipments|stations|station_alias|delivery_promise|settings_history"


def folder() -> Path:
    """Where the company keeps its project as it is deployed now, and the files of every run."""
    return Path(os.getenv("COMPANY_DBT", Path(__file__).parent.parent / "runs" / "dbt")).resolve()


def as_dbt(text: str) -> str:
    """The same SQL with dbt's ref and source in place of the table names."""
    text = re.sub(rf"\b(FROM|JOIN)(\s+)({SOURCES})\b", r'\1\2{{ source("platform", "\3") }}', text)
    return re.sub(rf"\b(FROM|JOIN)(\s+)({'|'.join(settings.MODEL_ORDER)})\b", r'\1\2{{ ref("\3") }}', text)


def start_again() -> None:
    """Forget earlier runs. Only the folders that this file makes."""
    for name in ("project", "history"):
        shutil.rmtree(folder() / name, ignore_errors=True)
    shutil.copytree(PROJECT, folder() / "project", ignore=shutil.ignore_patterns("target", "logs", "Dockerfile"))


def run(conn, day) -> bool:
    """One dbt run with the newest deployed SQL. Returns whether every step worked. The connection commits first, so dbt sees the data."""
    project = folder() / "project"
    for model in settings.MODEL_ORDER:
        text = conn.execute("SELECT sql_text FROM deployed_models WHERE model = %s ORDER BY version DESC LIMIT 1", (model,)).fetchone()[0]
        (project / "models" / f"{model}.sql").write_text(as_dbt(text), encoding="utf-8", newline="\n")
    began = max(settings.day_start(day) + timedelta(hours=pipeline.RUN_HOUR), pipeline.now(conn) or settings.day_start(day))
    conn.commit()
    at = urlsplit(settings.PIPELINE_URL)
    host = "host.docker.internal" if at.hostname in ("127.0.0.1", "localhost") else at.hostname
    subprocess.run(["docker", "build", "--quiet", "-t", IMAGE, str(PROJECT)], check=True, capture_output=True)
    done = subprocess.run(["docker", "run", "--rm", "--memory", "512m", "-v", f"{project}:/project", "-e", f"DBT_HOST={host}", "-e", f"DBT_PORT={at.port}",
                           "-e", f"DBT_ENV_CUSTOM_ENV_RUN_FOR={began.isoformat()}", IMAGE, "run", "--profiles-dir", "."], capture_output=True, text=True, timeout=300)
    results = project / "target" / "run_results.json"
    if done.returncode not in (0, 1) or not results.exists():       # 1: dbt worked, and a step failed
        raise RuntimeError(f"dbt did not run:\n{done.stdout[-1500:]}{done.stderr[-500:]}")
    kept = folder() / "history" / f"{len(list((folder() / 'history').glob('*'))) + 1:04d}"
    kept.mkdir(parents=True)
    for name in ("manifest.json", "run_results.json"):
        shutil.copy(project / "target" / name, kept / name)
    results.unlink()
    worked = all(row["status"] == "success" for row in json.loads((kept / "run_results.json").read_text(encoding="utf-8"))["results"])
    if worked:
        publish(conn, day, began + timedelta(minutes=5))
        conn.commit()
    return worked


def build(conn, change=lambda conn: None) -> bool:
    """Healthy data and yesterday's dbt run. Then the change, and today's dbt run. Our own runner's records of the runs are removed,
    so nobody can say that FAULTLINE read them."""
    healthy.restore(conn) if healthy.exists(conn) else healthy.build(conn)
    start_again()
    run(conn, settings.TODAY - timedelta(days=1))
    change(conn)
    worked = run(conn, settings.TODAY)
    conn.execute("TRUNCATE deployed_models, job_runs")
    conn.commit()
    return worked
