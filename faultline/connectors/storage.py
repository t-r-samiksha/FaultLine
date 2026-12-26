"""Read incident folders and archived tables from S3-compatible storage. Everything else is the same as for files on this computer.

What it expects in the bucket:
incidents/NAME/...           one incident, in the layout of incident_files/template in FAULTLINE's repository. incidents/NAME.zip works too
archive/TABLE/*.csv          parts of a table that is too large to keep in every incident, such as one file for each day
"""
import os
import re
import secrets
from urllib.parse import unquote, urlsplit

from .base import PlatformError, PlatformUnavailable
from .bundle import KINDS, MAX_FILE, MAX_FILES, MAX_TOTAL, Bundle, UnsafeFiles

NAME = r"[A-Za-z0-9][\w .-]{0,80}"


class Storage:
    name, title, kind, address = "storage", "File storage", "S3-compatible", "CONNECT_STORAGE"
    can_prove = "PROVEN when an incident folder has the SQL and the input tables, also from the archive"
    tested = "A real SeaweedFS server in Docker. Not tested with Amazon S3"

    def __init__(self, url: str):
        """url: s3://KEY:SECRET@host:port/bucket. s3+http:// is only for a server on this computer or in its own Docker network."""
        try:
            import boto3
            from botocore.config import Config
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError:
            raise PlatformUnavailable("The library boto3 is not installed. Install FAULTLINE with the extra [s3]") from None
        at = urlsplit(url)
        if at.scheme not in ("s3", "s3+http") or not at.hostname or not at.path.strip("/"):
            raise PlatformError("Use s3://KEY:SECRET@host/bucket")
        self._errors, self._refused = (BotoCoreError, ClientError), ClientError
        self.bucket = at.path.strip("/")
        server = f"{'http' if at.scheme == 's3+http' else 'https'}://{at.hostname}{f':{at.port}' if at.port else ''}"
        self.s3 = boto3.client("s3", endpoint_url=server, aws_access_key_id=unquote(at.username or ""), aws_secret_access_key=unquote(at.password or ""),
                               region_name=os.getenv("AWS_REGION", "us-east-1"),
                               config=Config(connect_timeout=3, read_timeout=20, retries={"max_attempts": 2}, s3={"addressing_style": "path"}))
        self._refuse_if_writable()

    def _call(self, what: str, **more):
        try:
            return getattr(self.s3, what)(Bucket=self.bucket, **more)
        except self._errors as error:       # the text can hold the address and the key
            code = error.response["Error"]["Code"] if isinstance(error, self._refused) else type(error).__name__
            raise PlatformUnavailable(f"The storage does not answer as expected ({code})") from None

    def _refuse_if_writable(self) -> None:
        """Try to delete a file that does not exist. A key that can only read is not allowed even that."""
        try:
            self.s3.delete_object(Bucket=self.bucket, Key=f"faultline-check/{secrets.token_hex(16)}")
        except self._refused as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 403:
                raise PlatformUnavailable("The rights of this storage key could not be checked") from None
            self._call("list_objects_v2", MaxKeys=1)        # a wrong key is refused as well, so it must be able to read
            return
        except self._errors as error:
            raise PlatformUnavailable(f"The storage cannot be reached ({type(error).__name__})") from None
        raise PlatformError("This storage key can delete files. FAULTLINE needs a read-only key")

    def close(self) -> None:
        self.s3.close()

    def about(self) -> str:
        return f"{len(self.incidents())} incident folders can be read in the bucket {self.bucket}"

    def _list(self, prefix: str) -> list[dict]:
        found, more = [], {}
        while True:
            page = self._call("list_objects_v2", Prefix=prefix, **more)
            found += [item for item in page.get("Contents", []) if not item["Key"].endswith("/")]
            if len(found) > 20 * MAX_FILES:
                raise UnsafeFiles(f"There are too many files under {prefix}")
            if not page.get("IsTruncated"):
                return sorted(found, key=lambda item: item["Key"])
            more = {"ContinuationToken": page["NextContinuationToken"]}

    def incidents(self) -> list[str]:
        names = {item["Key"].split("/")[1] for item in self._list("incidents/")}
        return sorted(name for name in names if re.fullmatch(NAME, name))

    def _read(self, item: dict):
        """A function that reads at most this many bytes, as Bundle wants it."""
        def read(most: int) -> bytes:
            body = self._call("get_object", Key=item["Key"])["Body"]
            try:
                return body.read(most)
            except self._errors as error:
                raise PlatformUnavailable(f"A file of the storage could not be read ({type(error).__name__})") from None
            finally:
                body.close()
        return read

    def _from(self, item: dict) -> str:
        """Where a file came from, for the evidence. The ETag changes when somebody changes the file."""
        return f"s3://{self.bucket}/{item['Key']}, ETag {str(item['ETag']).strip(chr(34))}, changed {item['LastModified'].isoformat()}"

    def open(self, name: str) -> Bundle:
        """One incident, in memory, with the archived tables that its SQL reads and that are not in it."""
        if name not in self.incidents():
            raise UnsafeFiles("There is no such incident in the storage")
        if name.endswith(".zip"):
            item = next(item for item in self._list(f"incidents/{name}") if item["Key"] == f"incidents/{name}")
            if item["Size"] > MAX_TOTAL:
                raise UnsafeFiles(f"{name} is larger than {MAX_TOTAL // 1024 // 1024} MB")
            bundle = Bundle(zipped=self._read(item)(MAX_TOTAL + 1), name=name.removesuffix(".zip"))
            bundle.came_from = dict.fromkeys(bundle.files, self._from(item))
        else:
            start, bundle = f"incidents/{name}/", Bundle.empty(name)
            for item in self._list(start):
                bundle._keep(item["Key"].removeprefix(start), item["Size"], self._read(item))
                bundle.came_from[item["Key"].removeprefix(start)] = self._from(item)
            if not bundle.files:
                raise UnsafeFiles("There are no files here that FAULTLINE can read: " + ", ".join(sorted(KINDS)))
        self._add_archive(bundle)
        return bundle

    def _add_archive(self, bundle: Bundle) -> None:
        """Join the parts of each archived table. Every part must have the same first line."""
        from .postgres import tables_read
        read = {table for file in bundle.files if file.endswith(".sql") for table in tables_read(bundle.text(file))}
        there = {file.split("/")[1].rpartition(".")[0] for file in bundle.files if file.startswith("tables/")}
        for table in sorted(read - there):
            parts = [item for item in self._list(f"archive/{table}/") if item["Key"].endswith(".csv")]
            if not parts:
                continue
            if sum(item["Size"] for item in parts) > MAX_FILE:
                raise UnsafeFiles(f"The archive of {table} is larger than {MAX_FILE // 1024 // 1024} MB")
            texts = [self._read(item)(MAX_FILE).replace(b"\r\n", b"\n").strip(b"\n") for item in parts]
            first = texts[0].split(b"\n", 1)[0]
            if any(text.split(b"\n", 1)[0] != first for text in texts):
                raise UnsafeFiles(f"The parts of the archive of {table} have different columns")
            joined = b"\n".join([first, *(text.split(b"\n", 1)[1] for text in texts if b"\n" in text)]) + b"\n"
            bundle._keep(f"tables/{table}.csv", len(joined), lambda most, data=joined: data[:most])
            bundle.came_from[f"tables/{table}.csv"] = f"{len(parts)} archived parts, joined: {self._from(parts[0])}; to {self._from(parts[-1])}"
