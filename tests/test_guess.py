"""`faultline new-connector` looks at the tables and writes a first connector. Every guess is marked, and the file holds no value from a record."""
import importlib.util
import re

import pytest

from faultline import new_connector
from faultline.connectors.base import PlatformError
from faultline.guess import Table, guess, kind_of, look, nothing_seen, write
from faultline.investigate import investigate
from tests.shop import make

duckdb = pytest.importorskip("duckdb")


def load(text: str, folder, name="written"):
    (folder / f"{name}.py").write_text(text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Connector


def test_the_first_connector_finds_the_proven_cause_without_a_change(tmp_path):
    make("proven", tmp_path / "shop.duckdb")
    tables, _ = look(str(tmp_path / "shop.duckdb"))
    parts = guess(tables)
    assert all(part.why for part in parts.values())
    company = load(write(parts, True, "written"), tmp_path)
    with company(str(tmp_path / "shop.duckdb")) as connector:
        run = investigate(connector, connector.main_metric, folder=tmp_path / "runs")
    assert run.detection.status == "incident" and run.verdict.verdict == "PROVEN" and len(run.verdict.cause_ids) == 1


def test_every_guess_is_marked_and_no_value_is_in_the_file(tmp_path):
    make("normal", tmp_path / "shop.duckdb")
    tables, _ = look(str(tmp_path / "shop.duckdb"))
    parts = guess(tables)
    text = write(parts, True, "written")
    assert text.count("# GUESS: ") == len(parts) and "# CHANGE: a short name" in text
    orders = next(t for t in tables if t.name == "orders")
    assert orders.rows and not [v for t in tables for c in ("order_no", "country", "tier", "method") if c in t.columns for v in set(t.values(c)) if re.search(rf"\b{re.escape(str(v))}\b", text)]
    assert "'order_no'" in text.split("copies")[1]


def test_what_is_not_found_is_said_and_the_file_still_loads(tmp_path):
    text = write(nothing_seen(), False, "empty")
    assert "GUESS: " not in text and text.count("# CHANGE: not found") == 7 and load(text, tmp_path, "empty").schemas() == ["your_schema"]


def test_personal_columns_are_private_and_a_missing_result_is_not_invented():
    rows = [{"visit": f"V{n}", "came_at": "2030-01-01T08:00:00", "patient_name": f"N{n % 40}", "ward": "AB"[n % 2]} for n in range(60)]
    visits = Table("care", "visits", {"visit": "text", "came_at": "time", "patient_name": "text", "ward": "text"}, rows)
    parts = guess([visits])
    assert "groups=['ward']" in parts["records"].code[0] and "CHANGE: good, bad or missing" in "\n".join(parts["records"].code)
    assert "'patient_name'" in "\n".join(parts["copies"].code) and "'visit'" in "\n".join(parts["copies"].code)
    assert parts["number"].why is None and parts["steps"].why is None


def test_types_of_both_databases_are_understood():
    assert [kind_of(t) for t in ("timestamp with time zone", "DATE", "numeric", "DECIMAL(8,2)", "BIGINT", "character varying", "BOOLEAN", "interval", "jsonb")] == \
        ["time", "date", "number", "number", "whole", "text", "bool", "other", "other"]


def test_the_command_asks_writes_the_login_only_to_env_and_writes_nothing_on_a_problem(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    make("normal", tmp_path / "shop.duckdb")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.argv", ["faultline", "first_link"])
    monkeypatch.setattr(new_connector.getpass, "getpass", lambda _: str(tmp_path / "none.duckdb"))
    with pytest.raises(SystemExit, match="Nothing was written"):
        new_connector.main()
    assert not (tmp_path / "first_link.py").exists() and not (tmp_path / ".env").exists()
    monkeypatch.setattr(new_connector.getpass, "getpass", lambda _: str(tmp_path / "shop.duckdb"))
    new_connector.main()
    said = capsys.readouterr().out
    assert "guessed   records" in said and "shop.duckdb" not in said and "shop.duckdb" not in (tmp_path / "first_link.py").read_text(encoding="utf-8")
    assert "CONNECT_DUCKDB=" in (tmp_path / ".env").read_text(encoding="utf-8")


def test_a_login_without_tables_gets_the_words_to_fix_it(tmp_path):
    duckdb.connect(str(tmp_path / "empty.duckdb")).close()
    with pytest.raises(PlatformError, match="GRANT SELECT"):
        look(str(tmp_path / "empty.duckdb"))


def workshop() -> list[Table]:
    """Other words for the same things: rev, begun_at, was and became, a time instead of a day, and a number in hours."""
    day = lambda n: f"2030-01-{n + 1:02}"       # noqa: E731
    return [Table("w", "repairs", {"repair_id": "whole", "received_at": "time", "part": "text"}, [{"repair_id": n, "received_at": f"{day(n % 28)}T0{n % 9}:00:00", "part": "ab"[n % 2]} for n in range(60)]),
            Table("w", "hours", {"day": "date", "avg_hours": "number"}, [{"day": day(n), "avg_hours": 2.5} for n in range(28)]),
            Table("w", "models", {"model": "text", "rev": "whole", "body": "text"}, [{"model": "hours", "rev": 1, "body": "SELECT * FROM repairs"}]),
            Table("w", "builds", {"build_id": "whole", "model": "text", "rev": "whole", "state": "text", "begun_at": "time", "ended_at": "time"},
                  [{"build_id": 1, "model": "hours", "rev": 1, "state": "done", "begun_at": "2030-01-28T20:00:00", "ended_at": "2030-01-28T20:05:00"}]),
            Table("w", "log", {"no": "text", "what": "text", "was": "text", "became": "text", "at": "time"}, [{"no": "W-1", "what": "hours", "was": "0", "became": "1", "at": "2030-01-20T09:00:00"}])]


def test_other_words_for_the_same_things_are_understood():
    code = {name: "\n".join(part.code) for name, part in guess(workshop()).items()}
    assert "begun_at AS started_at, ended_at AS finished_at" in code["runs"] and "rev AS version" in code["runs"] and 'success="done"' in code["runs"]
    assert "was AS before_ref, became AS after_ref" in code["changes"] and "no AS ref" in code["changes"]
    assert 'kind="duration", unit="hours", bad="higher"' in code["number"]
    assert 'where="CAST(received_at AS date) = ANY(%s)"' in code["copies"]
