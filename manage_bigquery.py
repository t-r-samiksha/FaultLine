"""The same company in BigQuery. docs/BIGQUERY.md has the steps for Google Cloud. For the emulator: docker compose --profile connectors up -d --wait bigquery-emulator

python manage_bigquery.py test        load the station merge, let FAULTLINE investigate it, and say whether the right causes were proven
python manage_bigquery.py load        only load the platform as it is now

COMPANY_BIGQUERY_KEY is the key of the company, which may write. CONNECT_BIGQUERY_KEY is FAULTLINE's own, which may only read the company's dataset."""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from faultline.connectors.base import PlatformError
from faultline.connectors.bigquery import BigQueryConnector, emulator, open_client
from faultline.env import load_env
from faultline.investigate import investigate, show
from injector import faults
from mini_fedex import bigquery_copy, healthy, pipeline, settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Control the BigQuery version of the demo company")
    parser.add_argument("command", choices=["test", "load"])
    command = parser.parse_args().command
    load_env()
    if emulator():
        os.environ.setdefault("CONNECT_BIGQUERY", "demo-parcel-network.company.replay")
    where = "the emulator" if emulator() else "Google Cloud"
    try:
        project, dataset, replay = (os.getenv("CONNECT_BIGQUERY") or "..").split(".")
        if not project:
            sys.exit("Set CONNECT_BIGQUERY to project.company_dataset.replay_dataset. See docs/BIGQUERY.md")
        client = open_client(project, os.getenv("COMPANY_BIGQUERY_KEY"))
        for name in {dataset, replay} - {found.dataset_id for found in client.list_datasets()}:
            client.create_dataset(name)
        with settings.connect() as conn:
            if command == "test":
                healthy.restore(conn) if healthy.exists(conn) else healthy.build(conn)
                conn.execute("DELETE FROM change_log")
                faults.inject(conn, "station_merge")
                pipeline.run(conn)
            began = time.monotonic()
            for day, pct, late, parcels in bigquery_copy.write(conn, client, dataset):
                print(f"  {day}  {pct}%  {late} of {parcels} late")
            print(f"Loaded into {where} in {time.monotonic() - began:.0f} seconds")
        if command == "test":
            with BigQueryConnector() as connector:
                run = investigate(connector, "on_time_pct", folder=Path(tempfile.mkdtemp()))
            show(run)
            found = sorted(s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids)
            right = run.verdict.verdict == "PROVEN" and found == json.loads((faults.ANSWERS / "latest.json").read_text(encoding="utf-8"))["causes"]
            print(f"\n{'PASSED' if right else 'FAILED'} on {where}: {run.verdict.verdict.value}, causes {', '.join(found) or 'none'}")
            sys.exit(0 if right else 1)
    except PlatformError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
