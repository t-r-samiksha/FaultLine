"""Read the company's booking system in MySQL: how each station's services are set, with the history, and the bookings made with a setting."""
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import unquote, urlsplit

from .base import Fact, NeededRows, PlatformError, PlatformUnavailable, Undo

MAY = {"USAGE", "SELECT", "SHOW VIEW"}          # everything else is too much
NOT_ALLOWED = {1142, 1143, 1227}                # MySQL's own numbers for "command denied"
MOST_BOOKINGS = 200_000


class BookingSystem:
    name, title, kind, address = "booking_system", "Booking system", "MySQL", "CONNECT_BOOKINGS"
    can_prove = "PROVEN for the service code of a station"
    tested = "A real MySQL 8.4 server in Docker"

    def __init__(self, url: str, disguise):
        try:
            import pymysql
        except ImportError:
            raise PlatformUnavailable("The library PyMySQL is not installed. See requirements-connectors.txt") from None
        self._errors, self.disguise, at = pymysql.err, disguise, urlsplit(url)
        with self.errors():
            self.conn = pymysql.connect(host=at.hostname, port=at.port or 3306, user=unquote(at.username or ""), password=unquote(at.password or ""),
                                        database=at.path.strip("/"), connect_timeout=3, read_timeout=25, autocommit=True,
                                        cursorclass=pymysql.cursors.DictCursor, init_command="SET time_zone = '+00:00'")
        try:
            with self.errors():
                self._refuse_if_writable()
                self._ask("SET SESSION max_execution_time = 20000")
                self._ask("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                self._ask("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        except BaseException:
            self.close()
            raise

    @contextmanager
    def errors(self):
        """The message of the server can hold its address or the login, so only the kind of error is kept."""
        try:
            yield
        except (self._errors.MySQLError, OSError) as error:
            raise PlatformUnavailable(f"MySQL does not answer ({type(error).__name__}{f' {error.args[0]}' if error.args else ''})") from None

    def _refuse_if_writable(self) -> None:
        """Try a write that would change nothing. It must be refused. Then read every right of this login."""
        try:
            self._ask("DELETE FROM bookings WHERE 1 = 0")
        except self._errors.MySQLError as error:
            if error.args[0] not in NOT_ALLOWED:
                raise
        else:
            raise PlatformError("This login can write to MySQL. FAULTLINE needs a read-only login")
        for row in self._ask("SHOW GRANTS"):
            rights = re.match(r"GRANT (.+?) ON ", next(iter(row.values())))
            if not rights or (more := {right.split("(")[0].strip().upper() for right in rights[1].split(",")} - MAY):
                raise PlatformError(f"This login may do more than read in MySQL{f': {', '.join(sorted(more))}' if rights else ''}. FAULTLINE needs a read-only login")

    def close(self) -> None:
        try:
            self.conn.close()
        except self._errors.MySQLError:
            pass                    # it was gone already

    def _ask(self, query: str, values: tuple = ()) -> list[dict]:
        with self.conn.cursor() as cursor:
            cursor.execute(query, values)
            return [{name: plain(value) for name, value in row.items()} for row in cursor.fetchall()]

    def _fact(self, query: str, values: tuple) -> Fact:
        with self.errors():
            return Fact(f"{self.title} (MySQL)", f"{query}\n-- parameters: {[plain(v) for v in values]}", self._ask(query, values))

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


def in_utc(when: datetime) -> datetime:
    """MySQL keeps times without a zone. This connection uses UTC."""
    return (when + timedelta(0)).astimezone(timezone.utc).replace(tzinfo=None)


def plain(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return float(value) if isinstance(value, Decimal) else value
