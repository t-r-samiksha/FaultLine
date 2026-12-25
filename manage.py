"""Control Mini FedEx.

python manage.py setup                 create healthy data and run the pipeline
python manage.py break station_merge   reset, then break it
python manage.py status                show the dashboard number
python manage.py missing_run           let the next evening pass without a pipeline run, so the page warns
python manage.py apply fix.patch       deploy a patch that a person approved, and run the pipeline again
"""
import argparse
import secrets
import sys
from datetime import timedelta
from pathlib import Path

import psycopg

from injector import connected_faults, faults
from mini_fedex import apply_patch, healthy, pipeline, settings

try:                    # kept out of Git, so a fresh copy of the project may not have it
    from injector import secret_faults
    FAULTS, EXPECTED = faults.FAULTS | secret_faults.FAULTS, faults.EXPECTED | secret_faults.EXPECTED
except ImportError:
    FAULTS, EXPECTED = faults.FAULTS, faults.EXPECTED
FAULTS, EXPECTED = FAULTS | connected_faults.FAULTS, EXPECTED | connected_faults.EXPECTED


def show(conn) -> None:
    print("\nOn-time delivery")
    for day, parcels, pct, late in pipeline.daily(conn):
        print(f"  {day}  {pct:5}%  {'#' * int(float(pct) / 2.5):<40}  {late} of {parcels} late")
    if not conn.execute("SELECT 1 FROM on_time_daily WHERE promise_date = %s", (settings.TODAY,)).fetchone():
        print(f"  {settings.TODAY}  no number")
    failed = conn.execute("SELECT job, log_text FROM job_runs WHERE status = 'failed'").fetchall()
    print(f"  Failed jobs: {len(failed)}")
    for job, log in failed:
        print(f"    {job}: {log.splitlines()[-1]}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Control Mini FedEx")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup").add_argument("--if-empty", action="store_true", help="do nothing if there is data")
    commands.add_parser("status")
    commands.add_parser("missing_run")
    commands.add_parser("apply").add_argument("patch", type=Path)
    breaker = commands.add_parser("break")
    breaker.add_argument("fault", choices=sorted(FAULTS))
    breaker.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    if args.command == "break" and args.fault in connected_faults.NEEDS and not connected_faults.NEEDS[args.fault]():
        sys.exit("This fault needs one of the company's other systems. See docs/INTEGRATION.md, or use connectors.env")
    try:
        conn = settings.connect()
    except psycopg.OperationalError as error:
        sys.exit(f"Cannot reach the database. Is Docker running? Try: docker compose up -d --wait\n{error}")

    with conn:
        ready = conn.execute("SELECT to_regclass('platform.on_time_daily')").fetchone()[0] is not None
        if args.command == "setup" and args.if_empty and ready:
            print("There is data already, so nothing was changed.")
        elif args.command in ("setup", "break"):
            healthy.build(conn, tell=print)
            if args.command == "break":
                conn.execute("DELETE FROM change_log")          # the fault brings its own ordinary changes
                print(f"Injecting: {args.fault}")
                faults.inject(conn, args.fault, args.seed, FAULTS, EXPECTED)
            pipeline.run(conn)
        elif not ready:
            sys.exit("No data yet. Run: python manage.py setup")
        elif args.command == "missing_run":
            later = pipeline.now(conn) + timedelta(hours=26)
            conn.execute("INSERT INTO change_log VALUES (%s, 'infra', 'backup job', 'Nightly backup finished', NULL, NULL, %s, %s)",
                         (f"CHG-{secrets.randbelow(900) + 100}", later, later))
            print("26 hours later, and no pipeline run has started. The page says so within a few seconds.")
        elif args.command == "apply":
            try:
                step = apply_patch.apply_patch(conn, args.patch.read_bytes().decode("utf-8"))
            except ValueError as problem:
                sys.exit(str(problem))
            print(f"Applied to {step}. Running the pipeline...")
            pipeline.run(conn)
        show(conn)


if __name__ == "__main__":
    main()
