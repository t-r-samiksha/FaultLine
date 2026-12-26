"""The company's data and pipeline in BigQuery. The source tables and logs are copied from the usual database, and BigQuery builds the four steps.

Only CREATE TABLE AS SELECT and load jobs are used, so it works in the free sandbox. To stay small, it holds only the days that a check compares."""
import io
import json
from datetime import timedelta
from pathlib import Path

from psycopg.rows import dict_row

from . import settings

MODELS = Path(__file__).parent / "bigquery"
KINDS = {"bigint": "INT64", "integer": "INT64", "text": "STRING", "date": "DATE", "boolean": "BOOL", "numeric": "FLOAT64", "double precision": "FLOAT64",
         "timestamp with time zone": "TIMESTAMP", "time without time zone": "TIME"}
PART = 15_000           # rows in one upload
TABLES = ["shipments", "raw_scans", "stations", "station_alias", "delivery_promise", "settings_history", "change_log", "job_runs", "components"]


def write(conn, client, dataset: str) -> list[tuple]:
    """Make every table again. Returns the newest days of the number."""
    from google.cloud import bigquery
    days = [settings.TODAY - timedelta(weeks=n) for n in range(9)]
    few = {"shipments": "WHERE promise_date = ANY(%(days)s)", "raw_scans": "WHERE tracking_no IN (SELECT tracking_no FROM shipments WHERE promise_date = ANY(%(days)s))"}
    config = lambda **more: bigquery.QueryJobConfig(default_dataset=f"{client.project}.{dataset}", **more)      # noqa: E731

    def load(name: str, columns: list[tuple[str, str]], rows) -> None:
        schema = [bigquery.SchemaField(column, KINDS[kind.removesuffix("[]")], mode="REPEATED" if kind.endswith("[]") else "NULLABLE") for column, kind in columns]
        client.delete_table(f"{client.project}.{dataset}.{name}", not_found_ok=True)
        client.create_table(bigquery.Table(f"{client.project}.{dataset}.{name}", schema=schema))
        lines = [json.dumps(row, default=str) for row in rows]
        for first in range(0, len(lines), PART):        # small parts, so each is one simple request
            data = "\n".join(lines[first:first + PART]).encode()
            job = client.load_table_from_file(io.BytesIO(data), f"{client.project}.{dataset}.{name}", size=len(data), job_config=bigquery.LoadJobConfig(
                schema=schema, source_format="NEWLINE_DELIMITED_JSON", write_disposition="WRITE_APPEND"))
            job.reload()            # the emulator does not say at once that it is done
            job.result()

    for table in TABLES:
        columns = conn.execute("SELECT attname, format_type(atttypid, NULL) FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (table,)).fetchall()
        load(table, columns, conn.cursor(row_factory=dict_row).execute(f"SELECT * FROM {table} {few.get(table, '')}", {"days": days}).fetchall())
    versions = []
    for model, version, text, at in conn.execute("SELECT model, version, sql_text, deployed_at FROM deployed_models ORDER BY model, version").fetchall():
        own = (MODELS / f"{model}.sql").read_text(encoding="utf-8")
        if version > 1:         # the one edit that the company also made here: the lookup of old station codes is gone
            if model != "fct_on_time" or "station_alias" in text:
                raise SystemExit(f"{model} v{version} has no BigQuery version. Use the faults station_merge, merge_only, cleanup_only or wrong_timezone")
            own = own.replace("    LEFT JOIN station_alias a ON a.new_code = j.station_code\n", "").replace("COALESCE(a.old_code, j.station_code)", "j.station_code")
        versions.append({"model": model, "version": version, "sql_text": own, "deployed_at": at})
    load("deployed_models", [("model", "text"), ("version", "integer"), ("sql_text", "text"), ("deployed_at", "timestamp with time zone")], versions)
    newest = {row["model"]: row["sql_text"] for row in versions}
    for model in settings.MODEL_ORDER:
        client.delete_table(f"{client.project}.{dataset}.{model}", not_found_ok=True)
        client.query(f"CREATE TABLE {model} AS ({newest[model]})", job_config=config()).result()
    return [tuple(row.values()) for row in client.query("SELECT promise_date, on_time_pct, late_parcels, parcels FROM on_time_daily ORDER BY promise_date DESC LIMIT 3", job_config=config()).result()][::-1]
