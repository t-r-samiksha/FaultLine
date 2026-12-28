"""The connection check: a good connection, a login that can write, and a platform without version history. These use Mini FedEx."""
import json

import psycopg
import pytest

from faultline import connect
from faultline.connect import best_verdicts, check_connection
from demo_connectors.mini_fedex import READER_URL, MiniFedexConnector
from faultline.sandbox import SANDBOX_URL
from mini_fedex import healthy, pipeline, settings
from test_api import Api


@pytest.fixture(scope="module", autouse=True)
def healthy_day():
    with settings.connect() as conn:
        healthy.build(conn)
        pipeline.run(conn)


def states(found) -> dict:
    return {item.name: item.state for item in found.items}


def text(found, name: str) -> str:
    return next(item.text for item in found.items if item.name == name)


def test_a_good_connection():
    found = check_connection(MiniFedexConnector)
    assert set(states(found).values()) == {"ready"} and len(found.items) == 12 and "Days without a number" in states(found) and found.can_start
    assert found.best == ["PROVEN for changes of SQL and settings", "SUPPORTED at best for permissions and servers"]
    assert "12 January 2027, now 96.4" in text(found, "The number")
    assert "fct_on_time > on_time_daily" in text(found, "Steps and what they read")
    assert "the same as on the platform" in text(found, "Test run in the sandbox")


def test_a_login_that_can_write_stops_everything():
    found = check_connection(MiniFedexConnector, settings.PIPELINE_URL)
    assert states(found) == {"Read-only login": "not possible"} and not found.can_start and found.best[0].startswith("None")


def test_a_right_to_write_to_one_other_table_is_found_too():
    with settings.connect() as conn:
        conn.execute("GRANT UPDATE (note) ON ops_notes TO faultline_reader")
    try:
        found = check_connection(MiniFedexConnector)
        assert states(found) == {"Read-only login": "not possible"} and "platform.ops_notes" in found.items[0].text
    finally:
        with settings.connect() as conn:
            conn.execute("REVOKE UPDATE (note) ON ops_notes FROM faultline_reader")


@pytest.mark.parametrize("gone, best", [
    (["settings_history"], ["SUPPORTED at best for any change"]),       # the pipeline's own SQL reads this table, so it cannot be run again
    (["settings_history", "deployed_models"], ["INSUFFICIENT_EVIDENCE, until the number and its steps can be read"]),
    (["change_log"], None),
])
def test_a_platform_without_history(gone, best):
    with settings.connect() as conn:
        for table in gone:
            conn.execute(f"ALTER TABLE {table} RENAME TO {table}_away")
    try:
        found = check_connection(MiniFedexConnector)
        if "settings_history" in gone:
            assert states(found)["Earlier versions of settings"] == "missing"
        if gone == ["settings_history"]:
            assert 'int_journey stopped with: ERROR: relation "settings_history" does not exist' in text(found, "Test run in the sandbox")
        if "deployed_models" in gone:
            assert states(found)["Earlier versions of SQL"] == "missing"
        if best:
            assert found.best == best
        else:
            assert states(found)["Change log"] == "missing" and found.best[-1].startswith("INSUFFICIENT_EVIDENCE")
    finally:
        with settings.connect() as conn:
            for table in gone:
                conn.execute(f"ALTER TABLE {table}_away RENAME TO {table}")


def test_only_sql_can_be_proven_when_only_its_versions_are_kept():
    class NoSettings(MiniFedexConnector):
        def kept_versions(self):
            fact = super().kept_versions()
            fact.result = [row for row in fact.result if row["kind"] == "code"]
            return fact
    found = check_connection(NoSettings)
    assert states(found)["Earlier versions of settings"] == "missing" and states(found)["Test run in the sandbox"] == "ready"
    assert found.best == ["PROVEN for changes of SQL", "SUPPORTED at best for permissions and servers"]


def test_the_sandbox_must_be_another_server_with_a_weak_login():
    nowhere = check_connection(MiniFedexConnector, sandbox_url="postgresql://sandbox:sandbox@127.0.0.1:1/sandbox")
    assert states(nowhere)["Sandbox"] == "not possible" and nowhere.best[0].startswith("SUPPORTED at best for any change")
    same = check_connection(MiniFedexConnector, sandbox_url=settings.PIPELINE_URL)
    assert "own server" in text(same, "Sandbox")
    strong = check_connection(MiniFedexConnector, sandbox_url=SANDBOX_URL.replace("sandbox:sandbox@", "admin:admin@"))
    assert "too many rights" in text(strong, "Sandbox")


def test_nothing_is_left_behind_in_the_sandbox():
    """Compared with before, because a FAULTLINE that was killed (tests/test_api.py does that) cannot remove its own copy."""
    def everything():
        with psycopg.connect(SANDBOX_URL) as conn:
            return conn.execute("SELECT nspname, relname FROM pg_namespace n LEFT JOIN pg_class c ON c.relnamespace = n.oid "
                                "WHERE nspname !~ '^pg_' ORDER BY 1, 2").fetchall()
    before = everything()
    check_connection(MiniFedexConnector)
    assert everything() == before


def test_no_proof_is_promised_without_the_parts_for_it():
    assert best_verdicts(True, True, [], True) == ["SUPPORTED at best for any change"]
    assert best_verdicts(True, False, ["code"], False) == ["INSUFFICIENT_EVIDENCE for any change"]


def test_the_page_and_the_command_show_the_same_and_no_login(tmp_path, capsys, monkeypatch):
    with Api(tmp_path) as api:
        shown = api.get("/connection")
    assert shown == check_connection(MiniFedexConnector).model_dump()
    assert "reader" not in json.dumps(shown).replace("faultline_reader", "reader") and "postgresql" not in json.dumps(shown)
    monkeypatch.setattr("sys.argv", ["connect", "--connector", "demo_connectors.mini_fedex:MiniFedexConnector"])
    with pytest.raises(SystemExit) as ended:
        connect.main()
    printed = capsys.readouterr().out
    assert ended.value.code == 0 and all(item["text"] in printed for item in shown["items"])
    assert READER_URL not in printed


def test_every_connector_is_listed_and_not_connected_is_no_error(monkeypatch):
    for name in ("CONNECT_SCANNERS", "CONNECT_BOOKINGS", "CONNECT_CODE", "CONNECT_STORAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CONNECT_BOOKINGS", "mysql://faultline_reader:a-secret@127.0.0.1:1/bookings")
    listed = {system.name: system for system in check_connection(MiniFedexConnector).systems}
    assert list(listed) == ["Main database", "Scanner platform", "Booking system", "Code repository", "File storage", "Incident files"]
    assert [name for name, system in listed.items() if system.state == "connected"] == ["Main database", "Incident files"]
    assert listed["Booking system"].state == "cannot be read" and "a-secret" not in listed["Booking system"].text
    assert listed["Scanner platform"].state == "not connected" and "CONNECT_SCANNERS" in listed["Scanner platform"].text
    assert all(system.tested and system.best for system in listed.values())
