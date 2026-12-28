"""The short way to connect a company. The same company, described in 30 lines, must lead to the same results as with a full connector."""
from datetime import date

import pytest

from faultline.connectors.base import NotAvailable, PlatformError
from faultline.connectors.company import ChangedColumn, Changes, Copy, DuckDbCompany, Records, ReplaceValue, Runs, Setting, SqlCompany, Steps, TheNumber, version_in
from faultline.investigate import investigate
from tests.short_shop import ShortShop
from tests.shop import DAY, Shop, make

pytest.importorskip("duckdb")


def result(run):
    impact = run.impact and run.impact.available and {g.name: (g.records, g.difference) for g in run.impact.groups if g.name not in ("missing_in_both", "correct")}
    return {"number": (run.detection.actual, run.detection.status), "verdict": run.verdict and (run.verdict.verdict, run.verdict.finding),
            "causes": run.verdict and sorted(s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids), "impact": impact,
            "step": run.location and run.location.first_bad_step, "groups": run.location and [(s.field, s.value) for s in run.location.shared_by_affected],
            "headline": run.story and run.story.headline, "severity": run.detection.severity}


@pytest.mark.parametrize("case", ["normal", "proven", "separate", "real", "open", "down"])
def test_the_short_way_gives_the_same_result(case, tmp_path):
    make(case, tmp_path / "shop.duckdb")
    found = {}
    for company in (Shop, ShortShop):
        with company(str(tmp_path / "shop.duckdb")) as connector:
            found[company] = result(investigate(connector, "revenue", folder=tmp_path / company.__name__))
    assert found[ShortShop] == found[Shop]


def test_a_part_that_is_missing_is_named_at_once():
    with pytest.raises(PlatformError, match="does not say yet: runs, copies"):
        class Half(DuckDbCompany):
            name, title, schemas = "half", "Half", ["main"]
            number = TheNumber("n", "N", step="s", sql="SELECT 1")
            records = Records("rows", good="good", bad="bad", sql="SELECT 1")
            steps, changes = Steps("SELECT 1"), Changes("SELECT 1")


def test_only_named_tables_are_copied_and_private_columns_are_replaced(tmp_path):
    make("normal", tmp_path / "shop.duckdb")
    with ShortShop(str(tmp_path / "shop.duckdb")) as shop:
        columns, blocks = shop.copy_table("payments", [DAY])
        text = b"".join(blocks).decode()
        assert columns[0] == ("order_no", "text") and "O00" not in text and text.count("\n") > 500
        with pytest.raises(NotAvailable, match="does not say"):
            shop.copy_table("releases", [DAY])
        with pytest.raises(NotAvailable):
            shop.first_bad_at("revenue", DAY, "o.country; DROP", "x")
        assert not hasattr(shop, "notes") and not hasattr(shop, "published_history")        # not said, so the engine does not ask


def test_values_and_settings_are_put_back():
    change = {"layer": "source", "old_code": "A1", "new_code": "A9", "before_ref": "10:00", "after_ref": "12:00", "place": "X", "effective_at": "2030-01-01T00:00:00+00:00"}
    undo = ReplaceValue("source", "events", "place_code", old="old_code", new="new_code").make(None, change)
    assert (undo.name, undo.sql, undo.params) == ("events", "UPDATE events SET place_code = %s WHERE place_code = %s", ("A1", "A9"))
    assert ReplaceValue("source", "events", "place_code", old="gone").make(None, change) is None
    setting = Setting("limits", "closes_at", {"place": "place"}).make(None, change)
    assert setting.params == ("10:00", "X", "12:00") and setting.setting.file == "settings/limits/closes_at/X" and setting.setting.earlier == "10:00"


def test_a_setting_whose_table_keeps_every_value_uses_the_newest_one():
    class Conn:
        def execute(self, query, params):
            self.asked = query, params
            return self
        def fetchone(self): return ("12:00",)
    way, conn = Setting("limits", "closes_at", {"place": "place"}, since="valid_from"), Conn()
    undo = way.make(None, {"place": "X", "before_ref": "10:00", "after_ref": "12:00", "effective_at": "2030-01-01T00:00:00+00:00"})
    assert undo.sql.endswith("AND valid_from = (SELECT max(valid_from) FROM limits WHERE place = %s AND closes_at = %s)")      # an equal value of an earlier year stays
    assert undo.params == ("10:00", "X", "12:00", "X", "12:00") and undo.sql.count("%s") == len(undo.params)
    company = type("Company", (), {"conn": conn, "_safe": lambda self, text: text})()
    assert way.now(company, undo.setting.file) == "12:00" and conn.asked == ("SELECT closes_at FROM limits WHERE place = %s ORDER BY valid_from DESC LIMIT 1", ("X",))


def test_a_changed_column_gets_its_old_name_or_type_back_and_nothing_is_guessed():
    change = {"target": "ops.events", "before_ref": "seen_at", "after_ref": "noted_at"}
    undo = ChangedColumn().make(None, change)
    assert (undo.name, undo.sql, undo.changes_shape) == ("ops.events", 'ALTER TABLE ops.events RENAME COLUMN "noted_at" TO "seen_at"', True)
    kind = ChangedColumn().make(None, {"target": "events", "before_ref": "seen_at timestamp with time zone", "after_ref": "seen_at text"})
    assert kind.sql == 'ALTER TABLE events ALTER COLUMN "seen_at" TYPE timestamp with time zone USING "seen_at"::timestamp with time zone'
    for wrong in ({"before_ref": None}, {"after_ref": "text, DROP"}, {"before_ref": "seen_at int); DROP TABLE x"}, {"target": "events; DROP TABLE x"}, {"after_ref": "seen_at"}):
        assert ChangedColumn().make(None, change | wrong) is None


def test_versions_are_read_from_text():
    assert [version_in(text) for text in ("v12", 3, "version 7 (new)", None, "first")] == [12, 3, 7, None, None]


def test_the_postgres_way_escapes_percent_signs_by_itself():
    class Tiny(SqlCompany):
        name, title, schemas = "tiny", "Tiny", ["ops", "build"]
        default_url = ""
        number = TheNumber("n", "N", step="s", sql="SELECT day, n AS value FROM s")
        records = Records("rows", good="good", bad="bad", sql="SELECT * FROM r WHERE name LIKE 'a%'")
        steps, runs, changes = Steps("SELECT 1"), Runs("SELECT 1"), Changes("SELECT 1")
        copies = {"r": Copy()}
        undo = [Setting("limits", "n", {"k": "k"})]
    tiny = Tiny.__new__(Tiny)
    assert "LIKE 'a%%'" in tiny.record_results_sql() and tiny.record_results_sql().endswith("WHERE day = %s")
    assert "LIKE 'a%'" in tiny.metric_sql("counted_pct")        # this one runs without a parameter
    assert Tiny.schemas() == ["ops", "build"] and tiny.undo({"layer": "config", "k": None}, [date(2030, 1, 1)])[0] is None


def test_the_check_says_what_to_write_for_each_missing_part(tmp_path):
    from faultline.connect import KINDS, check_connection
    from faultline.hints import HINTS
    make("normal", tmp_path / "shop.duckdb")
    found = check_connection(ShortShop, str(tmp_path / "shop.duckdb"), "postgresql://nobody@127.0.0.1:1/none")
    state = {item.name: item for item in found.items}
    assert found.can_start and state["Test run in the sandbox"].state == "ready", state["Test run in the sandbox"].text
    assert state["The number"].hint is None and "Published(" in state["The number as first published"].hint.example
    assert set(state) == set(HINTS) - {"The parts of the connector"} and {f"Earlier versions of {words}" for words in KINDS.values()} <= set(HINTS)      # no part without a hint


def test_doing_what_the_hint_for_settings_says_makes_the_part_ready(tmp_path):
    from faultline.connect import earlier_versions
    from faultline.connect import Missing

    class WithSetting(ShortShop):
        undo = [Setting("limits", "closes_at", {"place": "place"})]
    make("normal", tmp_path / "shop.duckdb")
    with ShortShop(str(tmp_path / "shop.duckdb")) as shop, pytest.raises(Missing):
        earlier_versions(shop, "config")
    with WithSetting(str(tmp_path / "shop.duckdb")) as shop:
        assert earlier_versions(shop, "config").startswith("Kept.") and earlier_versions(shop, "code").startswith("Kept.")


def test_the_check_names_the_part_that_cannot_be_read_and_not_another_one(tmp_path):
    from faultline.connect import check_connection

    class Broken(ShortShop):
        runs = Runs("SELECT run_no AS run FROM your_table")
        steps = Steps("SELECT step, version FROM sql_versions")
    make("normal", tmp_path / "shop.duckdb")
    first = check_connection(Broken, str(tmp_path / "shop.duckdb"), "postgresql://nobody@127.0.0.1:1/none").items[1]
    assert first.name == "The parts of the connector" and first.state == "missing"
    assert "`runs`" in first.text and "your_table" in first.text and "`steps` has no column sql" in first.text and "`number`" not in first.text and first.hint


def test_a_kind_of_change_that_we_do_not_know_stops_nothing_and_the_check_says_it(tmp_path):
    from faultline.connect import change_log

    class OtherWords(ShortShop):
        changes = Changes("""SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at FROM releases
UNION ALL SELECT 'X-1', 'website', 'opening text', 'New words', 'a', 'b', max(went_live) FROM releases""")
    make("proven", tmp_path / "shop.duckdb")
    with OtherWords(str(tmp_path / "shop.duckdb")) as shop:
        assert "website" in change_log(shop, {"day": DAY})
        run = investigate(shop, "revenue", folder=tmp_path / "runs")
    assert run.verdict.verdict == "PROVEN" and "X-1" in {s.change_ref for s in run.suspects} and "X-1" not in {s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids}
