"""Make incident_files/complete.zip: the ferry company hands over a broken run as files, for somebody who may not connect to its systems.

python tests/export_fleet.py incident_files/complete.zip"""
import csv
import io
import json
import sys
import zipfile
from datetime import timedelta
from pathlib import Path

import fleet
from fleet import TODAY
from fleet_faults import load

DAYS = [TODAY - timedelta(weeks=n) for n in range(8, -1, -1)]
ABOUT = {
    "title": "Example Ferries", "metric": "in_time_pct", "step": "daily", "day_column": "due_on", "value_column": "in_time_pct", "timezone": "UTC",
    "words": {"records": "crossings", "good": "in time", "bad": "late"}, "priority": "medical", "priority_limit": 10,
    "records": {"table": "crossings", "id": "crossing", "day": "due_on", "priority": "class", "results": "arrivals", "good": "in_time"}, "private": ["call_no", "batch"],
}
# file -> what it holds. `first` is the number that was published first, because a later run builds the past days again.
CHANGED = """(SELECT *, lag(value) OVER (PARTITION BY harbour, name ORDER BY valid_from) AS before FROM fleet_ops.settings) h WHERE before <> value"""
FILES = {
    "metric.csv": "SELECT 'in_time_pct' AS metric, p.day, d.in_time_pct AS value, p.first FROM (SELECT DISTINCT ON (day) day, in_time_pct AS first FROM fleet_dwh.published ORDER BY day, run_no) p LEFT JOIN fleet_dwh.daily d ON d.due_on = p.day ORDER BY p.day",
    "runs.csv": "SELECT step AS job, 'v' || version AS version, status, started_at, finished_at, message FROM fleet_ops.runs ORDER BY run_no, started_at",
    "changes.csv": f"""SELECT ref, layer, target, summary, before_ref, after_ref, effective_at FROM fleet_ops.change_log
UNION ALL SELECT 'SET-' || row_number() OVER (ORDER BY valid_from, harbour), 'config', 'settings.' || harbour || '.' || name, name || ' of ' || harbour || ' set', before, value, valid_from FROM {CHANGED} ORDER BY effective_at, ref""",
    "settings.csv": f"""SELECT 'SET-' || row_number() OVER (ORDER BY valid_from, harbour) AS ref, 'settings' AS "table", 'value' AS "column", 'harbour=' || harbour || '; name=' || name || '; valid_from=' || valid_from AS "row" FROM {CHANGED}""",
    "records.csv": """SELECT c.due_on AS day, c.crossing AS record, CASE WHEN a.crossing IS NULL THEN 'missing' WHEN a.in_time THEN 'good' ELSE 'bad' END AS result, c.class AS priority, c.planned_left AS at, c.harbour, c.pier
FROM fleet_ops.crossings c LEFT JOIN fleet_dwh.arrivals a USING (crossing) WHERE c.due_on = ANY(%(days)s) ORDER BY 1, 2""",
    "notes.csv": "SELECT 'NOTE-' || note_no AS ref, at, author, body AS text FROM fleet_ops.notes ORDER BY at",
    "tables/crossings.csv": "SELECT * FROM fleet_ops.crossings WHERE due_on = ANY(%(days)s) ORDER BY crossing",
    "tables/calls.csv": "SELECT k.* FROM fleet_ops.calls k JOIN fleet_ops.crossings c USING (crossing) WHERE c.due_on = ANY(%(days)s) ORDER BY k.call_no",
    "tables/settings.csv": "SELECT * FROM fleet_ops.settings ORDER BY 1, 2, 4", "tables/new_names.csv": "SELECT * FROM fleet_ops.new_names ORDER BY 1",
}


def export(conn) -> dict[str, str]:
    """Every file, by name."""
    files, types = {"incident.json": json.dumps(ABOUT, indent=2) + "\n"}, {}
    for name, query in FILES.items():
        cursor = conn.execute(query, {"days": DAYS})
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow([column.name for column in cursor.description])
        writer.writerows(cursor)
        files[name] = text.getvalue()
        if name.startswith("tables/"):
            types[name[7:-4]] = dict(conn.execute("SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (f"fleet_ops.{name[7:-4]}",)).fetchall())
    files["tables/types.json"] = json.dumps(types, indent=2) + "\n"
    for step, version, text in conn.execute("SELECT step, version, body FROM fleet_ops.sql_versions ORDER BY 1, 2"):
        files[f"sql/{step}/v{version}.sql"] = text
    return files


def write_zip(files: dict[str, str], path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, text in sorted(files.items()):
            pack.writestr(zipfile.ZipInfo(name, (2030, 3, 13, 0, 0, 0)), text.encode(), zipfile.ZIP_DEFLATED)     # a fixed time: the same data gives the same ZIP


if __name__ == "__main__":
    load("every_day", yesterday=True)
    with fleet.connect() as connection:
        write_zip(export(connection), Path(sys.argv[1]))
    print(f"Saved {sys.argv[1]}")
