"""The connection check: a good connection, a login that can write, and a company without a history of its changes."""
import json
from contextlib import contextmanager
from types import SimpleNamespace

import psycopg
import pytest

import fleet
from faultline import connect
from faultline.connect import best_verdicts, check_connection
from faultline.connectors.base import Fact, PlatformUnavailable
from faultline.sandbox import SANDBOX_URL
from fleet import READER_URL, Fleet
from fleet_systems import FleetAndMore
from kit import NO_SANDBOX, change, load
from test_api import Api


@pytest.fixture(scope="module", autouse=True)
def healthy_day():
    load(None)


def states(found) -> dict:
    return {item.name: item.state for item in found.items}


def text(found, name: str) -> str:
    return next(item.text for item in found.items if item.name == name)


@contextmanager
def away(*tables: str):
    """The table is there, under another name, so its own query fails."""
    change(*(f"ALTER TABLE {table} RENAME TO {table.split('.')[1]}_away" for table in tables))
    try:
        yield
    finally:
        change(*(f"ALTER TABLE {table}_away RENAME TO {table.split('.')[1]}" for table in tables))


def test_a_good_connection():
    found = check_connection(Fleet)
    assert set(states(found).values()) == {"ready"}, found.items
    assert found.can_start and "Days without a number" in states(found)
    assert found.best == ["PROVEN for changes of SQL and settings", "SUPPORTED at best for permissions and servers"]
    assert "12 March 2030, now 96" in text(found, "The number") or "12 March 2030, now 95" in text(found, "The number")
    assert "arrivals > " in text(found, "Steps and what they read").replace("fleet_dwh.", "") and "the same as on the platform" in text(found, "Test run in the sandbox")


def test_a_login_that_can_write_stops_everything():
    found = check_connection(Fleet, fleet.OWNER_URL)
    assert states(found) == {"Read-only login": "not possible"} and not found.can_start and found.best[0].startswith("None")


def test_a_right_to_write_to_one_other_table_is_found_too():
    change("GRANT UPDATE (body) ON fleet_ops.notes TO faultline_reader")
    try:
        found = check_connection(Fleet)
        assert states(found) == {"Read-only login": "not possible"} and "fleet_ops.notes" in found.items[0].text
    finally:
        change("REVOKE UPDATE (body) ON fleet_ops.notes FROM faultline_reader")


def test_a_company_without_history():
    with away("fleet_ops.settings"):                    # the pipeline's own SQL reads this table, so it cannot be run again
        found = check_connection(Fleet)
        assert found.best == ["SUPPORTED at best for any change"] or found.best[0].startswith("INSUFFICIENT_EVIDENCE"), found.best
        assert "settings" in " ".join(item.text for item in found.items if item.state != "ready")
    with away("fleet_ops.sql_versions"):
        found = check_connection(Fleet)
        assert not found.best[0].startswith("PROVEN") and "sql_versions" in " ".join(item.text for item in found.items if item.state != "ready")
    with away("fleet_ops.change_log"):
        found = check_connection(Fleet)
        assert states(found)["Change log"] != "ready" and not any(best.startswith("PROVEN") for best in found.best)


def test_only_sql_can_be_proven_when_only_its_versions_are_kept():
    class NoSettings(Fleet):
        def kept_versions(self):
            fact = super().kept_versions()
            fact.result = [row for row in fact.result if row["kind"] == "code"]
            return fact
    found = check_connection(NoSettings)
    assert states(found)["Earlier versions of settings"] == "missing" and states(found)["Test run in the sandbox"] == "ready"
    assert found.best == ["PROVEN for changes of SQL", "SUPPORTED at best for permissions and servers"]


def test_the_sandbox_must_be_another_server_with_a_weak_login():
    nowhere = check_connection(Fleet, sandbox_url=NO_SANDBOX)
    assert states(nowhere)["Sandbox"] == "not possible" and nowhere.best[0].startswith("SUPPORTED at best for any change")
    assert "own server" in text(check_connection(Fleet, sandbox_url=fleet.OWNER_URL), "Sandbox")
    assert "too many rights" in text(check_connection(Fleet, sandbox_url=SANDBOX_URL.replace("sandbox:sandbox@", "admin:admin@")), "Sandbox")


def test_nothing_is_left_behind_in_the_sandbox():
    """Compared with before, because a FAULTLINE that was killed (tests/test_api.py does that) cannot remove its own copy."""
    def everything():
        with psycopg.connect(SANDBOX_URL) as conn:
            return conn.execute("SELECT nspname, relname FROM pg_namespace n LEFT JOIN pg_class c ON c.relnamespace = n.oid WHERE nspname !~ '^pg_' ORDER BY 1, 2").fetchall()
    before = everything()
    check_connection(Fleet)
    assert everything() == before


def test_no_proof_is_promised_without_the_parts_for_it():
    assert best_verdicts(True, True, [], True) == ["SUPPORTED at best for any change"]
    assert best_verdicts(True, False, ["code"], False) == ["INSUFFICIENT_EVIDENCE for any change"]


def test_the_page_and_the_command_show_the_same_and_no_login(tmp_path, capsys, monkeypatch):
    with Api(tmp_path) as api:
        shown = api.get("/connection")
    assert shown == check_connection(Fleet).model_dump()
    assert "reader" not in json.dumps(shown).replace("faultline_reader", "reader_login").replace("reader_login", "") and "postgresql" not in json.dumps(shown)
    monkeypatch.setattr("sys.argv", ["connect", "--connector", "fleet:Fleet"])
    with pytest.raises(SystemExit) as ended:
        connect.main()
    printed = capsys.readouterr().out
    assert ended.value.code == 0 and all(item["text"] in printed for item in shown["items"])
    assert READER_URL not in printed


def test_every_system_is_listed_and_not_connected_is_no_error(monkeypatch):
    for name in ("CONNECT_RADIOS", "CONNECT_TIMETABLE", "CONNECT_CODE", "CONNECT_STORAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CONNECT_TIMETABLE", "mysql://faultline_reader:a-secret@127.0.0.1:1/timetable")
    listed = {system.name: system for system in check_connection(FleetAndMore).systems}
    assert list(listed)[1:] == ["Radio platform", "Timetable", "Code repository", "File storage", "Incident files"]
    assert [name for name, system in listed.items() if system.state == "connected"] == [list(listed)[0], "Incident files"]
    assert listed["Timetable"].state == "cannot be read" and "a-secret" not in listed["Timetable"].text
    assert listed["Radio platform"].state == "not connected" and "CONNECT_RADIOS" in listed["Radio platform"].text
    assert all(system.tested and system.best for system in listed.values())


def test_a_platform_that_cannot_be_reached_gets_advice_about_its_address():
    """A wrong password or port is no reason to make a new login."""
    class Away(Fleet):
        def __init__(self, url=None, hold=False):
            raise PlatformUnavailable("Cannot reach the platform after 3 tries: password authentication failed")
    item = check_connection(Away).items[0]
    assert item.state == "not possible" and "PLATFORM_DB_URL" in item.hint.write and "password" in item.hint.write
    assert "Make a login of its own" not in item.hint.write


@pytest.mark.parametrize("things, versions, said", [(4, 4, "only one version"), (4, 6, "Kept. 6 versions of 4 steps")])
def test_one_version_of_each_step_is_not_called_a_history(things, versions, said):
    kept = SimpleNamespace(kept_versions=lambda: Fact("x", "x", [{"kind": "code", "things": things, "versions": versions}]))
    assert said in connect.earlier_versions(kept, "code")
