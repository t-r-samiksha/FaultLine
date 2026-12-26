"""What every connector to a MongoDB system shares: a login that cannot write, and exact requests.

A company makes a class from this. It sets name, title, address, can_prove and checked_collection, and adds changes, undo and about (see others.py)."""
import json

from .base import PlatformError, PlatformUnavailable

WRITES = {"insert", "update", "remove", "createCollection", "dropCollection", "dropDatabase", "createIndex", "createUser", "grantRole", "anyAction"}
NOT_ALLOWED = 13        # MongoDB's own number for this error


class MongoSystem:
    kind, tested = "MongoDB", "A real MongoDB 7 server in Docker"
    checked_collection: str         # one collection that this login must not be able to change

    def __init__(self, url: str, disguise=None):
        try:
            import pymongo
            from pymongo.errors import PyMongoError
        except ImportError:
            raise PlatformUnavailable("The library pymongo is not installed. Install FAULTLINE with the extra [mongodb]") from None
        self._error, self.disguise = PyMongoError, disguise
        try:
            self.client = pymongo.MongoClient(url, serverSelectionTimeoutMS=3000, connectTimeoutMS=3000, socketTimeoutMS=20000, tz_aware=True)
            self.db = self.client.get_default_database()
            self._refuse_if_writable()
        except PyMongoError as error:
            raise PlatformUnavailable(f"MongoDB does not answer ({type(error).__name__})") from None

    def _refuse_if_writable(self) -> None:
        """Try a write that would change nothing. It must be refused. Then read the rights of this login, for every collection."""
        try:
            self.db.command("update", self.checked_collection, updates=[{"q": {"_id": "no such document"}, "u": {"$set": {"checked": True}}}])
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
