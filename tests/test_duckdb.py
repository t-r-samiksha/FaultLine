"""The invented shop in a real DuckDB file, replayed in a second DuckDB file."""
import hashlib
import re
import threading
from datetime import date
from pathlib import Path

import pytest

import shop
from faultline.connectors.base import PlatformBusy, PlatformError, PlatformUnavailable, Undo
from faultline.connectors.duck import Database, DuckSandbox
from faultline.fixes import propose
from faultline.investigate import investigate
from faultline.sandbox import SandboxError
from shop import Shop


@pytest.mark.parametrize("case, causes", [("proven", ["REL-33"]), ("separate", ["REL-33", "REL-34"])])
def test_a_fault_is_proven_in_duckdb_and_the_file_stays_as_it_was(case, causes, tmp_path):
    file = tmp_path / "shop.duckdb"
    shop.make(case, file)
    before = hashlib.sha256(file.read_bytes()).hexdigest()
    with Shop(str(file)) as connector:
        run = investigate(connector, "revenue", folder=tmp_path)
        assert run.verdict.verdict == "PROVEN" and sorted(s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids) == causes
        assert not [e.evidence_id for e in run.evidence if "not available: " in e.request]      # every question works in this database too
        package = propose(connector, run)
        if case == "proven":
            assert package.recommended and package.status == "awaiting_approval"
        else:       # one patch changes one step. Each half alone leaves the number wrong, so none is offered as the answer
            assert package.status == "no_fix" and package.recommended is None and {fix.result for fix in package.fixes} == {"reject"}
    text = (tmp_path / f"{run.incident_id}.json").read_text(encoding="utf-8")
    assert '"complete": true' in text and not re.search(r"\bO\d{7}\b", text)
    assert hashlib.sha256(file.read_bytes()).hexdigest() == before


def make(path, *commands: str) -> str:
    with Database(str(path), None, read_only=False) as db:
        for command in commands:
            db.execute(command)
    return str(path)


def test_several_readers_can_have_the_file_open_at_the_same_time(tmp_path):
    """The page, the watcher and an investigation all read it, and each one locks its own connection only."""
    file = tmp_path / "shop.duckdb"
    shop.make("proven", file)
    with Shop(str(file)) as first, Shop(str(file)) as second:
        assert first.metric_history("revenue", 5).result == second.metric_history("revenue", 5).result != []
    failed = []

    def read():
        for _ in range(15):
            try:
                with Shop(str(file)) as connector:
                    connector.last_run()
            except PlatformError as problem:
                failed.append(str(problem))

    readers = [threading.Thread(target=read) for _ in range(4)]
    for reader in readers:
        reader.start()
    for reader in readers:
        reader.join()
    assert failed == []
    with Database(str(file), None, read_only=False):        # and while somebody writes, it says so
        with pytest.raises(PlatformBusy):
            Shop(str(file)).__enter__()


def test_the_file_is_never_open_for_writing(tmp_path, monkeypatch):
    file = make(tmp_path / "a.duckdb", "CREATE SCHEMA shop", "CREATE TABLE shop.orders (order_no text)")
    with Shop(file) as connector:
        with pytest.raises(Exception, match="read-only"):
            connector.conn.execute("INSERT INTO orders VALUES ('x')")
        with pytest.raises(Exception, match="disabled"):
            connector.conn.execute(f"COPY orders TO '{(tmp_path / 'out.csv').as_posix()}'")
    monkeypatch.setattr(Shop, "_connect", classmethod(lambda cls, url, *_, **__: Database(url, "shop", read_only=False)))
    with pytest.raises(PlatformError, match="open for writing"):
        Shop(file)
    monkeypatch.undo()
    with pytest.raises(PlatformUnavailable, match="no DuckDB file"):
        Shop(str(tmp_path / "none.duckdb"))
    (tmp_path / "text.duckdb").write_text("this is no database, only text " * 200)
    with pytest.raises(PlatformUnavailable):
        Shop(str(tmp_path / "text.duckdb"))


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
