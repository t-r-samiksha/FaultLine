"""The company's scanner platform, in MongoDB: what each scanner recorded, and how it is set. raw_scans in PostgreSQL is loaded from here.

Only the company uses this file. Without COMPANY_SCANNERS there is no such system, and everything else works as before."""
import os
from datetime import timedelta

from . import settings

KEEP_DAYS = 3           # the devices' own records are large, so the company keeps only a few days
SETTINGS = {"sync_mode": ("live", ["received_at"]), "volume": ("5", []), "screen_language": ("en", [])}     # its usual value, and the fields of an event it changes


def address() -> str | None:
    return os.getenv("COMPANY_SCANNERS")


def open_db():
    import pymongo
    return pymongo.MongoClient(address(), serverSelectionTimeoutMS=5000, tz_aware=True).get_default_database()


def start_again(conn) -> None:
    """Every scanner as on a normal day, and the devices' records of the last days."""
    if not address():
        return
    db = open_db()
    for name in ("setting_types", "scanner_settings", "scanner_settings_history", "device_events"):
        db[name].delete_many({})
    db.setting_types.insert_many([{"_id": name, "changes_fields": fields} for name, (_, fields) in SETTINGS.items()])
    stations = [row[0] for row in conn.execute("SELECT station_code FROM stations ORDER BY 1")]
    db.scanner_settings.insert_many([{"_id": code, **{name: usual for name, (usual, _) in SETTINGS.items()}} for code in stations])
    rows = conn.execute("SELECT scan_id, station_code, event_type, event_at, received_at FROM raw_scans WHERE event_at >= %s ORDER BY scan_id",
                        (settings.day_start(settings.TODAY) - timedelta(days=KEEP_DAYS - 1),)).fetchall()
    db.device_events.insert_many([{"scan_id": scan, "station": station, "type": kind, "made_at": at, "ready_at": received, "sent_at": received, "sync_mode": "live"}
                                  for scan, station, kind, at, received in rows])
    db.device_events.create_index([("station", 1), ("made_at", 1)])
    db.scanner_settings_history.create_index("changed_at")


def change(station: str, setting: str, value: str, at, ticket: str | None) -> None:
    db = open_db()
    before = db.scanner_settings.find_one({"_id": station})[setting]
    db.scanner_settings.update_one({"_id": station}, {"$set": {setting: value}})
    db.scanner_settings_history.insert_one({"station": station, "setting": setting, "before": before, "after": value, "changed_at": at, "changed_by": "device desk", "ticket": ticket})


def send_at_end_of_day(conn, station: str, at) -> None:
    """The scanners of one station keep today's scans until 16:00 in Chicago. The time of each scan stays right."""
    import pymongo
    sent = settings.day_start(settings.TODAY) + timedelta(hours=22)
    db = open_db()
    late = [doc["scan_id"] for doc in db.device_events.find({"station": station, "made_at": {"$gte": at}}, {"scan_id": 1})]
    times = {scan: sent + timedelta(seconds=n % 600) for n, scan in enumerate(late)}
    db.device_events.bulk_write([pymongo.UpdateOne({"scan_id": scan}, {"$set": {"sent_at": when, "sync_mode": "end_of_day"}}) for scan, when in times.items()])
    with conn.cursor() as cursor:
        cursor.executemany("UPDATE raw_scans SET received_at = %s WHERE scan_id = %s", [(when, scan) for scan, when in times.items()])
