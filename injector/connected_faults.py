"""Faults that need one of the company's other systems. Each works only when that system runs. FAULTLINE must never read this file."""
import random
from datetime import timedelta

from mini_fedex import bookings, devices, generate, pipeline, settings

from .faults import _log


def scanners_send_late(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """In MongoDB: one station's scanners send at the end of the day. Harmless while the pipeline uses the time of the scan."""
    station, other = pick.sample(generate.STATIONS, 2)
    at = settings.day_start(settings.TODAY) + timedelta(hours=3)
    devices.change(other, "volume", "3", at - timedelta(hours=9), None)        # an ordinary change
    devices.change(station, "sync_mode", "end_of_day", at, change_id)
    devices.send_at_end_of_day(conn, station, at)
    return change_id, station


def use_server_time(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """In PostgreSQL: new SQL takes the time when the server received the delivery scan. Harmless while scans arrive at once."""
    at = now or settings.day_start(settings.TODAY) + timedelta(hours=2)
    good = (settings.MODELS_DIR / "int_journey.sql").read_text(encoding="utf-8")
    old = "max(event_at)     FILTER (WHERE event_type = 'DELIVERED')        AS delivered_at"
    if good.count(old) != 1:
        raise RuntimeError("int_journey.sql changed; update use_server_time to match")
    version = pipeline.deploy(conn, "int_journey", good.replace(old, old.replace("max(event_at)    ", "max(received_at) ")), at)
    _log(conn, change_id, "code", "int_journey", "Use the server clock for deliveries, scanner clocks can drift", at, f"v{version - 1}", f"v{version}")
    return change_id, None


def new_service_code(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """In MySQL: the booking system gives one station a new service code. The promises still have the old one, so 10:30 is used."""
    station, other = pick.sample(generate.STATIONS[:8], 2)      # the ninth has no promise of its own
    code = pick.choice(["PO_NEXT_DAY", "OVERNIGHT_PRIORITY", "PRIO_ON"])
    at = settings.day_start(settings.TODAY) - timedelta(hours=13)
    bookings.change(other, "pickup_until", "17:30", at + timedelta(hours=1), None)      # an ordinary change
    bookings.change(station, "service_code", code, at, change_id)
    bookings.book_with(conn, station, code, at)
    return change_id, station


FAULTS = {
    "new_service_code": [new_service_code],                         # starts in MySQL
    "scanners_and_sql": [scanners_send_late, use_server_time],      # breaks only together: one half in MongoDB, one in PostgreSQL
    "scanners_only": [scanners_send_late],                          # harmless alone
    "server_time_only": [use_server_time],                          # harmless alone
}
EXPECTED = {"scanners_and_sql": ("PROVEN", None), "new_service_code": ("PROVEN", None)}
NEEDS = {"new_service_code": bookings.address, "scanners_and_sql": devices.address, "scanners_only": devices.address}     # fault -> the address it needs
