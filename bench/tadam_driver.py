"""Runs INSIDE Tadam's own container, with Tadam's own code: it makes the changes as Tadam's staff would. bench/tadam.py sends it there.

It uses databases of its own on Tadam's server, tadam_bench and tadam_bench_base. The demo data is never touched. The last line it prints is the true answer."""
import json
import os
import sys
from datetime import time

DB = os.environ["DB_NAME"] = "tadam_bench"      # before Tadam's settings are read

import psycopg                                              # noqa: E402
from psycopg.rows import dict_row                           # noqa: E402

from backend import settings, setup                         # noqa: E402
from backend.clock import tick                              # noqa: E402
from backend.services import office, pipeline, stations     # noqa: E402
from backend.services.day import add_run, close_day         # noqa: E402
from worker.runner import build_steps                       # noqa: E402

DRAFT = (settings.ROOT / "backend/schema/draft_parcel_promises.sql").read_text(encoding="utf-8")
OPS, ENG = "Meera Nair", "Arun Prakash"


def server(database: str = "postgres"):
    return psycopg.connect(**settings.conninfo("postgres", database), autocommit=True)


def do(service, *args):
    with psycopg.connect(**settings.conninfo("tadam_app"), row_factory=dict_row) as conn:
        return service(conn, *args)


def log(statement: str) -> str | None:
    with server(DB) as conn:
        row = conn.execute(statement).fetchone()
    return row and row[0]


def newest() -> str:
    return log("SELECT change_id FROM ops.change_log ORDER BY changed_at DESC, change_id DESC LIMIT 1")


def merge() -> str:
    do(stations.merge, "GDY", "VLC", "GVY", "Guindy Velachery", OPS)
    return newest()


def new_sql() -> str:
    do(lambda c: pipeline.deploy(c, "parcel_promises", DRAFT, "Simplify the promise lookup", pipeline.current(c, "parcel_promises")["version"], ENG))
    return newest()


def promise(station: str, when: str) -> str:
    do(office.change_station, station, None, None, {"DAY": time.fromisoformat(when)}, OPS)
    return newest()


def open_earlier(station: str) -> None:
    do(office.change_station, station, time(7), None, {}, OPS)


def close() -> None:
    build_steps(do(close_day, OPS)["run_id"], settings.conninfo("tadam_pipeline"))


def run() -> None:
    today = lambda c: c.execute("SELECT business_date AS d FROM app.company_clock").fetchone()["d"]      # noqa: E731
    build_steps(do(lambda c: add_run(c, today(c), "manual", ENG, tick(c))), settings.conninfo("tadam_pipeline"))


# Each one makes the changes and returns (the IDs of the changes that are the cause, the finding without a change).

def merge_alone():
    merge(), close()
    return None


def sql_alone():
    new_sql(), run()
    return None


def other_settings():
    open_earlier("ANN")
    do(office.change_service, "DAY", {"base_paise": 9000}, OPS)
    run()
    return None


def merge_and_sql():
    first = merge()
    close(), open_earlier("ANN")
    second = new_sql()
    run()
    return [first, second], None


def merge_not_logged():
    first = merge()
    close()
    second = new_sql()
    with server(DB) as conn:
        conn.execute("SET session_replication_role = replica")          # the log is append-only. This is an accident that nobody wrote down
        conn.execute("DELETE FROM ops.change_log WHERE change_id = %s", (first,))
    run()
    return [second], None


def wrong_promised_time():
    wrong = promise("KUK", "04:00")
    run()
    return [wrong], None


def corrected_then_wrong():
    promise("KUK", "04:00"), promise("KUK", "14:00")
    wrong = promise("HEB", "04:00")
    run()
    return [wrong], None


def vans_late():
    """The parcels of three stations really arrive four hours later. No change is to blame, and Tadam's connector has no check for delays."""
    with server(DB) as conn:
        conn.execute("""UPDATE ops.scans s SET event_at = event_at + interval '4 hours', received_at = received_at + interval '4 hours' FROM ops.parcels p
WHERE p.tracking_no = s.tracking_no AND p.promise_date = (SELECT business_date FROM app.company_clock) AND s.event_type IN ('OUT_FOR_DELIVERY', 'DELIVERED') AND p.dest_station IN ('KUK', 'HEB', 'ANN')""")
    run()
    return [], "real delay"


CASES = {f.__name__: f for f in (merge_alone, sql_alone, other_settings, merge_and_sql, merge_not_logged, wrong_promised_time, corrected_then_wrong, vans_late)}


def fresh() -> None:
    """The company as it starts. It is made once, which takes about a minute, and copied for each case."""
    with server() as conn:
        made = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB + "_base",)).fetchone()
        conn.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        if not made:
            setup.main()
            conn.execute(f"ALTER DATABASE {DB} RENAME TO {DB}_base")
        conn.execute(f"CREATE DATABASE {DB} TEMPLATE {DB}_base")


def main() -> None:
    if sys.argv[1] == "remove":
        with server() as conn:
            for name in (DB, DB + "_base"):
                conn.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        return
    fresh()
    truth = CASES[sys.argv[1]]()
    print(json.dumps({"incident": truth is not None, "causes": sorted(truth[0]) if truth else [], "finding": truth[1] if truth else None}))


main()
