"""Step 1 is done when these pass. They reset the Mini FedEx data."""
import os

import psycopg
import pytest
from pydantic import ValidationError

from faultline.formats import Verdict
from injector import faults
from mini_fedex import generate, pipeline, settings

READER_URL = os.getenv("PLATFORM_DB_URL", "postgresql://faultline_reader:reader@127.0.0.1:5434/platform")


def on_time_today(fault: str | None) -> float:
    with settings.connect() as conn:
        generate.generate(conn)
        pipeline.deploy_all(conn)
        if fault:
            faults.inject(conn, fault)
        pipeline.run(conn)
        return float(pipeline.daily(conn, 1)[0][2])


def test_only_both_changes_together_break_the_number():
    healthy = on_time_today(None)
    assert healthy > 95
    assert on_time_today("merge_only") == healthy
    assert on_time_today("cleanup_only") == healthy
    assert on_time_today("station_merge") < healthy - 5


@pytest.mark.parametrize("statement", [
    "DELETE FROM platform.shipments",
    "UPDATE platform.raw_scans SET station_code = 'X'",
    "DROP TABLE platform.on_time_daily",
    "CREATE TABLE platform.sneaky (x int)",
])
def test_faultline_login_cannot_write(statement):
    on_time_today(None)
    with psycopg.connect(READER_URL) as conn:
        assert conn.execute("SELECT count(*) FROM platform.on_time_daily").fetchone()[0] > 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_verdict_must_be_honest():
    with pytest.raises(ValidationError):
        Verdict(verdict="PROVEN")
    with pytest.raises(ValidationError):
        Verdict(verdict="INSUFFICIENT_EVIDENCE")
