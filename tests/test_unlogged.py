"""SQL that somebody changed without a line in the change log. A short connector says every version and every run, so FAULTLINE finds it by itself."""
import pytest

from faultline.connectors.duck import Database
from faultline.investigate import investigate
from tests.short_shop import ShortShop
from tests.shop import make

pytest.importorskip("duckdb")


def look(tmp_path, case, *sql):
    file = tmp_path / "shop.duckdb"
    make(case, file)
    with Database(str(file), None, read_only=False) as db:
        db.execute("SET search_path = 'shop'")
        for command in sql:
            db.execute(command)
    with ShortShop(str(file)) as shop:
        return investigate(shop, "revenue", folder=tmp_path / "runs")


def test_the_missing_version_is_a_suspect_and_the_proven_cause(tmp_path):
    report = look(tmp_path, "proven", "DELETE FROM releases WHERE ref = 'REL-33'")
    found = next(s for s in report.suspects if s.target == "order_payment")
    assert "nobody logged this" in found.summary and "Paid or unpaid" in found.summary and found.before_ref == "1" and found.after_ref == "2"
    assert report.verdict.verdict == "PROVEN" and report.verdict.cause_ids == [found.suspect_id]


def test_a_logged_version_is_listed_once(tmp_path):
    report = look(tmp_path, "separate")
    assert sorted(s.change_ref for s in report.suspects if s.layer == "code") == ["REL-33", "REL-34"]


@pytest.mark.parametrize("entry", ["UPDATE releases SET before_ref = NULL, after_ref = NULL WHERE ref = 'REL-33'", "UPDATE releases SET target = 'shop.order_payment' WHERE ref = 'REL-33'",
                                   "UPDATE releases SET after_ref = 'v2' WHERE ref = 'REL-33'"])
def test_a_log_entry_in_other_words_is_still_the_log_entry(tmp_path, entry):
    assert not any("nobody logged" in s.summary for s in look(tmp_path, "proven", entry).suspects)


def test_the_first_known_run_says_nothing_about_when_a_version_came(tmp_path):
    """The company keeps only its newest runs, so nobody can tell that version 2 is new."""
    report = look(tmp_path, "proven", "DELETE FROM releases WHERE ref = 'REL-33'", "DELETE FROM runs WHERE run_no = 1")
    assert not any("nobody logged" in s.summary for s in report.suspects)


def test_a_version_that_never_ran_is_no_suspect(tmp_path):
    report = look(tmp_path, "proven", "INSERT INTO sql_versions VALUES ('order_lines', 2, 'SELECT 1')")
    assert not any("nobody logged" in s.summary for s in report.suspects)
