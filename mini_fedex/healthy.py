"""The healthy start of the demo day, and a quick way back to it.

The copy is in its own schema, which FAULTLINE's login cannot open. Only today's parcels and the small tables are copied,
because nothing in the demo changes an earlier parcel. The next pipeline run rebuilds everything else."""
import random
from datetime import timedelta

from psycopg import sql

from . import bookings, devices, generate, pipeline, publish, settings

PRIVATE = "company_private"
SMALL = ["stations", "station_alias", "delivery_promise", "settings_history", "components", "deployed_models", "change_log",
         "ops_notes", "job_runs", "services"]
TODAYS = {"shipments": "promise_date = %s", "raw_scans": "tracking_no LIKE %s"}

# What every company changes on a normal day. None of it touches the parcels or the number.
ORDINARY = [
    ("infra", "pipeline runner", "Worker memory raised from 2 GB to 4 GB"),
    ("code", "dashboard", "On-time chart label renamed"),
    ("config", "pipeline runner", "Retry limit changed from 2 to 3"),
    ("permission", "reporting account", "Service account key rotated"),
    ("infra", "backup job", "Nightly backup moved to 03:00"),
    ("config", "alerting", "Alert email address updated"),
]


def build(conn, tell=lambda text: None) -> None:
    """Everything as it is before today's first run: eight weeks of parcels, yesterday's run and some ordinary changes."""
    tell("Creating healthy data")
    generate.generate(conn)
    pipeline.deploy_all(conn)
    tell("Running and publishing yesterday's pipeline")
    pipeline.run_yesterday(conn)
    rng = random.Random(1)
    for number, (layer, target, summary) in zip(rng.sample(range(100, 1000), len(ORDINARY)), ORDINARY):
        at = settings.day_start(settings.TODAY) + timedelta(minutes=rng.randint(-600, 300))
        conn.execute("INSERT INTO change_log VALUES (%s, %s, %s, %s, NULL, NULL, %s)", (f"CHG-{number}", layer, target, summary, at))
    save(conn)
    devices.start_again(conn)
    bookings.start_again(conn)


def values() -> dict[str, object]:
    return {"shipments": settings.TODAY, "raw_scans": f"T{settings.TODAY:%Y%m%d}%"}


def save(conn) -> None:
    conn.execute(f"DROP SCHEMA IF EXISTS {PRIVATE} CASCADE")
    conn.execute(f"CREATE SCHEMA {PRIVATE}")
    for table in list(TODAYS) + SMALL + publish.PUBLISHED:
        conn.execute(sql.SQL("CREATE TABLE {} AS TABLE {} WITH NO DATA").format(sql.Identifier(PRIVATE, table), sql.Identifier(table)))
        copy(conn, sql.Identifier(PRIVATE, table), sql.Identifier(table), table)
    conn.execute(f"""CREATE TABLE {PRIVATE}.problems (          -- what the Demo controls page caused since the last reset
        number int GENERATED ALWAYS AS IDENTITY, name text NOT NULL, secret boolean NOT NULL, answer jsonb NOT NULL)""")


def copy(conn, to, source, table: str) -> None:
    where = sql.SQL(f" WHERE {TODAYS[table]}" if table in TODAYS else "")
    conn.execute(sql.SQL("INSERT INTO {} OVERRIDING SYSTEM VALUE SELECT * FROM {}").format(to, source) + where,
                 (values()[table],) if table in TODAYS else ())


def exists(conn) -> bool:
    """A copy from an older version of this project has no services, so it is made again."""
    return None not in conn.execute("SELECT to_regclass(%s), to_regclass(%s)", (f"{PRIVATE}.problems", f"{PRIVATE}.services")).fetchone()


def restore(conn) -> None:
    """Put the healthy start back. Also undoes a renamed column and a removed permission."""
    pipeline.prepare_tables(conn)
    for table, where in reversed(TODAYS.items()):
        conn.execute(sql.SQL("DELETE FROM {} WHERE ").format(sql.Identifier(table)) + sql.SQL(where), (values()[table],))
    conn.execute(f"TRUNCATE {', '.join(SMALL)} RESTART IDENTITY")
    publish.start_again(conn)
    for table in list(TODAYS) + SMALL + publish.PUBLISHED:
        copy(conn, sql.Identifier(table), sql.Identifier(PRIVATE, table), table)
    for table, column in (("job_runs", "run_id"), ("ops_notes", "note_id")):       # go on counting after the copied rows
        conn.execute(f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'), (SELECT max({column}) FROM {table}))")
    conn.execute(f"TRUNCATE {PRIVATE}.problems")
    devices.start_again(conn)
    bookings.start_again(conn)
    pipeline.grant_job_access(conn, generate.TABLES)
