"""The short connector in docs/examples is a real one: it fits in 48 lines, and each of its queries runs on tables like those of the company.

`python -m bench.tadam_short` compares it with the full connector on the company itself."""
import psycopg
import pytest

from bench.tadam_short import FILE, short
from faultline.sandbox import SANDBOX_URL

TABLES = """
CREATE TEMP TABLE change_log (change_id text, summary text, before_value text, after_value text, changed_at timestamptz, area text, target text);
CREATE TEMP TABLE station_code_map (old_code text, new_code text);
CREATE TEMP TABLE settings_history (item text, setting text, valid_from timestamptz, old_value text, new_value text);
CREATE TEMP TABLE services (service_code text, name text);
CREATE TEMP TABLE parcels (promise_date date, tracking_no text, dest_station text, service_code text);
CREATE TEMP TABLE delivery_results (tracking_no text, delivered_at timestamptz, delivery_station text, on_time boolean);
CREATE TEMP TABLE step_versions (step text, version integer, sql_text text);
CREATE TEMP TABLE runs (run_id integer, started_at timestamptz, business_date date);
CREATE TEMP TABLE step_runs (run_id integer, step text, version integer, status text, started_at timestamptz, finished_at timestamptz);
CREATE TEMP TABLE published_results (day date, run_id integer, on_time_pct numeric);
CREATE TEMP TABLE daily_on_time (day date, on_time_pct numeric);
INSERT INTO change_log VALUES ('CH-1', 'New SQL', 'v1', 'v2', '2030-01-08 10:00+00', 'pipeline', 'delivery_results'), ('CH-2', 'One station', 'A', 'B', '2030-01-08 11:00+00', 'station', 'B');
INSERT INTO station_code_map VALUES ('A', 'B');"""


@pytest.fixture
def company():
    with psycopg.connect(SANDBOX_URL) as conn:
        conn.execute(TABLES)
        connector = short().__new__(short())
        connector.conn = conn
        yield connector
        conn.rollback()


def test_it_is_as_short_as_the_guide_says():
    assert len(FILE.read_text(encoding="utf-8").splitlines()) <= 48


def test_every_query_runs_and_has_the_columns_that_are_needed(company):
    assert company.broken_parts() == []


def test_one_word_of_the_change_log_becomes_the_right_kind_of_change(company):
    rows = company.conn.execute(f"SELECT ref, layer, target FROM ({company.said['changes'].sql}) c ORDER BY ref").fetchall()
    assert rows == [("CH-1", "code", "delivery_results"), ("CH-2", "network", "scans.station_code B")]
