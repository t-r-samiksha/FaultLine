"""The demo company's website. These reset the Mini FedEx data. FAULTLINE is a real one, with its own empty folder."""
import http.client
import random
import re
import threading
import time
from html import unescape
from types import SimpleNamespace
from urllib.parse import urlencode

import psycopg
import pytest
import uvicorn

from faultline.connectors.mini_fedex import READER_URL
from injector import faults
from mini_fedex import healthy, pipeline, publish, settings
from mini_fedex_site import data, work as work_module
from mini_fedex_site.__main__ import app
from mini_fedex_site.work import work
from test_api import TOKEN, Api, wait_for


class Site:
    """The website on a real local server. It sends what a browser sends from the site's own pages, and follows no redirect."""

    def start(self) -> None:
        self.server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
        threading.Thread(target=self.server.run, daemon=True).start()
        wait_for(lambda: self.server.started)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def ask(self, method: str, path: str, data: dict | None = None, headers: dict | None = None) -> SimpleNamespace:
        line = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        line.request(method, path, urlencode(data or {}) if method == "POST" else None,
                     {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/x-www-form-urlencoded"} | (headers or {}))
        answer = line.getresponse()
        return SimpleNamespace(status_code=answer.status, text=answer.read().decode())

    def get(self, path, **more):
        return self.ask("GET", path, **more)

    def post(self, path, **more):
        return self.ask("POST", path, **more)


ours = Site()


def ready() -> None:
    wait_for(lambda: not work.busy, 120)
    assert not work.error, work.error


def reset() -> None:
    assert ours.post("/controls/healthy").status_code == 303
    ready()


@pytest.fixture(scope="module", autouse=True)
def healthy_day():
    ours.start()
    with settings.connect() as conn:
        healthy.build(conn)
        pipeline.run(conn)
    yield
    ours.server.should_exit = True


def words(path: str, status: int = 200) -> str:
    answer = ours.get(path)
    assert answer.status_code == status, answer.text[:300]
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", answer.text)).split())


def contents() -> dict:
    """A fingerprint of every table, without the times of the clock."""
    found = {}
    with settings.connect() as conn:
        for table in list(healthy.TODAYS) + healthy.SMALL + publish.PUBLISHED + settings.MODEL_ORDER:
            columns = [c for c, in conn.execute("SELECT attname FROM pg_attribute WHERE attrelid = to_regclass(%s) AND attnum > 0 AND NOT attisdropped", (table,))
                       if c not in ("started_at", "finished_at", "published_at")]
            found[table] = conn.execute(f"SELECT count(*), sum(hashtextextended(ROW({', '.join(columns)})::text, 0)::numeric) FROM {table}").fetchone()
    return found


def break_it(tell) -> None:
    def both(conn) -> None:
        faults.merge_stations(conn, "CHG-001", random.Random(1))
        faults.clean_up_sql(conn, "CHG-002", random.Random(1))
    work_module.run_pipeline(tell, both)


def test_every_page_opens_and_carries_the_footer():
    for path in ("/", "/track", "/parcels", "/pipeline", "/controls"):
        assert "Demo company, synthetic data" in words(path) and "fedex" not in words(path).lower()
    assert "96.4%" in words("/") and "clearly lower" not in words("/")
    assert "not part of the company's product" in words("/controls")


def test_text_from_a_visitor_is_only_text():
    answer = ours.get("/track?parcel=%3Cscript%3Ealert(1)%3C/script%3E")
    assert answer.status_code == 404 and "<script>alert" not in answer.text.lower() and "&lt;SCRIPT&gt;" in answer.text


@pytest.mark.parametrize("headers", [{"Origin": ""}, {"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:8000"}])
def test_another_website_cannot_press_our_buttons(headers):
    for path in ("/parcels/book", "/parcels/scan", "/pipeline/run", "/pipeline/patch", "/controls/healthy"):
        assert ours.post(path, headers=headers).status_code == 403
        assert ours.get(path).status_code == 405
    assert not work.busy
    assert ours.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_booking_and_scanning_count_in_the_real_number_and_a_reset_is_exact():
    before = contents()
    assert "20 of 20 bookings left" in words("/parcels") and "0.05 points" in words("/parcels") and "About 40 late ones" in words("/parcels")
    assert ours.post("/parcels/book", data={"hub": "MEM", "station": "S01", "healthcare": "yes"}).status_code == 303
    number = data.bookings()[0]["tracking_no"]
    assert "Not counted yet" in words(f"/track?parcel={number}")

    def scan(event, at, status=303):
        answer = ours.post("/parcels/scan", data={"parcel": number, "event": event, "at": at})
        assert answer.status_code == status, answer.text
        return answer.text
    assert "next scan of this parcel is: Left the hub" in scan("DELIVERED", "09:00", 409)
    scan("HUB_DEPARTED", "04:00")
    assert "later than the one before" in scan("OUT_FOR_DELIVERY", "03:00", 409)
    scan("OUT_FOR_DELIVERY", "09:00")
    assert "The day ends" in scan("DELIVERED", "18:00", 409) and "Give the scan a time" in scan("DELIVERED", "noon", 409)
    scan("DELIVERED", "12:30")
    assert "has all its scans" in scan("DELIVERED", "12:40", 409)
    story = data.track_examples()["story"]
    assert "Only a parcel that was booked" in ours.post("/parcels/scan", data={"parcel": story, "event": "DELIVERED", "at": "11:00"}).text

    assert ours.post("/pipeline/run").status_code == 303
    ready()
    assert "Late" in words(f"/track?parcel={number}") and "at 12:30" in words(f"/track?parcel={number}")
    assert "of 2,001 parcels" in words("/")
    with settings.connect() as conn:            # two runs on the same day, in the right order
        ends = conn.execute("SELECT min(started_at), max(finished_at) FROM job_runs WHERE started_at::date = %s "
                            "GROUP BY (run_id - 1) / 4 ORDER BY 1", (settings.TODAY,)).fetchall()
    assert len(ends) == 2 and ends[0][1] < ends[1][0]

    for _ in range(data.BOOKING_LIMIT - 1):
        assert ours.post("/parcels/book", data={"hub": "IND", "station": "S02"}).status_code == 303
    assert "bookings of today are used" in ours.post("/parcels/book", data={"hub": "IND", "station": "S02"}).text
    reset()
    assert contents() == before


def test_a_reset_is_exact_after_every_kind_of_fault():
    before = contents()
    pick = random.Random(4)
    with settings.connect() as conn:
        for n, step in enumerate((faults.merge_stations, faults.clean_up_sql, faults.hub_storm, faults.fast_clock, faults.resend_batch,
                                  faults.keep_newest_copy, faults.new_scan_code, faults.wrong_timezone, faults.revoke_permission, faults.rename_column)):
            if step in (faults.revoke_permission, faults.rename_column):
                pipeline.run(conn)      # first something to publish, then the change that stops the pipeline
            step(conn, f"CHG-{n:03d}", pick)
        pipeline.run(conn)
    assert contents() != before
    reset()
    assert contents() == before


def test_faultline_cannot_read_the_healthy_copy():
    with psycopg.connect(READER_URL) as conn:
        for table in ("raw_scans", "deployed_models", "published_results"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM {healthy.PRIVATE}.{table} LIMIT 1")
            conn.rollback()
        assert not conn.execute("SELECT has_schema_privilege(%s, 'USAGE')", (healthy.PRIVATE,)).fetchone()[0]


def test_the_story_of_one_parcel_with_one_alert_and_one_investigation(tmp_path, monkeypatch):
    """Healthy, broken, alert, one proven investigation, approved patch deployed on the website, on time again."""
    story = data.track_examples()["story"]
    assert "On time" in words(f"/track?parcel={story}")
    scans = words(f"/track?parcel={story}").split("Journey")[1]
    with Api(tmp_path) as api:
        wait_for(lambda: [r for r in api.get("/incidents")["items"] if r["status"] == "closed_false_alarm"], 60)
        monkeypatch.setattr(work_module, "FAULTLINE", f"http://127.0.0.1:{api.port}")
        monkeypatch.setenv("MONITOR_TOKEN", TOKEN)
        assert work.start("Two changes", break_it)
        ready()
        incident = work.alert["incident"]
        assert incident and f"FAULTLINE has the alert: {incident}" in words("/")
        dashboard = words("/")
        assert "clearly lower than usual" in dashboard and "87.7% today" in dashboard and "Failed jobs: 0" in dashboard
        page = words(f"/track?parcel={story}")
        assert "Late" in page and "by 12:00" in page and "Used by the pipeline 10:30" in page
        assert page.split("Journey")[1].replace("S70", "S07").replace("S08", "S07") == scans.replace("S08", "S07")      # nothing about the delivery changed

        wait_for(lambda: api.get(f"/incidents/{incident}")["status"] == "verdict_ready", 120)
        assert api.get(f"/incidents/{incident}")["verdict"]["verdict"] == "PROVEN"
        time.sleep(1)                           # the watcher looks five times a second here
        assert len(api.get("/incidents")["items"]) == 2, "the alert and the watcher must share one investigation"

        path = f"/incidents/{incident}"
        package = api.ask(f"{path}/package", {})[1]
        fix = next(f for f in package["fixes"] if f["fix_id"] == package["recommended"])
        assert api.ask(f"{path}/decision", {"decision": "approve", "package_version": 1, "name": "Asha", "patch_sha256": fix["patch_sha256"]})[0] == 200
        assert ours.post("/pipeline/patch", data={"patch": "hello"}).status_code == 303
        wait_for(lambda: not work.busy, 60)
        assert "not a patch" in work.error and "87.7%" in words("/")
        with api.open(f"{path}/package/patch") as answer:
            patch = answer.read().decode()
        ours.post("/pipeline/patch", data={"patch": patch.replace("\n", "\r\n")})       # as a browser sends it
        ready()
        assert "96.4%" in words("/") and "clearly lower" not in words("/") and work.alert is None
        assert "On time" in words(f"/track?parcel={story}")
        wait_for(lambda: api.get(path)["fix"] == "resolved", 60)          # FAULTLINE saw it by itself. Nobody pressed anything there
        assert all(check["passed"] for check in api.get(f"{path}/verification")["checks"].values())
        assert "Applied an approved patch" in words("/pipeline")
    reset()


def test_two_patches_never_share_a_change_id():
    from faultline.fixes import make_patch
    from mini_fedex import apply_patch
    with settings.connect() as conn:
        for step in ("fct_on_time", "stg_scans"):
            before = conn.execute("SELECT sql_text FROM deployed_models WHERE model = %s ORDER BY version DESC LIMIT 1", (step,)).fetchone()[0]
            apply_patch.apply_patch(conn, make_patch(step, before, before + "-- checked\n"))
        made = conn.execute("SELECT change_id, effective_at, recorded_at FROM change_log WHERE change_id LIKE 'FIX-%' ORDER BY recorded_at").fetchall()
        assert len({m[0] for m in made}) == 2 and made[0][2] < made[1][2]
        assert made[0][1] > conn.execute("SELECT max(finished_at) FROM job_runs").fetchone()[0]
        conn.rollback()


def test_a_failed_run_shows_no_number_and_only_one_thing_runs_at_a_time():
    def rename(conn) -> None:
        conn.execute("ALTER TABLE raw_scans RENAME COLUMN event_type TO scan_type")
    assert work.start("A renamed column", lambda tell: work_module.run_pipeline(tell, rename))
    assert "One thing at a time" in ours.post("/pipeline/run").text
    ready()
    page = words("/")
    assert "There is no number for today" in page and "stg_scans failed" in page and "No number" in page
    assert "cannot read its data" in words(f"/track?parcel=T{settings.TODAY:%Y%m%d}00001", 503)
    reset()
    assert "96.4%" in words("/")


def test_an_alert_that_cannot_be_sent_says_so(monkeypatch):
    monkeypatch.delenv("MONITOR_TOKEN", raising=False)
    assert "MONITOR_TOKEN is not set" in work_module.send_alert(87.7)["text"]
    monkeypatch.setenv("MONITOR_TOKEN", TOKEN)
    monkeypatch.setattr(work_module, "FAULTLINE", "http://127.0.0.1:1")
    assert "cannot be reached" in work_module.send_alert(87.7)["text"]
