"""Hand over an incident as files, for somebody who may not connect to our systems. The company does this, not FAULTLINE.

python -m mini_fedex.export_files my_incident.zip       today, and the same weekday of the 8 weeks before
"""
import csv
import io
import json
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

from . import settings

DAYS = [settings.TODAY - timedelta(weeks=n) for n in range(8, -1, -1)]
ABOUT = {
    "title": "Demo Parcel Network", "metric": "on_time_pct", "step": "on_time_daily", "day_column": "promise_date", "value_column": "on_time_pct",
    "timezone": "UTC", "words": {"records": "parcels", "good": "on time", "bad": "late"}, "priority": "healthcare", "priority_limit": 10,
    "records": {"table": "shipments", "id": "tracking_no", "day": "promise_date", "priority": "priority", "results": "fct_on_time", "good": "on_time"},
    "private": ["scan_id", "batch_id"],
}
# file -> what it holds. `first` is the number that was published first, because a later run rebuilds the past days.
FILES = {
    "metric.csv": """SELECT 'on_time_pct' AS metric, p.day, d.on_time_pct AS value, p.first FROM (
    SELECT DISTINCT ON (day) day, on_time_pct AS first FROM published_results ORDER BY day, run_no) p
LEFT JOIN on_time_daily d ON d.promise_date = p.day ORDER BY p.day""",
    "runs.csv": "SELECT job, 'v' || version AS version, status, started_at, finished_at, log_text AS message FROM job_runs ORDER BY run_id",
    "changes.csv": """SELECT change_id AS ref, layer, target, summary, before_ref, after_ref, effective_at FROM change_log
UNION ALL SELECT 'SET-' || row_number() OVER (ORDER BY valid_from, key), 'config', table_name || '.' || key || '.' || setting, setting || ' of ' || key || ' set', before, value, valid_from
FROM (SELECT *, lag(value) OVER (PARTITION BY table_name, key, setting ORDER BY valid_from) AS before FROM settings_history) h
WHERE before <> value ORDER BY effective_at, ref""",
    "settings.csv": """SELECT 'SET-' || row_number() OVER (ORDER BY valid_from, key) AS ref, 'settings_history' AS "table", 'value' AS "column",
       'table_name=' || table_name || '; key=' || key || '; setting=' || setting || '; valid_from=' || valid_from AS "row"
FROM (SELECT *, lag(value) OVER (PARTITION BY table_name, key, setting ORDER BY valid_from) AS before FROM settings_history) h WHERE before <> value""",
    "steps.csv": """SELECT DISTINCT ON (step, measure, item, day) day, step, measure || CASE WHEN item = '' THEN '' ELSE ' ' || item END AS measure, round(value, 3) AS value
FROM published_steps WHERE day = ANY(%(days)s) AND (day < %(today)s OR run_no = (SELECT max(run_no) FROM published_steps))
  AND (step, measure) IN (('stg_scans', 'rows_per_100'), ('int_journey', 'rows_per_100'), ('fct_on_time', 'rows_per_100'), ('fct_on_time', 'on_time_pct'), ('on_time_daily', 'on_time_pct'))
ORDER BY step, measure, item, day, run_no""",
    "records.csv": """SELECT s.promise_date AS day, s.tracking_no AS record, CASE WHEN f.tracking_no IS NULL THEN 'missing' WHEN f.on_time THEN 'good' ELSE 'bad' END AS result,
       s.priority, (SELECT min(r.event_at) FROM raw_scans r WHERE r.tracking_no = s.tracking_no) AS at, s.dest_station, s.origin_hub, s.service
FROM shipments s LEFT JOIN fct_on_time f ON f.tracking_no = s.tracking_no WHERE s.promise_date = ANY(%(days)s) ORDER BY 1, 2""",
    "notes.csv": "SELECT 'NOTE-' || note_id AS ref, written_at AS at, author, note AS text FROM ops_notes ORDER BY written_at",
    "tables/shipments.csv": "SELECT * FROM shipments WHERE promise_date = ANY(%(days)s) ORDER BY tracking_no",
    "tables/raw_scans.csv": "SELECT r.* FROM raw_scans r JOIN shipments s ON s.tracking_no = r.tracking_no WHERE s.promise_date = ANY(%(days)s) ORDER BY r.scan_id",
} | {f"tables/{name}.csv": f"SELECT * FROM {name} ORDER BY 1, 2" for name in ("stations", "station_alias", "delivery_promise", "settings_history")}


def export(conn) -> dict[str, str]:
    """Every file, by name."""
    values, files, types = {"days": DAYS, "today": settings.TODAY}, {"incident.json": json.dumps(ABOUT, indent=2) + "\n"}, {}
    for name, query in FILES.items():
        cursor = conn.execute(query, values)
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow([column.name for column in cursor.description])
        writer.writerows(cursor)
        files[name] = text.getvalue()
        if name.startswith("tables/"):
            table = name[7:-4]
            types[table] = dict(conn.execute("SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute WHERE attrelid = %s::regclass "
                                             "AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (table,)).fetchall())
    files["tables/types.json"] = json.dumps(types, indent=2) + "\n"
    for step, version, text in conn.execute("SELECT model, version, sql_text FROM deployed_models ORDER BY 1, 2"):
        files[f"sql/{step}/v{version}.sql"] = text
    return files


def write_zip(files: dict[str, str], path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, text in sorted(files.items()):
            pack.writestr(zipfile.ZipInfo(name, (2027, 1, 13, 0, 0, 0)), text.encode(), zipfile.ZIP_DEFLATED)     # a fixed time: the same data gives the same ZIP


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].endswith(".zip"):
        sys.exit("Say where to write it: python -m mini_fedex.export_files my_incident.zip")
    with settings.connect() as connection:
        write_zip(export(connection), Path(sys.argv[1]))
    print(f"Saved {sys.argv[1]}")
