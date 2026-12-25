"""The company's data and pipeline in one DuckDB file. The source tables and logs are copied from the usual database, and DuckDB builds the four steps itself."""
import os
import tempfile
from pathlib import Path

from psycopg import sql

from . import settings


def file() -> Path:
    return Path(os.getenv("COMPANY_DUCKDB", Path(__file__).parent.parent / "runs" / "duckdb" / "platform.duckdb")).resolve()


def write(conn) -> list[tuple]:
    """Make the file again. Returns the newest days of the number, as DuckDB counts them."""
    import duckdb
    target = file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    tables = [name for name, in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'platform' ORDER BY 1") if name not in settings.MODEL_ORDER]
    with duckdb.connect(str(target)) as db, tempfile.TemporaryDirectory() as folder:
        db.execute("SET TimeZone = 'UTC'; CREATE SCHEMA platform; SET search_path = 'platform'")
        for table in tables:
            columns = conn.execute("SELECT attname, format_type(atttypid, NULL) FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 "
                                   "AND NOT attisdropped ORDER BY attnum", (table,)).fetchall()
            # DuckDB writes a list as [a, b]
            chosen = sql.SQL(", ").join(sql.SQL("'[' || array_to_string({}, ', ') || ']'").format(sql.Identifier(name)) if kind.endswith("[]")
                                        else sql.Identifier(name) for name, kind in columns)
            path = Path(folder) / f"{table}.csv"
            with path.open("wb") as out, conn.cursor().copy(sql.SQL("COPY (SELECT {} FROM {}) TO STDOUT (FORMAT csv, NULL '\\N')").format(chosen, sql.Identifier(table))) as copy:
                for block in copy:
                    out.write(block)
            db.execute(f'CREATE TABLE "{table}" ({", ".join(f"{chr(34)}{name}{chr(34)} {kind}" for name, kind in columns)})')
            db.execute(f"COPY \"{table}\" FROM '{path.as_posix()}' (FORMAT csv, HEADER false, NULL '\\N', AUTO_DETECT false, QUOTE '\"', ESCAPE '\"')")
        for model in settings.MODEL_ORDER:
            text, = db.execute("SELECT sql_text FROM deployed_models WHERE model = ? ORDER BY version DESC LIMIT 1", [model]).fetchone()
            db.execute(f'CREATE TABLE "{model}" AS {text}')
        return db.execute("SELECT promise_date, on_time_pct, late_parcels, parcels FROM on_time_daily ORDER BY 1 DESC LIMIT 3").fetchall()[::-1]
