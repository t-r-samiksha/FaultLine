"""Control Demo Courier, a second fictional platform.

python manage_demo_courier.py setup                create healthy data and run the pipeline
python manage_demo_courier.py break double_tap     reset, then break it
python manage_demo_courier.py status               show the main number
"""
import argparse
import sys

import psycopg

from demo_courier import generate, pipeline, settings
from injector import demo_courier_faults as faults


def show(conn) -> None:
    print("\nDelivered on the first visit")
    print("  day          now     first published")
    for day, parcels, pct, first in pipeline.daily(conn):
        print(f"  {day}  {pct:5}%  {first:5}%  {'<- changed since' if pct != first else '':<16} {parcels} parcels")
    run_no, runs, rows = conn.execute(
        "SELECT max(run_no), count(DISTINCT run_no), count(*) FROM published_results").fetchone()
    failed = conn.execute("SELECT step, message FROM run_log WHERE state = 'error' "
                          "AND run_no = (SELECT max(run_no) FROM run_log)").fetchall()
    print(f"  Published: {rows} rows from {runs} runs, newest run {run_no}")
    print(f"  Failed steps in the last run: {', '.join(f'{s}: {m}' for s, m in failed) or 'none'}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Control Demo Courier")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    commands.add_parser("status")
    breaker = commands.add_parser("break")
    breaker.add_argument("fault", choices=sorted(faults.FAULTS))
    breaker.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    try:
        conn = settings.connect()
    except psycopg.OperationalError as error:
        sys.exit("Cannot reach the database. Is Docker running? Try: "
                 f"docker compose -f demo_courier/docker-compose.yml up -d --wait\n{error}")
    with conn:
        if args.command in ("setup", "break"):
            print("Creating healthy data, and running the pipeline for each past day...")
            generate.generate(conn)
            if args.command == "break":
                print(f"Injecting: {args.fault}")
                faults.inject(conn, args.fault, args.seed)
            pipeline.run(conn)
        elif conn.execute("SELECT to_regclass('courier.first_visit_daily')").fetchone()[0] is None:
            sys.exit("No data yet. Run: python manage_demo_courier.py setup")
        show(conn)


if __name__ == "__main__":
    main()
