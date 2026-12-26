"""The same company, with its pipeline as a real dbt project. Needs Docker. It uses the same database, so python manage.py setup brings the usual one back.

python manage_dbt.py setup
python manage_dbt.py break station_merge
Then: faultline investigate --connector demo_connectors.mini_fedex_dbt:MiniFedexDbtConnector
"""
import argparse

from injector import faults
from manage import EXPECTED, FAULTS
from mini_fedex import dbt_runner, pipeline, settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Control the dbt version of the demo company")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    breaker = commands.add_parser("break")
    breaker.add_argument("fault", choices=sorted(FAULTS))
    breaker.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    def change(conn) -> None:
        if args.command == "break":
            conn.execute("DELETE FROM change_log")
            faults.inject(conn, args.fault, args.seed, FAULTS, EXPECTED)

    with settings.connect() as conn:
        worked = dbt_runner.build(conn, change)
        for day, parcels, pct, late in pipeline.daily(conn, 3):
            print(f"  {day}  {pct}%  {late} of {parcels} late")
    print("dbt ran every step" if worked else "A step of dbt failed")


if __name__ == "__main__":
    main()
