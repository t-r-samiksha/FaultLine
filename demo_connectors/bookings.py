"""Read the company's booking system in MySQL: how each station's services are set, with the history, and the bookings made with a setting."""
import re
from datetime import date, datetime

from faultline.connectors.base import Fact, NeededRows, Undo
from faultline.connectors.mysql import MySqlSystem, in_utc

MOST_BOOKINGS = 200_000


class BookingSystem(MySqlSystem):
    name, title, address, checked_table = "booking_system", "Booking system", "CONNECT_BOOKINGS", "bookings"
    can_prove = "PROVEN for the service code of a station"

    def changes(self, since: datetime, until: datetime) -> Fact:
        fact = self._fact("SELECT change_id, ticket, station, field, old_value, new_value, changed_at FROM service_changes "
                          "WHERE changed_at >= %s AND changed_at < %s ORDER BY changed_at, change_id", (in_utc(since), in_utc(until)))
        # Only the service code is copied into the pipeline's shipments. The booking system uses the other fields itself.
        fact.result = [{"ref": row["ticket"] or f"booking change {row['change_id']}", "layer": "config", "target": f"services.{row['station']}.{row['field']}",
                        "summary": f"Booking system, station {row['station']}: {row['field']} set from {row['old_value']} to {row['new_value']}",
                        "before_ref": row["old_value"], "after_ref": row["new_value"], "effective_at": row["changed_at"], "logged": True, "ran": None,
                        "fills": ["shipments"] if row["field"] == "service_code" else [], "booking": [row["station"], row["field"]]} for row in fact.result]
        return fact

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """The bookings that got the new code after the change get the earlier one back. Their IDs are replaced before they are copied."""
        station, field = change["booking"]
        if field != "service_code":
            return None, f"The pipeline does not read {field}", None
        if not change["before_ref"]:
            return None, "The earlier service code is not known", None
        query = ("SELECT tracking_no FROM bookings WHERE dest_station = %s AND service = %s AND booked_at >= %s AND promise_date <= %s "
                 f"ORDER BY tracking_no LIMIT {MOST_BOOKINGS}")
        fact = self._fact(query, (station, change["after_ref"], in_utc(datetime.fromisoformat(change["effective_at"])), max(days)))
        rows = [(self.disguise(row["tracking_no"]),) for row in fact.result]
        fact.result = [{"bookings": len(rows)}]
        fact.request += "\n-- only the count is kept here. The IDs are replaced before they go to the sandbox"
        if not rows:
            return None, "No booking was made with the new code, so there is nothing to undo", fact
        name = re.sub(r"\W", "_", f"bookings_{station}_{change['after_ref']}").lower()[:60]
        return Undo(f"Book station {station} with {change['before_ref']} again", "shipments",
                    f'UPDATE shipments s SET service = %s FROM "{name}" b WHERE b.tracking_no = s.tracking_no', params=(change["before_ref"],),
                    needs=[NeededRows(f"{self.title} (MySQL)", name, [("tracking_no", "text")], rows)]), "", fact

    def about(self) -> str:
        with self.errors():
            row = self._ask("SELECT (SELECT count(*) FROM bookings) AS bookings, (SELECT count(*) FROM service_changes) AS changes")[0]
        return f"{row['bookings']} bookings and {row['changes']} changes of services can be read"
