"""Connection details and fixed demo dates for Mini FedEx."""
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg

# The pipeline's own login. FAULTLINE must never use this one.
PIPELINE_URL = os.getenv("PIPELINE_DB_URL", "postgresql://pipeline:pipeline@127.0.0.1:5434/platform")

MODELS_DIR = Path(__file__).parent / "models"
MODEL_ORDER = ["stg_scans", "int_journey", "fct_on_time", "on_time_daily"]

TODAY = date(2027, 1, 12)         # fixed, so every run gives the same result
HISTORY_DAYS = 57                 # today plus eight weeks, so detection can compare weekdays
PARCELS_PER_DAY = 2000


def day_start(day: date) -> datetime:
    """Midnight UTC, which is early evening the day before in Chicago."""
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def first_day() -> date:
    return TODAY - timedelta(days=HISTORY_DAYS - 1)


def connect() -> psycopg.Connection:
    # More memory for sorting. Without it, each run writes its sorts to disk and takes about twice as long.
    return psycopg.connect(PIPELINE_URL, options="-c search_path=platform -c work_mem=64MB -c jit=off", connect_timeout=5)
