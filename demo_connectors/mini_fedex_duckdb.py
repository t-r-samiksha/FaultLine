"""Mini FedEx in a DuckDB file. FAULTLINE's DuckDbConnector makes DuckDB answer the same questions as PostgreSQL."""
import os
from datetime import date
from pathlib import Path
from typing import Iterator

from faultline.connectors.duck import DuckDbConnector

from .mini_fedex import HOLDS_TRACKING_NUMBERS, MiniFedexConnector


class MiniFedexDuckDbConnector(DuckDbConnector, MiniFedexConnector):
    name, role, other_systems = "mini_fedex_duckdb", "Pipeline in DuckDB", ()
    default_url = os.getenv("CONNECT_DUCKDB") or str(Path(__file__).parents[1] / "runs" / "duckdb" / "platform.duckdb")
    can_prove = MiniFedexConnector.can_prove
    newest_run_sql = MiniFedexConnector.newest_run_sql.replace(", xmin::text AS written_by", "")     # PostgreSQL's own column

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        columns = self._columns(table)
        number = self._name_now(table, "tracking_no") if table in HOLDS_TRACKING_NUMBERS else None
        chosen = ", ".join(f"'P' || md5('{self._salt}' || \"{name}\") AS \"{name}\"" if name == number else f'"{name}"' for name, _ in columns)
        query, params = f'SELECT {chosen} FROM "{table}"', ()
        if number:
            query += (f' WHERE "{number}" IN (SELECT "{self._name_now("shipments", "tracking_no")}" FROM shipments '
                      f'WHERE "{self._name_now("shipments", "promise_date")}" = ANY(%s))')
            params = (days,)
        return columns, self._copy_rows(query, params)
