"""The company's booking system, in MySQL. It decides the service code of each parcel. shipments in PostgreSQL is loaded from here.

Only the company uses this file. Without COMPANY_BOOKINGS there is no such system, and everything else works as before."""
import os
from datetime import timedelta, timezone
from urllib.parse import urlsplit

from . import settings

KEEP_DAYS = 3           # older bookings are in the company's archive
TABLES = ["""CREATE TABLE IF NOT EXISTS bookings (tracking_no varchar(20) PRIMARY KEY, service varchar(40) NOT NULL, priority varchar(20) NOT NULL,
    dest_station varchar(10) NOT NULL, promise_date date NOT NULL, booked_at datetime NOT NULL, INDEX (dest_station, booked_at))""",
          """CREATE TABLE IF NOT EXISTS station_services (station varchar(10) PRIMARY KEY, service_code varchar(40) NOT NULL, pickup_until varchar(10) NOT NULL)""",
          """CREATE TABLE IF NOT EXISTS service_changes (change_id int AUTO_INCREMENT PRIMARY KEY, ticket varchar(20), station varchar(10) NOT NULL, field varchar(40) NOT NULL,
    old_value varchar(40), new_value varchar(40) NOT NULL, changed_at datetime NOT NULL)"""]


def address() -> str | None:
    return os.getenv("COMPANY_BOOKINGS")


def connect():
    import pymysql
    at = urlsplit(address())
    return pymysql.connect(host=at.hostname, port=at.port, user=at.username, password=at.password, database=at.path.strip("/"), autocommit=True, connect_timeout=5)


def plain_utc(when):
    return when.astimezone(timezone.utc).replace(tzinfo=None)


def start_again(conn) -> None:
    """The bookings of the last days, as on a normal day. Each was made at noon on the day before the promise, or later."""
    if not address():
        return
    first = settings.TODAY - timedelta(days=KEEP_DAYS - 1)
    rows = conn.execute("SELECT tracking_no, service, priority, dest_station, promise_date FROM shipments WHERE promise_date >= %s ORDER BY tracking_no", (first,)).fetchall()
    with connect() as db, db.cursor() as cursor:
        for table in TABLES:
            cursor.execute(table)
        for table in ("bookings", "station_services", "service_changes"):
            cursor.execute(f"TRUNCATE {table}")
        cursor.executemany("INSERT INTO bookings VALUES (%s, %s, %s, %s, %s, %s)",
                           [(*row, plain_utc(settings.day_start(row[4]) - timedelta(hours=12) + timedelta(seconds=n % 2000))) for n, row in enumerate(rows)])
        cursor.executemany("INSERT INTO station_services VALUES (%s, %s, '18:00')",
                           conn.execute("SELECT station_code, (SELECT min(service) FROM shipments) FROM stations WHERE kind = 'station' ORDER BY 1").fetchall())


def change(station: str, field: str, value: str, at, ticket: str | None) -> None:
    if field not in ("service_code", "pickup_until"):
        raise ValueError(field)
    with connect() as db, db.cursor() as cursor:
        cursor.execute(f"SELECT {field} FROM station_services WHERE station = %s", (station,))
        before = cursor.fetchone()[0]
        cursor.execute(f"UPDATE station_services SET {field} = %s WHERE station = %s", (value, station))
        cursor.execute("INSERT INTO service_changes (ticket, station, field, old_value, new_value, changed_at) VALUES (%s, %s, %s, %s, %s, %s)",
                       (ticket, station, field, before, value, plain_utc(at)))


def book_with(conn, station: str, code: str, since) -> None:
    """Every booking for this station from this moment gets the new code, here and in the copy that the pipeline reads."""
    with connect() as db, db.cursor() as cursor:
        cursor.execute("UPDATE bookings SET service = %s WHERE dest_station = %s AND booked_at >= %s", (code, station, plain_utc(since)))
        cursor.execute("SELECT tracking_no FROM bookings WHERE dest_station = %s AND booked_at >= %s", (station, plain_utc(since)))
        numbers = [row[0] for row in cursor.fetchall()]
    conn.execute("UPDATE shipments SET service = %s WHERE tracking_no = ANY(%s)", (code, numbers))
