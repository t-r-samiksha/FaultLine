"""Mini FedEx when its pipeline is a dbt project. The runs and the SQL come from dbt's own files, by FAULTLINE's DbtConnector.
The numbers, records, settings and change log are read from the database as before."""
import os
from datetime import datetime
from pathlib import Path

from faultline.connectors.base import Fact
from faultline.connectors.dbt import DbtConnector
from faultline.connectors.postgres import in_utc

from .mini_fedex import MiniFedexConnector


class MiniFedexDbtConnector(DbtConnector, MiniFedexConnector):
    name, role, job_account = "mini_fedex_dbt", "Pipeline in dbt", "pipeline_job"
    can_prove = "PROVEN for changes of SQL that dbt's own files show, and of settings"
    changes = MiniFedexConnector.changes        # with the settings and the data rules. It asks _logged below

    @classmethod
    def dbt_folder(cls) -> str:
        return os.getenv("CONNECT_DBT") or str(Path(__file__).parents[1] / "runs" / "dbt" / "history")

    def _history_parts(self, step: str) -> dict[str, str]:
        """For the question about the number: did the step that makes it work in the newest run, and when was that run?"""
        return {"newest_job": f"TIMESTAMPTZ '{in_utc(self.runs[-1].at)}'", "last_run": f"SELECT '{self.step_state(step)}'::text AS status"}

    def _logged(self, since: datetime, until: datetime) -> Fact:
        """The change log knows what people wrote. dbt's checksums show which SQL really changed, also when nobody wrote it down."""
        fact = self._ask("SELECT change_id AS ref, layer, target, summary, before_ref, after_ref, effective_at, true AS logged FROM change_log "
                         "WHERE effective_at >= %s AND effective_at < %s ORDER BY effective_at, change_id", (since, until))
        fact.result = [row | {"ran": None} for row in fact.result if row["layer"] != "code" or row["target"].split(".")[0] not in self.versions]
        logged = self._ask("SELECT change_id AS ref, target, summary, effective_at FROM change_log WHERE layer = 'code' ORDER BY effective_at")
        rows, request = self.sql_changes(logged.result, since, until)
        fact.result += rows
        fact.request += f"\n-- and: {request}\n-- and:\n{logged.request}"
        return fact
