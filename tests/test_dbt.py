"""The pipeline as a real dbt project, run by the real dbt in Docker. Everything about the runs and the SQL must come from dbt's own files."""
import json
import re
import shutil
import subprocess

import pytest

from faultline.connectors import dbt as dbt_module
from faultline.connectors.base import PlatformUnavailable
from faultline.connectors.dbt import DbtConnector
from faultline.formats import VerdictType
from faultline.investigate import investigate
from injector import faults
from mini_fedex import dbt_runner, settings
from test_step2 import check_evidence


@pytest.fixture(scope="module", autouse=True)
def docker_works():
    if subprocess.run(["docker", "info"], capture_output=True).returncode:
        pytest.skip("Docker is needed to run dbt")


def break_it(folder, monkeypatch, name: str) -> bool:
    monkeypatch.setenv("COMPANY_DBT", str(folder))
    monkeypatch.setattr(dbt_module, "FOLDER", str(folder / "history"))

    def change(conn):
        conn.execute("DELETE FROM change_log")
        faults.inject(conn, name)
    with settings.connect() as conn:
        return dbt_runner.build(conn, change)


def look(folder):
    with DbtConnector() as connector:
        run = investigate(connector, "on_time_pct", folder=folder)
    check_evidence(folder / f"{run.incident_id}.json")
    return run


def blamed(run) -> list[str]:
    return sorted(s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids)


def test_the_station_merge_is_proven_from_dbts_own_files(tmp_path, monkeypatch):
    assert break_it(tmp_path / "dbt", monkeypatch, "station_merge")
    answer = json.loads((faults.ANSWERS / "latest.json").read_text(encoding="utf-8"))
    run = look(tmp_path)
    assert (run.verdict.verdict, blamed(run)) == (VerdictType.PROVEN, answer["causes"])
    assert not [e.evidence_id for e in run.evidence if re.search(r"\b(deployed_models|job_runs)\b", e.request)]
    from_dbt = [e.request for e in run.evidence if e.source == "dbt files"]
    assert any("depends_on" in r for r in from_dbt) and any("run_results.json" in r for r in from_dbt)

    # Nobody wrote the new SQL down. The checksums in dbt's files still show it.
    with settings.connect() as conn:
        conn.execute("DELETE FROM change_log WHERE layer = 'code'")
    again = look(tmp_path)
    assert again.verdict.verdict == VerdictType.PROVEN and "unlogged fct_on_time v2" in blamed(again)

    # A half-written or missing file is said, and nothing is guessed.
    newest = sorted((tmp_path / "dbt/history").iterdir())[-1]
    whole = (newest / "manifest.json").read_text(encoding="utf-8")
    (newest / "manifest.json").write_text(whole[:5000], encoding="utf-8")
    with pytest.raises(PlatformUnavailable, match="not finished"):
        DbtConnector.newest_run()
    shutil.rmtree(tmp_path / "dbt/history")
    with pytest.raises(PlatformUnavailable, match="no folder"):
        DbtConnector.newest_run()


def test_an_error_of_a_dbt_step_is_read_from_its_run_results(tmp_path, monkeypatch):
    assert not break_it(tmp_path / "dbt", monkeypatch, "revoked_permission")
    run = look(tmp_path)
    assert run.detection.actual is None and "permission denied" in run.detection.jobs
    assert run.verdict.verdict == VerdictType.SUPPORTED and blamed(run) == json.loads((faults.ANSWERS / "latest.json").read_text(encoding="utf-8"))["causes"]


def test_the_dbt_project_is_the_same_sql_as_our_own_runner():
    for model in settings.MODEL_ORDER:
        ours = (settings.MODELS_DIR / f"{model}.sql").read_text(encoding="utf-8")
        assert (dbt_runner.PROJECT / "models" / f"{model}.sql").read_text(encoding="utf-8") == dbt_runner.as_dbt(ours)
