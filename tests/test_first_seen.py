"""A pipeline that builds every day again can make all days wrong together. Then today looks normal beside its own past.

FAULTLINE keeps the number of each day as it first saw it, in its own folder, when the company keeps none. On the shop's DuckDB file."""
import json

import pytest

from faultline.connectors.duck import Database
from faultline.fixes import propose
from faultline.investigate import investigate
from tests.shop import DAY, LINES, LINES_SMALL, NIGHT, PAID, PAID_SHORT, Shop, make

pytest.importorskip("duckdb")
A_BIT_LESS = LINES.replace("quantity * price AS", "CASE WHEN country = 'NL' AND quantity = 1 THEN 0 ELSE quantity * price END AS")
OLD_DAYS_WRONG = PAID.replace("p.state IN ('paid', 'settled')", f"p.state = 'paid' OR p.state = 'settled' AND l.ordered_on = DATE '{DAY}'")
STEPS = ("order_lines", "order_payment", "daily_revenue")


class Pipeline:
    """A shop whose pipeline builds every day again in each run."""

    def __init__(self, folder):
        self.file, self.runs, self.number = folder / "shop.duckdb", folder / "runs", 2
        make("normal", self.file)

    def run(self, step=None, body=None, only=None):
        self.number += 1
        at = NIGHT.replace(hour=2 + self.number)
        with Database(str(self.file), None, read_only=False) as db:
            db.execute("SET search_path = 'shop'")
            if body:
                version = db.execute("SELECT max(version) FROM sql_versions WHERE step = %s", (step,)).fetchone()[0] + 1
                db.execute("INSERT INTO sql_versions VALUES (%s, %s, %s)", (step, version, body))
                db.execute("INSERT INTO releases VALUES (%s, 'code', %s, %s, %s, %s, %s)", (f"REL-{50 + self.number}", step, f"Change {self.number} of {step}", str(version - 1), str(version), at))
            for name in STEPS:
                version, sql = db.execute("SELECT version, body FROM sql_versions WHERE step = %s ORDER BY version DESC LIMIT 1", (name,)).fetchone()
                where = f" WHERE ordered_on = DATE '{only}'" if only else ""
                db.execute(f"DELETE FROM {name}{where}")
                db.execute(f"INSERT INTO {name} SELECT * FROM ({sql}){where}")
                db.execute("INSERT INTO runs VALUES (%s, %s, %s, 'success', %s, %s, NULL)", (name, self.number, version, at, at))

    def look(self):
        with Shop(str(self.file)) as shop:
            return investigate(shop, "revenue", folder=self.runs)

    def saved(self) -> dict:
        return json.loads((self.runs / "numbers" / "shop.json").read_text(encoding="utf-8"))["revenue"]


@pytest.fixture
def shop(tmp_path):
    pipeline = Pipeline(tmp_path)
    pipeline.run()
    assert pipeline.look().detection.status == "normal"
    return pipeline


def test_the_numbers_are_kept_without_any_help_of_the_connector(shop):
    assert len(shop.saved()) > 50 and DAY.isoformat() in shop.saved() and not hasattr(Shop, "published_history")
    before = shop.saved()
    shop.run("order_payment", PAID_SHORT)
    shop.look()
    assert shop.saved() == before                       # the first number stays, whatever comes later


def test_a_rebuild_that_makes_every_day_wrong_is_an_incident_and_its_repair_is_not(shop):
    shop.run("order_payment", PAID_SHORT)
    wrong = shop.look()
    found = wrong.detection
    assert found.status == "incident" and found.day == DAY and found.actual < .8 * found.expected
    assert len(found.changed_days) > 50 and "when FAULTLINE first saw them" in found.past_check
    assert wrong.verdict.verdict == "PROVEN" and [s.target for s in wrong.suspects if s.suspect_id in wrong.verdict.cause_ids] == ["order_payment"]
    with Shop(str(shop.file)) as connector:
        assert propose(connector, wrong).chosen().step == "order_payment"       # the check of a fix knows the first numbers too
    shop.run("order_payment", PAID)
    repaired = shop.look()
    assert repaired.detection.status == "normal" and not repaired.detection.changed_days and not repaired.detection.warning


def test_a_small_move_of_the_past_is_said_and_is_no_incident(shop):
    shop.run("order_lines", LINES_SMALL)
    report = shop.look()
    assert report.detection.status == "normal" and report.story.headline == "Revenue is normal, but past days have changed"
    many = len(report.detection.changed_days)
    assert many > 40 and f"{many} of " in report.detection.warning and "They moved by -" in report.detection.warning and "EUR" in report.detection.warning


def test_many_old_days_that_moved_far_are_an_incident_although_the_newest_is_right(shop):
    shop.run("order_payment", OLD_DAYS_WRONG)
    report = shop.look()
    found = report.detection
    assert found.status == "incident" and found.day < DAY and found.moved_from == found.expected > found.actual
    assert report.verdict.verdict == "PROVEN" and "when FAULTLINE first saw it" in found.warning
    with Shop(str(shop.file)) as connector:
        assert propose(connector, report).chosen()
    again = shop.look()                                 # the same old days are not a new incident at every run
    assert again.detection.status == "normal" and "past days have changed" in again.story.headline
    shop.run("order_payment", PAID)
    assert shop.look().story.headline == "Revenue is normal"


def test_the_newest_day_that_moved_far_is_an_incident_also_inside_the_normal_range(shop):
    shop.run("order_lines", A_BIT_LESS, only=DAY)
    report = shop.look()
    found = report.detection
    assert found.status == "incident" and found.day == DAY and found.moved_from and not found.changed_days
    assert report.verdict.verdict == "PROVEN"


def test_a_wrong_number_is_never_kept_as_the_first_one(tmp_path):
    shop = Pipeline(tmp_path)
    make("also", shop.file)
    assert shop.look().detection.status == "incident" and not (shop.runs / "numbers").exists()
    shop.run("order_payment", PAID, only=DAY)
    half = shop.look()                                  # normal again, but a smaller mistake is still there
    assert half.detection.status == "normal" and not (shop.runs / "numbers").exists()
    shop.run("order_lines", LINES, only=DAY)
    assert shop.look().detection.status == "normal" and len(shop.saved()) > 50


def test_a_broken_file_of_first_numbers_stops_nothing(shop):
    (shop.runs / "numbers" / "shop.json").write_text("{half", encoding="utf-8")
    assert shop.look().detection.status == "normal"
