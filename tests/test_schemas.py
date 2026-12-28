"""A company with several schemas, whose SQL names them. The ferry company is in ferry.py, in schemas of its own in the demo's database."""
import json

import psycopg
import pytest

import ferry
from demo_connectors.mini_fedex import READER_URL
from faultline.api.app import create_app
from faultline.check_change import check_change
from faultline.connect import check_connection
from faultline.connectors.base import PlatformBusy, PlatformError, PlatformUnavailable, Undo
from faultline.connectors.dbt import DbtRun
from faultline.fixes import Bench, Packages, check_recovery, propose
from faultline.investigate import investigate
from faultline.memory import remember
from faultline.names import Layout, Places, after_from
from faultline.sandbox import SANDBOX_URL, SandboxError
from faultline.try_it import Session
from ferry import Ferry
from mini_fedex import settings
from test_api import TOKEN, Api, wait_for

PLACES = Places(("ops", "build"), frozenset({("ops", "scans"), ("build", "scans"), ("ops", "hubs"), ("build", "clean")}))


# --- The names, without a database ---

@pytest.mark.parametrize("text, wanted", [
    ("SELECT * FROM ops.scans JOIN build.clean USING (id)", "SELECT * FROM in_1.scans JOIN run_2.clean USING (id)"),
    ('SELECT ops.scans.id FROM "ops"."scans", OPS . Hubs h', 'SELECT in_1.scans.id FROM in_1."scans", in_1 . Hubs h'),
    ("SELECT * FROM warehouse.ops.scans", "SELECT * FROM in_1.scans"),
    ("SELECT 'ops.scans', E'it\\'s ops.scans', $$ops.scans$$, $a$ $$ ops.scans $a$ FROM hubs", None),
    ("SELECT 1 -- ops.scans\n/* build.clean 'x */ FROM hubs", None),
    ('SELECT "ops.scans", ops.id, x.scans, ops.unknown FROM hubs ops', None),
])
def test_only_the_schema_of_a_known_table_is_changed(text, wanted):
    assert Layout(PLACES, "in", "run", {("build", "clean")}).sql(text) == (wanted or text)


def test_the_tables_that_sql_reads():
    assert PLACES.read_by("SELECT 1 FROM build.scans s, hubs AS h JOIN clean ON true WHERE extract(day FROM t) > 1, ops") == {("build", "scans"), ("ops", "hubs"), ("build", "clean")}
    assert PLACES.read_by("SELECT 'FROM hubs' FROM scans -- JOIN hubs") == {("ops", "scans")}        # the first schema that has it, as in the database
    assert list(after_from("SELECT 1 FROM generate_series(1, 2) n, hubs")) == []


def test_a_name_in_two_schemas_must_say_which():
    assert (PLACES.called(("ops", "scans")), PLACES.called(("ops", "hubs"))) == ("ops.scans", "hubs")
    assert PLACES.find("build.scans") == ("build", "scans") and PLACES.find("nothing") is None
    with pytest.raises(PlatformError, match="table scans in ops and in build.*such as build.scans"):
        PLACES.find("scans")


def test_a_missing_step_is_placed_by_the_sql_that_reads_it():
    known = PLACES.with_steps(["late"], ["SELECT 1 FROM build.late"])
    assert known.find("late") == ("build", "late")
    with pytest.raises(PlatformError, match="from build and from ops"):
        PLACES.with_steps(["late"], ["SELECT 1 FROM build.late JOIN ops.late USING (id)"])


# --- The ferry company ---

@pytest.fixture
def company():
    with settings.connect() as conn:
        ferry.build(conn)
        conn.commit()
        yield conn
        conn.rollback()
        conn.execute(ferry.GONE)


def look(folder):
    with Ferry() as connector:
        return investigate(connector, "in_time_pct", folder=folder)


def text_of(found, name: str) -> str:
    return next(item.text for item in found.items if item.name == name)


def both_changes(company) -> None:
    ferry.write_in_minutes(company)
    ferry.deploy(company, "punctual", ferry.NO_UNIT, "F-2")
    ferry.run(company)
    company.commit()


def test_the_check_runs_the_sql_once_and_leaves_nothing(company):
    found = check_connection(Ferry)
    assert {item.state for item in found.items if item.name not in ("The number as first published", "Team notes")} == {"ready"}
    assert "ferry_build.crossings > punctual > daily" in text_of(found, "Steps and what they read")
    assert "In time on 11 March 2030: the same as on the platform" in text_of(found, "Test run in the sandbox")
    assert found.best[0] == "PROVEN for changes of SQL and settings"


@pytest.mark.parametrize("half", ["setting", "code"])
def test_each_change_alone_is_normal(half, company, tmp_path):
    if half == "setting":
        ferry.write_in_minutes(company)
    else:
        ferry.deploy(company, "punctual", ferry.NO_UNIT, "F-2")
    ferry.run(company)
    company.commit()
    assert look(tmp_path).detection.status == "normal"


def test_two_changes_are_proven_and_the_fix_is_approved_applied_and_recovered(company, tmp_path):
    both_changes(company)
    with Api(tmp_path, app=create_app(tmp_path, TOKEN, READER_URL, every=0.2, connector=Ferry)) as api:
        wait_for(lambda: any(row["verdict"] for row in api.get("/incidents")["items"]))
        incident = api.get("/incidents")["items"][0]["incident_id"]
        run = api.get(f"/incidents/{incident}")
        assert run["verdict"]["verdict"] == "PROVEN" and {s["change_ref"] for s in run["suspects"] if s["status"] == "cause"} == {"F-1", "F-2"}
        assert all(r["error"] is None for r in run["replay"]["runs"])
        assert ["ferry_ops.crossings", "ferry_build.crossings"] in next(e["result"] for e in run["evidence"] if "names after FROM" in e["request"])
        shown = json.dumps(run)
        assert "inputs_" not in shown and "run_1" not in shown      # no name of the sandbox's own schemas

        status, package = api.ask(f"/incidents/{incident}/package", {})
        assert status == 201 and {fix["kind"] for fix in package["fixes"] if fix["result"] == "pass"} == {"sql", "setting"}
        fix = next(f for f in package["fixes"] if f["fix_id"] == package["recommended"])
        code = next(f for f in package["fixes"] if f["kind"] == "sql" and f["result"] == "pass")
        assert " FROM ferry_build.crossings AS c, \"ferry_ops\".\"allowed\" a\n" in code["patch"]       # the company's own words
        yes = {"decision": "approve", "name": "Test Engineer", "package_version": 1, "patch_sha256": fix["patch_sha256"]}
        assert api.ask(f"/incidents/{incident}/decision", yes)[1]["status"] == "approved"
        if fix["kind"] == "sql":            # the company applies it and runs its pipeline
            ferry.deploy(company, "punctual", ferry.PUNCTUAL)
        else:
            company.execute("UPDATE ferry_ops.allowed SET amount = 600, unit = 's' WHERE valid_from = '2030-03-11'")
        ferry.run(company)
        company.commit()
        assert api.ask(f"/incidents/{incident}/applied", {})[0] == 202
        wait_for(lambda: api.get(f"/incidents/{incident}/verification")["result"] == "resolved")


def test_a_fix_of_the_sql_recovers_too(company, tmp_path):
    both_changes(company)
    report = look(tmp_path)
    with Ferry() as connector:
        package = propose(connector, report)
        with Bench(connector, report, "postgresql://sandbox:sandbox@127.0.0.1:5435/sandbox") as bench:
            assert bench.columns("punctual") == {"allowed": ["line", "amount", "unit", "valid_from"],
                                                  "ferry_build.crossings": ["crossing", "line", "rank", "sailed_on", "minutes_late", "origin"]}
            assert "sailed_at" in bench.columns("ferry_build.crossings")["ferry_ops.crossings"]      # the other table of that name
    package.recommended = next(fix.fix_id for fix in package.fixes if fix.kind == "sql" and fix.result == "pass")
    Packages(tmp_path).save(package)
    ferry.deploy(company, "punctual", ferry.PUNCTUAL)
    ferry.run(company)
    company.commit()
    with Ferry() as connector:
        assert check_recovery(connector, report, package).result == "resolved"


def test_a_step_that_the_sandbox_cannot_run_is_named(company, tmp_path):
    """The company's own function is not in the sandbox."""
    company.execute("CREATE FUNCTION ferry_ops.seconds(int) RETURNS int LANGUAGE sql AS 'SELECT $1 * 60'; GRANT EXECUTE ON FUNCTION ferry_ops.seconds TO faultline_reader")
    ferry.write_in_minutes(company)
    ferry.deploy(company, "punctual", ferry.NO_UNIT.replace("c.minutes_late * 60", "ferry_ops.seconds(c.minutes_late)"), "F-2")
    ferry.run(company)
    company.commit()
    found = check_connection(Ferry)
    said = text_of(found, "Test run in the sandbox")
    assert "punctual stopped with: ERROR: " in said and "ferry_ops" in said
    assert found.can_start and found.best[0].startswith("SUPPORTED at best")
    run = look(tmp_path)
    assert run.verdict.verdict != "PROVEN" and run.replay.runs[0].failed_step == "punctual" and "ferry_ops" in run.replay.runs[0].error
    assert any("could not run the pipeline. punctual stopped with: ERROR: " in text for text in run.verdict.missing)


def test_a_sandbox_that_gives_another_number_is_no_proof(company):
    company.execute("UPDATE ferry_build.daily SET in_time_pct = 80 WHERE sailed_on = '2030-03-11'")
    company.commit()
    found = check_connection(Ferry)
    assert "gives 95.0% for In time on 11 March 2030, but the platform shows 80.0%" in text_of(found, "Test run in the sandbox")
    assert not found.best[0].startswith("PROVEN")


# --- Every schema is covered ---

@pytest.mark.parametrize("schema, table", [("ferry_build", "daily"), ("ferry_control", "log")])
def test_a_right_to_write_in_any_schema_is_refused(schema, table, company):
    company.execute(f"GRANT INSERT ON {schema}.{table} TO faultline_reader")
    company.commit()
    with pytest.raises(PlatformError, match=f"can write to {schema}.{table}"):
        Ferry()


def test_a_schema_that_cannot_be_used_is_named(company):
    company.execute("REVOKE USAGE ON SCHEMA ferry_control FROM faultline_reader")
    company.commit()
    with pytest.raises(PlatformUnavailable, match="no schema ferry_control"):
        Ferry()


def test_the_tables_of_every_schema_are_held(company):
    with Ferry.holding():
        for table in ("ferry_ops.crossings", "ferry_build.crossings", "ferry_control.log"):
            with settings.connect() as other, pytest.raises(psycopg.errors.LockNotAvailable):
                other.execute("SET lock_timeout = 200")
                other.execute(f"DROP TABLE {table} CASCADE")
    company.execute("LOCK TABLE ferry_control.log IN ACCESS EXCLUSIVE MODE")
    with pytest.raises(PlatformBusy):
        Ferry.holding()


def test_the_copy_is_from_the_right_schema(company):
    company.execute("DELETE FROM ferry_build.crossings WHERE sailed_on <> '2030-03-11'")
    company.commit()
    with Ferry() as connector:
        assert [name for name, _ in connector._columns("ferry_ops.crossings")][4] == "sailed_at"
        assert "origin" in [name for name, _ in connector._columns("ferry_build.crossings")]
        _, blocks = connector.copy_table("ferry_ops.crossings", [ferry.TODAY.replace(day=4), ferry.TODAY])
        text = b"".join(blocks).decode()
    assert text.count("\n") == 400 and "F69-1" not in text


def test_an_undo_of_the_wrong_table_is_refused():
    from faultline.sandbox import lay_out
    lay_out(PLACES, "in", [], [Undo("", "ops.scans", "UPDATE scans SET a = 1")])            # the first schema, so it is right
    lay_out(PLACES, "in", [], [Undo("", "build.scans", "UPDATE build.scans SET a = 1")])
    with pytest.raises(SandboxError, match="must name the schema"):
        lay_out(PLACES, "in", [], [Undo("", "build.scans", "UPDATE scans SET a = 1")])


# --- DuckDB and dbt ---

def test_duckdb_with_two_schemas():
    pytest.importorskip("duckdb")
    from faultline.connectors.duck import DuckSandbox

    class Fake:
        title = "Fake"

        def table_places(self):
            return PLACES

        def copy_table(self, table, days):
            return [("id", "integer")], iter([{"ops.scans": b"1\n2\n3\n", "build.scans": b"1\n"}[table]])
    with DuckSandbox() as sandbox:
        sandbox.load(Fake(), ["ops.scans", "build.scans"], [])
        sandbox.load_needed([])
        steps = [("clean", "SELECT a.id FROM ops.scans a LEFT JOIN build.scans b USING (id) WHERE b.id IS NULL")]
        histories, records = sandbox.run(steps, [Undo("", "ops.scans", "DELETE FROM ops.scans WHERE id = %s", params=(3,))],
                                         {"n": "SELECT DATE '2030-01-01', count(*) FROM build.clean"}, "SELECT id, 'x', %s FROM clean", ferry.TODAY)
        assert list(histories["n"].values()) == [1.0] and records[0][0] == 2
        with pytest.raises(SandboxError) as failed:
            sandbox.run([("clean", "SELECT nothing FROM ops.scans")], [], {}, "SELECT 1", ferry.TODAY)
        assert failed.value.step == "clean"


def test_dbt_with_a_source_and_a_model_of_the_same_name(tmp_path):
    source = {"name": "scans", "source_name": "ops", "schema": "ops", "identifier": "scans", "relation_name": '"db"."ops"."scans"', "resource_type": "source"}
    model = {"name": "scans", "schema": "build", "alias": "scans", "relation_name": '"db"."build"."scans"', "resource_type": "model", "checksum": {"checksum": "a"},
             "depends_on": {"nodes": ["source.p.ops.scans"]}, "compiled_code": 'SELECT * FROM "db"."ops"."scans"', "raw_code": "SELECT * FROM {{ source('ops', 'scans') }}"}
    late = model | {"name": "late", "alias": "late", "relation_name": '"db"."build"."late"', "depends_on": {"nodes": ["model.p.scans"]}, "compiled_code": None,
                    "raw_code": "SELECT * FROM {{ ref('scans') }}"}
    (tmp_path / "manifest.json").write_text(json.dumps({"nodes": {"model.p.scans": model, "model.p.late": late}, "sources": {"source.p.ops.scans": source}}))
    (tmp_path / "run_results.json").write_text(json.dumps({"metadata": {"invocation_id": "1", "generated_at": "2030-01-01T00:00:00Z"}, "results": []}))
    run = DbtRun(tmp_path, ["ops", "build"])
    assert run.sql("scans") == 'SELECT * FROM "ops"."scans"' and run.sql("late") == 'SELECT * FROM "build"."scans"'
    places = Places(("ops", "build"), frozenset({("ops", "scans"), ("build", "scans")}), run.models_at)
    assert places.find("scans") == ("build", "scans") and places.called(run.places["source.p.ops.scans"]) == "ops.scans"


def test_try_it_and_memory_with_several_schemas(company, tmp_path):
    """The kept copy knows in which schema each table was. No name of the sandbox's own schemas is shown."""
    both_changes(company)
    report = look(tmp_path)
    session = Session(tmp_path, report, SANDBOX_URL)
    try:
        assert session.choose(set(session.saved.undos)).is_bad is True
        assert session.choose(set(session.saved.undos) - set(report.verdict.cause_ids)).is_bad is False
    finally:
        session.close()
    memory = remember(tmp_path, report, SANDBOX_URL)
    assert memory.usable and memory.catches == ["punctual"] and not memory.data_repaired, memory.why_not
    ferry.deploy(company, "punctual", ferry.PUNCTUAL)
    ferry.run(company)
    company.commit()
    with Ferry() as connector:
        found, fine = (check_change(connector, tmp_path, "punctual", sql, SANDBOX_URL) for sql in (ferry.NO_UNIT, ferry.PUNCTUAL))
    assert found.result == "brings_back" and fine.result == "no_known_problem"
    assert "inputs_" not in found.model_dump_json() and "run_1" not in found.model_dump_json()
