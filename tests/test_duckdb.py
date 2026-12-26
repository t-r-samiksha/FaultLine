"""The same pipeline in a real DuckDB file, replayed in a second DuckDB file."""
import hashlib
import json
import re
from datetime import date
from pathlib import Path

import pytest

from faultline.connectors.base import PlatformError, PlatformUnavailable, Undo
from demo_connectors.mini_fedex_duckdb import MiniFedexDuckDbConnector as DuckDbConnector
from faultline.connectors.duck import Database, DuckSandbox
from faultline.fixes import propose
from faultline.formats import VerdictType
from faultline.investigate import investigate
from faultline.sandbox import SandboxError
from injector import faults
from mini_fedex import duckdb_copy, healthy, pipeline, settings
from test_step2 import check_evidence


@pytest.mark.parametrize("fault", ["station_merge", "wrong_timezone", "new_scan_code", "resent_batch"])
def test_faults_get_the_same_verdict_in_duckdb(fault, tmp_path, monkeypatch):
    monkeypatch.setenv("COMPANY_DUCKDB", str(tmp_path / "platform.duckdb"))
    with settings.connect() as conn:
        healthy.restore(conn) if healthy.exists(conn) else healthy.build(conn)
        conn.execute("DELETE FROM change_log")
        faults.inject(conn, fault)
        pipeline.run(conn)
        conn.commit()
        duckdb_copy.write(conn)
    file = tmp_path / "platform.duckdb"
    before = hashlib.sha256(file.read_bytes()).hexdigest()
    with DuckDbConnector(str(file)) as connector:
        run = investigate(connector, "on_time_pct", folder=tmp_path)
        answer = json.loads((faults.ANSWERS / "latest.json").read_text(encoding="utf-8"))
        assert run.verdict.verdict == VerdictType.PROVEN
        assert sorted(s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids) == answer["causes"]
        assert not [e.evidence_id for e in run.evidence if "not available: " in e.request]      # every question works in this database too
        if fault == "station_merge":
            package = propose(connector, run)
            assert package.recommended and package.status == "awaiting_approval"
    check_evidence(tmp_path / f"{run.incident_id}.json")
    assert not re.search(r"\bT\d{13}\b", (tmp_path / f"{run.incident_id}.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(file.read_bytes()).hexdigest() == before


def make(path, *commands: str) -> str:
    with Database(str(path), None, read_only=False) as db:
        for command in commands:
            db.execute(command)
    return str(path)


def test_the_file_is_never_open_for_writing(tmp_path, monkeypatch):
    file = make(tmp_path / "a.duckdb", "CREATE SCHEMA platform", "CREATE TABLE platform.shipments (tracking_no text)", "CREATE TABLE platform.change_log (target text, "
                "before_ref text, after_ref text, layer text, effective_at timestamptz)")
    with DuckDbConnector(file) as connector:
        with pytest.raises(Exception, match="read-only"):
            connector.conn.execute("INSERT INTO shipments VALUES ('x')")
        with pytest.raises(Exception, match="disabled"):
            connector.conn.execute(f"COPY shipments TO '{(tmp_path / 'out.csv').as_posix()}'")
    monkeypatch.setattr(DuckDbConnector, "_connect", classmethod(lambda cls, url, *_, **__: Database(url, "platform", read_only=False)))
    with pytest.raises(PlatformError, match="open for writing"):
        DuckDbConnector(file)
    monkeypatch.undo()
    with pytest.raises(PlatformUnavailable, match="no DuckDB file"):
        DuckDbConnector(str(tmp_path / "none.duckdb"))
    (tmp_path / "text.duckdb").write_text("this is no database, only text " * 200)
    with pytest.raises(PlatformUnavailable):
        DuckDbConnector(str(tmp_path / "text.duckdb"))


def sandbox_with_numbers() -> DuckSandbox:
    sandbox = DuckSandbox()
    sandbox._fill("numbers", [("n", "integer")], [b"1\n2\n"])
    sandbox.load_needed([])
    return sandbox


@pytest.mark.parametrize("sql", ["SELECT 1; SELECT 2", "DROP TABLE numbers", "SELECT * FROM read_csv('C:/Windows/win.ini')", "COPY numbers TO 'x.csv'",
                                 "SET enable_external_access = true", "ATTACH 'other.duckdb'", "INSTALL httpfs"])
def test_the_sandbox_runs_one_select_and_opens_nothing(sql):
    with sandbox_with_numbers() as sandbox:
        with pytest.raises(SandboxError):
            sandbox.run([("step", sql)], [], {}, "SELECT 1, ?", date(2027, 1, 12))
        histories, records = sandbox.run([("step", "SELECT n FROM numbers")], [], {"m": "SELECT DATE '2027-01-12', sum(n) FROM step"}, "SELECT n, %s FROM step", date(2027, 1, 12))
        assert histories == {"m": {date(2027, 1, 12): 3.0}} and len(records) == 2


def test_one_run_leaves_nothing_behind():
    with sandbox_with_numbers() as sandbox:
        undo = Undo("Without the 2", "numbers", "DELETE FROM numbers WHERE n = %s", params=(2,))
        total = {"m": "SELECT DATE '2027-01-12', sum(n) FROM step"}
        run = lambda repairs: sandbox.run([("step", "SELECT n FROM numbers")], repairs, total, "SELECT n, %s FROM step", date(2027, 1, 12))[0]["m"]     # noqa: E731
        assert [list(run(repairs).values())[0] for repairs in ([], [undo], [])] == [3.0, 1.0, 3.0]
        folder = sandbox.folder.name
    assert not Path(folder).exists()


def test_a_sandbox_that_is_not_locked_runs_nothing():
    with DuckSandbox() as sandbox, pytest.raises(SandboxError, match="still can read files"):
        sandbox.run([], [], {}, "SELECT 1", date(2027, 1, 12))
