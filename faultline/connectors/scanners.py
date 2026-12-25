"""Read the company's scanner platform in MongoDB: the settings of the scanners with their history, and what each device recorded."""
import json
import re
from datetime import date, datetime, time, timedelta, timezone

from .base import Fact, NeededRows, PlatformError, PlatformUnavailable, Undo

WRITES = {"insert", "update", "remove", "createCollection", "dropCollection", "dropDatabase", "createIndex", "createUser", "grantRole", "anyAction"}
NOT_ALLOWED = 13        # MongoDB's own number for this error
MOST_EVENTS = 200_000
SENT_LATER = "sync_mode"        # the setting that decides when a scanner sends its events


class ScannerPlatform:
    name, title, kind, address = "scanner_platform", "Scanner platform", "MongoDB", "CONNECT_SCANNERS"
    can_prove = "PROVEN for the setting that decides when scanners send. SUPPORTED at best for others"
    tested = "A real MongoDB 7 server in Docker"

    def __init__(self, url: str, disguise=None):
        try:
            import pymongo
            from pymongo.errors import PyMongoError
        except ImportError:
            raise PlatformUnavailable("The library pymongo is not installed. See requirements-connectors.txt") from None
        self._error = PyMongoError
        try:
            self.client = pymongo.MongoClient(url, serverSelectionTimeoutMS=3000, connectTimeoutMS=3000, socketTimeoutMS=20000, tz_aware=True)
            self.db = self.client.get_default_database()
            self._refuse_if_writable()
        except PyMongoError as error:
            raise PlatformUnavailable(f"MongoDB does not answer ({type(error).__name__})") from None

    def _refuse_if_writable(self) -> None:
        """Try a write that would change nothing. It must be refused. Then read the rights of this login, for every collection."""
        try:
            self.db.command("update", "scanner_settings", updates=[{"q": {"_id": "no such scanner"}, "u": {"$set": {"checked": True}}}])
        except self._error as error:
            if getattr(error, "code", None) != NOT_ALLOWED:
                raise
        else:
            raise PlatformError("This login can write to MongoDB. FAULTLINE needs a read-only login")
        rights = self.db.command("connectionStatus", showPrivileges=True)["authInfo"]["authenticatedUserPrivileges"]
        if writes := WRITES & {action for right in rights for action in right["actions"]}:
            raise PlatformError(f"This login may {', '.join(sorted(writes))} in MongoDB. FAULTLINE needs a read-only login")

    def close(self) -> None:
        self.client.close()

    def _find(self, collection: str, query: dict, fields: dict, sort: str, most: int = 1000) -> tuple[str, list[dict]]:
        """The exact request as text, and the documents."""
        request = f"db.{collection}.find({json.dumps(query, default=lambda when: when.isoformat())}, {json.dumps(fields)}).sort({{\"{sort}\": 1}}).limit({most})"
        try:
            return request, list(self.db[collection].find(query, fields).sort(sort, 1).limit(most))
        except self._error as error:
            raise PlatformUnavailable(f"MongoDB does not answer ({type(error).__name__})") from None

    def changes(self, since: datetime, until: datetime) -> Fact:
        """The platform's own list of settings says which fields of an event each setting changes."""
        what, kinds = self._find("setting_types", {}, {"changes_fields": 1}, "_id")
        reaches = {kind["_id"]: ["raw_scans"] if kind.get("changes_fields") else [] for kind in kinds}
        request, found = self._find("scanner_settings_history", {"changed_at": {"$gte": since, "$lt": until}}, {"_id": 0}, "changed_at")
        rows = [{"ref": str(doc.get("ticket") or f"scanners.{doc['station']}.{doc['setting']} at {doc['changed_at'].isoformat()}"), "layer": "config",
                 "target": f"scanners.{doc['station']}.{doc['setting']}",
                 "summary": f"Scanners of station {doc['station']}: {doc['setting']} set from {doc.get('before')} to {doc.get('after')}",
                 "before_ref": text(doc.get("before")), "after_ref": text(doc.get("after")), "effective_at": doc["changed_at"].astimezone(timezone.utc).isoformat(),
                 "logged": True, "ran": None, "fills": reaches.get(doc["setting"]), "scanner": [str(doc["station"]), str(doc["setting"])]} for doc in found]
        return Fact(f"{self.title} (MongoDB)", f"{request}\n-- and, for what each setting changes:\n{what}", rows)

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """Each device kept the time when an event was ready to send. Without the change the server would have received it then."""
        station, setting = change["scanner"]
        if setting != SENT_LATER:
            return None, f"The scanner platform does not record what {setting} would have given before", None
        after = datetime.fromisoformat(change["effective_at"])
        until = datetime.combine(max(days), time(), timezone.utc) + timedelta(days=2)
        request, events = self._find("device_events", {"station": station, "sync_mode": change["after_ref"], "made_at": {"$gte": after, "$lt": until}},
                                     {"_id": 0, "scan_id": 1, "ready_at": 1, "sent_at": 1}, "scan_id", MOST_EVENTS)
        waits = sorted((doc["sent_at"] - doc["ready_at"]).total_seconds() / 60 for doc in events if doc.get("sent_at") and doc.get("ready_at"))
        fact = Fact(f"{self.title} (MongoDB)", request, [{"events": len(events), "events_with_both_times": len(waits),
                                                        "middle_wait_minutes": round(waits[len(waits) // 2], 1) if waits else None}])
        if not waits:
            return None, "No event was recorded with this setting, so there is nothing to undo", fact
        name = re.sub(r"\W", "_", f"events_{station}_{setting}").lower()[:60]
        rows = [(doc["scan_id"], doc["ready_at"].isoformat()) for doc in events if doc.get("ready_at")]
        return Undo(f"Let station {station} send each scan when it was made ({setting} {change['before_ref']})", "raw_scans",
                    f'UPDATE raw_scans r SET received_at = e.ready_at FROM "{name}" e WHERE e.scan_id = r.scan_id',
                    needs=[NeededRows(f"{self.title} (MongoDB)", name, [("scan_id", "bigint"), ("ready_at", "timestamptz")], rows)]), "", fact

    def about(self) -> str:
        _, kinds = self._find("setting_types", {}, {"_id": 1}, "_id")
        _, newest = self._find("scanner_settings_history", {}, {"changed_at": 1, "_id": 0}, "changed_at")
        return f"{len(kinds)} kinds of settings, {len(newest)} changes kept" + (f", the newest on {newest[-1]['changed_at'].date()}" if newest else "")


def text(value) -> str | None:
    return None if value is None else str(value)
