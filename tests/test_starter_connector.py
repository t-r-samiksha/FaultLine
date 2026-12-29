"""The starter connector (faultline/connectors/starter.py) on the shop that it is written for. This builds a tiny platform, breaks it in a known way, and checks four things:
the connection, a healthy day, a known fault with the right cause, and that the platform's data did not change.

READER_URL is the read-only login. The tiny shop is a schema of its own in the test database."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from faultline.connect import check_connection
from faultline.connectors.postgres import PostgresConnector
from faultline.connectors.starter import Connector as StarterConnector
from faultline.investigate import investigate
import fleet
from fleet import READER_URL

GOOD = "SELECT order_no, ordered_on, shipped_at::date <= ordered_on AS same_day FROM orders"
BAD = "SELECT order_no, ordered_on, shipped_at + interval '6 hours' < ordered_on + 1 AS same_day FROM orders"
DAILY = "SELECT ordered_on, count(*) AS orders, round(100.0 * avg(same_day::int), 1) AS same_day_pct FROM order_results GROUP BY 1"
STEPS = ["order_results", "daily"]

# Ten weeks of 200 orders a day. Five of each day's orders are shipped the next day. The clock of this shop is UTC.
SHOP = f"""
DROP SCHEMA IF EXISTS shop CASCADE; CREATE SCHEMA shop; SET search_path = shop; SET timezone = 'UTC';
CREATE TABLE orders AS SELECT 'O' || d || '-' || n AS order_no, date '2030-01-01' + d AS ordered_on,
  (date '2030-01-01' + d) + interval '7 hours' AS ordered_at,
  CASE WHEN n %% 20 = 0 THEN 'priority' ELSE 'normal' END AS tier, 'W' || n %% 4 AS warehouse,
  (date '2030-01-01' + d) + CASE WHEN n <= 5 THEN interval '30 hours' ELSE interval '9 hours' + n * interval '3 minutes' END AS shipped_at
  FROM generate_series(0, 69) d, generate_series(1, 200) n;
CREATE TABLE sql_versions (step text, version int, body text);
CREATE TABLE runs (run_no int, step text, version int, status text, started_at timestamptz, finished_at timestamptz, message text);
CREATE TABLE releases (ref text, layer text, target text, summary text, before_ref text, after_ref text, went_live timestamptz);
"""


def run_shop(conn) -> None:
    """The shop's own pipeline: the newest SQL of each step, in order."""
    number = conn.execute("SELECT coalesce(max(run_no), 0) + 1 FROM runs").fetchone()[0]
    for step in STEPS:
        version, body = conn.execute("SELECT version, body FROM sql_versions WHERE step = %s ORDER BY version DESC LIMIT 1", (step,)).fetchone()
        conn.execute(f"DROP TABLE IF EXISTS {step} CASCADE")
        conn.execute(f"CREATE TABLE {step} AS {body}")
        conn.execute("INSERT INTO runs VALUES (%s, %s, %s, 'success', '2030-03-11 22:00Z', '2030-03-11 22:05Z', NULL)", (number, step, version))
    conn.execute("GRANT USAGE ON SCHEMA shop TO faultline_reader; GRANT SELECT ON ALL TABLES IN SCHEMA shop TO faultline_reader")


@pytest.fixture
def shop():
    with fleet.connect() as conn:
        conn.execute(SHOP.replace("%%", "%"))
        conn.cursor().executemany("INSERT INTO sql_versions VALUES (%s, 1, %s)", [("order_results", GOOD), ("daily", DAILY)])
        run_shop(conn)
        conn.commit()
        yield conn
        conn.rollback()
        conn.execute("DROP SCHEMA shop CASCADE")


def contents(conn) -> dict:
    names = [n for n, in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'shop'")]
    return {n: conn.execute(f"SELECT count(*), sum(hashtextextended(t::text, 0)) FROM shop.{n} t").fetchone() for n in names}


def look(folder):
    with StarterConnector(READER_URL) as connector:
        return investigate(connector, connector.main_metric, folder)


def test_the_connection_and_a_healthy_day(shop, tmp_path):
    found = check_connection(StarterConnector, READER_URL)
    assert found.can_start and found.best[0] == "PROVEN for changes of SQL"
    assert look(tmp_path).detection.status == "normal"


def test_a_known_fault_is_proven_and_the_data_stays_the_same(shop, tmp_path):
    shop.execute("INSERT INTO sql_versions VALUES ('order_results', 2, %s)", (BAD,))
    shop.execute("INSERT INTO releases VALUES ('R-1', 'code', 'order_results', 'Count the time zone of the buyer', '1', '2', '2030-03-11 09:00Z'), "
                 "('R-2', 'infra', 'web server', 'More memory', NULL, NULL, '2030-03-11 10:00Z')")
    shop.execute("UPDATE orders SET shipped_at = ordered_on + interval '20 hours' WHERE ordered_on = '2030-03-11' AND warehouse = 'W1'")
    run_shop(shop)
    shop.commit()
    before = contents(shop)
    run = look(tmp_path)
    assert run.verdict.verdict == "PROVEN"
    assert [s.change_ref for s in run.suspects if s.status == "cause"] == ["R-1"]
    assert run.impact.available and contents(shop) == before


def test_a_login_that_can_write_is_refused(shop):
    with pytest.raises(Exception, match="read-only"):
        StarterConnector(fleet.OWNER_URL)


def test_a_skipped_step_without_a_start_time_does_not_stop_the_watcher():
    """After a failed step the next one never starts, so many companies leave its time empty."""
    class Rows:
        description = [SimpleNamespace(name=name) for name in ("step", "status", "started_at")]
        def fetchall(self):
            return [("load", "failed", datetime(2030, 1, 8, 5, tzinfo=timezone.utc)), ("daily", "skipped", None)]
    class Company(PostgresConnector):
        newest_run_sql, ended = "", {"success", "failed", "skipped"}
    run = Company._read_last_run(SimpleNamespace(execute=lambda _: Rows()))
    assert run.finished and run.at == datetime(2030, 1, 8, 5, tzinfo=timezone.utc)
