"""Connection details and fixed demo dates for Demo Courier, a fictional company."""
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg

# The platform's own login. FAULTLINE must never use this one.
OWNER_URL = os.getenv("COURIER_OWNER_URL", "postgresql://courier_owner:courier_owner@127.0.0.1:5436/courier")

FOLDER = Path(__file__).parent
STEPS = ["clean_taps", "first_visits", "visit_results", "first_visit_daily"]     # in the order they run

TODAY = date(2027, 3, 18)       # fixed, so every run gives the same result
HISTORY_DAYS = 57               # today plus eight weeks
PARCELS_PER_DAY = 2000


def midnight(day: date) -> datetime:
    """Demo Courier works in UTC everywhere."""
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def days() -> list[date]:
    """Every day with data, oldest first."""
    return [TODAY - timedelta(days=n) for n in range(HISTORY_DAYS - 1, -1, -1)]


def step_sql(step: str) -> str:
    return (FOLDER / "steps" / f"{step}.sql").read_text(encoding="utf-8")


def connect() -> psycopg.Connection:
    return psycopg.connect(OWNER_URL, options="-c search_path=courier", connect_timeout=5)
