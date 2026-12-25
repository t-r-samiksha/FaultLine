"""Deploy pipeline models and run the newest version of each one."""
import time
from datetime import date, datetime, timedelta

import psycopg
from psycopg import sql

from . import code_repo, services, settings
from .publish import PUBLISHED, publish

# The jobs use this limited account. The main login owns the database, so no permission can stop it.
JOB_ACCOUNT = "pipeline_job"
RUN_HOUR = 23           # UTC, after the last delivery of the day


def grant_job_access(conn, tables: str) -> None:
    """Let the job account read the raw tables. Also repairs older databases and undoes a revoked permission.

    Only the raw tables: changing the built ones here can deadlock with the database's own clean-up,
    because the pipeline drops them next."""
    conn.execute(f"""
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{JOB_ACCOUNT}') THEN
        CREATE ROLE {JOB_ACCOUNT} NOLOGIN;
    END IF;
END $$;
GRANT USAGE, CREATE ON SCHEMA platform TO {JOB_ACCOUNT};
GRANT SELECT ON {tables} TO {JOB_ACCOUNT};
ALTER DEFAULT PRIVILEGES FOR ROLE {JOB_ACCOUNT} IN SCHEMA platform GRANT SELECT ON TABLES TO faultline_reader;
ALTER TABLE job_runs ADD COLUMN IF NOT EXISTS log_text text;
ALTER TABLE change_log ADD COLUMN IF NOT EXISTS recorded_at timestamptz;""")


# Every value a setting has had, and from when. The pipeline uses the value valid at delivery time.
# A setting without history uses the current value in its own table.
SETTINGS_HISTORY = """
CREATE TABLE IF NOT EXISTS settings_history (
    table_name text NOT NULL,           -- stations, delivery_promise
    key        text NOT NULL,           -- S05, or S05/PRIORITY_OVERNIGHT
    setting    text NOT NULL,           -- timezone, promised_time
    value      text NOT NULL,
    valid_from timestamptz NOT NULL,
    PRIMARY KEY (table_name, key, setting, valid_from)
)"""
# How settings_history names a row of each table.
SETTING_KEYS = {"stations": "station_code", "delivery_promise": "station_code || '/' || service"}

# The system inventory: what each component can write to. Reading or running something changes no data.
COMPONENTS_TABLE = """
CREATE TABLE IF NOT EXISTS components (
    name      text PRIMARY KEY,
    can_alter text[] NOT NULL           -- the tables it can write to
)"""
COMPONENTS = {
    # it rebuilds the models from the source tables, and only adds rows to the published ones
    "pipeline runner": settings.MODEL_ORDER + PUBLISHED,
    "platform database": ["shipments", "raw_scans", "stations", "station_alias", "delivery_promise",
                          "settings_history"],
    "backup job": [], "reporting account": [], "alerting": [], "dashboard": [],
    "scan_gateway": [], "promise_api": [],      # the jobs only ask them
}

# The columns of the source tables, in order. A rename does not move a column, so it can be put back.
SOURCE_COLUMNS = {
    "shipments": ["tracking_no", "service", "priority", "origin_hub", "dest_station", "promise_date"],
    "raw_scans": ["scan_id", "tracking_no", "station_code", "event_type", "event_at", "received_at", "batch_id"],
}


def prepare_tables(conn) -> None:
    """Add the settings history and the inventory if they are missing, and put renamed source columns back."""
    conn.execute(SETTINGS_HISTORY)
    conn.execute(COMPONENTS_TABLE)
    conn.execute(services.TABLE)
    for table, columns in SOURCE_COLUMNS.items():
        found = [row[0] for row in conn.execute(
            "SELECT attname FROM pg_attribute WHERE attrelid = to_regclass(%s) AND attnum > 0 "
            "AND NOT attisdropped ORDER BY attnum", (table,))]
        for now, original in zip(found, columns, strict=True):
            if now != original:
                conn.execute(sql.SQL("ALTER TABLE {} RENAME COLUMN {} TO {}").format(
                    *map(sql.Identifier, (table, now, original))))


def change_setting(conn, table: str, key: str, setting: str, value: str, at: datetime) -> None:
    """Change a setting from a moment on. The history keeps the old value."""
    conn.execute(sql.SQL("UPDATE {} SET {} = %s WHERE {} = %s").format(
        sql.Identifier(table), sql.Identifier(setting), sql.SQL(SETTING_KEYS[table])), (value, key))
    conn.execute("INSERT INTO settings_history VALUES (%s, %s, %s, %s, %s)", (table, key, setting, value, at))


def deploy(conn, model: str, sql_text: str, at: datetime) -> int:
    """Save a new version of a model and return its version number."""
    version = conn.execute(
        "SELECT COALESCE(max(version), 0) + 1 FROM deployed_models WHERE model = %s", (model,)
    ).fetchone()[0]
    conn.execute("INSERT INTO deployed_models VALUES (%s, %s, %s, %s)", (model, version, sql_text, at))
    return version


def deploy_all(conn) -> None:
    """Deploy the healthy version of every model, dated to the first day of history."""
    for model in settings.MODEL_ORDER:
        text = (settings.MODELS_DIR / f"{model}.sql").read_text(encoding="utf-8")
        deploy(conn, model, text, settings.day_start(settings.first_day()))


def now(conn) -> datetime:
    """The company's own time. The demo day never ends, so it is one minute after the newest thing that was written down."""
    return conn.execute("SELECT greatest((SELECT max(finished_at) FROM job_runs), (SELECT max(recorded_at) FROM change_log)) "
                        "+ interval '1 minute'").fetchone()[0]


def run(conn, day: date = settings.TODAY, tell=lambda text: None) -> None:
    """Rebuild every table from the newest deployed models, as if at the end of `day`, then publish.

    A second run on the same day starts after the first one. If a job fails, its old table stays, the jobs after it are
    skipped, and nothing is published. tell hears what is happening, for a page that shows it."""
    began, evening = time.monotonic(), settings.day_start(day) + timedelta(hours=RUN_HOUR)
    start = max(evening, now(conn) or evening)
    code_repo.write(conn)
    conn.execute(services.TABLE)            # a database from an older version of this project has none

    def clock() -> datetime:
        return start + timedelta(seconds=time.monotonic() - began)

    failed = None
    for model in settings.MODEL_ORDER:
        version, text = conn.execute(
            "SELECT version, sql_text FROM deployed_models WHERE model = %s ORDER BY version DESC LIMIT 1",
            (model,),
        ).fetchone()
        started, rows = clock(), None
        tell(f"Step {model}: {'skipped' if failed else 'running version ' + str(version)}")
        if failed:
            status, log = "skipped", f"Not run, because {failed} failed"
        else:
            try:
                services.call(conn, model)
                rows = build(conn, model, text)
                status, log = "success", None
            except (psycopg.Error, services.ServiceError) as error:
                failed, status = model, "failed"
                message = error.diag.message_primary if isinstance(error, psycopg.Error) else str(error)
                tell(f"Step {model} failed: {message}")
                log = f"account={JOB_ACCOUNT}\nERROR: {message}"
        conn.execute(
            "INSERT INTO job_runs (job, version, status, rows_out, started_at, finished_at, log_text) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (model, version, status, rows, started, clock(), log),
        )
    if not failed:
        tell("Publishing the numbers")
        publish(conn, day, clock())


def run_yesterday(conn) -> None:
    """Leave the tables as yesterday's run left them: complete, but without today. Does nothing if it already ran."""
    yesterday, today = settings.TODAY - timedelta(days=1), settings.TODAY
    if conn.execute("SELECT max(day) FROM published_results").fetchone()[0] == yesterday:
        return
    run(conn, yesterday)
    conn.execute("DELETE FROM stg_scans WHERE tracking_no IN "
                 "(SELECT tracking_no FROM shipments WHERE promise_date = %s)", (today,))
    for model in settings.MODEL_ORDER:
        if model != "stg_scans":
            conn.execute(sql.SQL("DELETE FROM {} WHERE promise_date = %s").format(sql.Identifier(model)), (today,))
        conn.execute(sql.SQL("UPDATE job_runs SET rows_out = (SELECT count(*) FROM {}) WHERE job = %s")
                     .format(sql.Identifier(model)), (model,))


def build(conn, model: str, text: str) -> int:
    """Replace one table, using the job account. A failure leaves the old table as it was."""
    table = sql.Identifier(model)
    with conn.transaction():
        conn.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(table))
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(JOB_ACCOUNT)))
        conn.execute(sql.SQL("CREATE TABLE {} AS ").format(table) + sql.SQL(text))
        rows = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(table)).fetchone()[0]
        conn.execute("RESET ROLE")
        conn.execute(sql.SQL("ANALYZE {}").format(table))      # so the next step is planned well
    return rows


def daily(conn, days: int = 7) -> list[tuple]:
    """The dashboard: newest days last."""
    rows = conn.execute(
        "SELECT promise_date, parcels, on_time_pct, late_parcels FROM on_time_daily "
        "ORDER BY promise_date DESC LIMIT %s", (days,)
    ).fetchall()
    return rows[::-1]
