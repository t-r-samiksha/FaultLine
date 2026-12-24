"""Phase 7: Demo Courier's website. These reset Demo Courier and leave it healthy."""
import threading
import time
import urllib.error
import urllib.request

import psycopg
import pytest
import uvicorn

from demo_courier import generate, pipeline, settings
from demo_courier_site import data, pages
from demo_courier_site.__main__ import app
from injector import demo_courier_faults as faults


@pytest.fixture(scope="module")
def site():
    with settings.connect() as conn:
        generate.generate(conn)
        pipeline.run(conn)
        data.make_login(conn)
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]

    def get(path: str) -> tuple[int, str]:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as answer:
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()
    yield get
    server.should_exit = True
    thread.join()


def main_number(day=settings.TODAY) -> str:
    with settings.connect() as conn:
        return str(conn.execute("SELECT first_visit_pct FROM first_visit_daily WHERE visit_on = %s", (day,)).fetchone()[0])


def test_the_login_can_only_read(site):
    with psycopg.connect(data.SITE_URL, options="-c search_path=courier") as conn:
        for change in ("DELETE FROM bookings", "INSERT INTO depots VALUES (99, 'x')", "UPDATE rule_history SET value = 'no'", "CREATE TABLE courier.x (a int)"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(change)
            conn.rollback()


def test_track_shows_what_happened_to_one_parcel(site):
    status, text = site("/track")
    assert status == 200 and "Fictional demo company" in text
    corrected = next(x["parcel_ref"] for x in data.examples() if x["corrected"])
    status, text = site(f"/track?parcel={corrected.lower()}")
    assert status == 200 and "The driver corrected this" in text and "Van " in text and corrected in text
    status, text = site("/track?parcel=%3Cscript%3Ealert(1)%3C/script%3E")
    assert status == 404 and "<script>alert" not in text.lower() and "&lt;SCRIPT&gt;" in text


def test_ops_is_healthy_then_shows_the_drop_after_a_fault(site, tmp_path, monkeypatch):
    healthy = main_number()
    status, text = site("/ops")
    assert status == 200 and f"<b>{healthy}%</b>" in text and "today is low" not in text
    assert text.count('class="door missed"') == 100 - round(float(healthy)) and "No failed steps" in text
    monkeypatch.setattr(faults, "ANSWER", tmp_path / "answer.json")
    with settings.connect() as conn:
        faults.inject(conn, "double_tap")
        pipeline.run(conn)
    broken = main_number()
    status, text = site("/ops")
    assert float(broken) < float(healthy) - 5 and f"<b>{broken}%</b>" in text and "today is low" in text
    assert "No failed steps" in text and all(town in text for town in generate.DEPOTS.values())
    with settings.connect() as conn:
        generate.generate(conn)
        pipeline.run(conn)


def test_a_reset_shows_a_clear_message(site):
    with settings.connect() as conn:
        conn.execute("LOCK TABLE first_visit_daily IN ACCESS EXCLUSIVE MODE")
        status, text = site("/ops")
        conn.rollback()
    assert status == 503 and "New numbers are being prepared" in text


def test_empty_and_failed_runs_have_words():
    assert pages.summary([]) == "The pipeline has not run yet."
    assert "Nobody was home" in pages.track_start([{"parcel_ref": "DC1", "corrected": False, "outcome": "NOBODY_HOME"}])
