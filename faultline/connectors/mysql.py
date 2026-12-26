"""What every connector to a MySQL system shares: a login that cannot write, one snapshot, and exact requests.

A company makes a class from this. It sets name, title, address, can_prove and checked_table, and adds changes, undo and about (see others.py)."""
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import unquote, urlsplit

from .base import Fact, PlatformError, PlatformUnavailable

MAY = {"USAGE", "SELECT", "SHOW VIEW"}          # everything else is too much
NOT_ALLOWED = {1142, 1143, 1227}                # MySQL's own numbers for "command denied"


class MySqlSystem:
    kind, tested = "MySQL", "A real MySQL 8.4 server in Docker"
    checked_table: str              # one table that this login must not be able to change

    def __init__(self, url: str, disguise=None):
        try:
            import pymysql
        except ImportError:
            raise PlatformUnavailable("The library PyMySQL is not installed. Install FAULTLINE with the extra [mysql]") from None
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
            self._ask(f"DELETE FROM {self.checked_table} WHERE 1 = 0")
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

    def _fact(self, query: str, values: tuple = ()) -> Fact:
        with self.errors():
            return Fact(f"{self.title} (MySQL)", f"{query}\n-- parameters: {[plain(v) for v in values]}", self._ask(query, values))


def in_utc(when: datetime) -> datetime:
    """MySQL keeps times without a zone. This connection uses UTC."""
    return (when + timedelta(0)).astimezone(timezone.utc).replace(tzinfo=None)


def plain(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return float(value) if isinstance(value, Decimal) else value
