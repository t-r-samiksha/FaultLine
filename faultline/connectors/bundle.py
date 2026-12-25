"""Read a folder or a ZIP that somebody gave us, into memory. Nothing is written, extracted or run."""
import csv
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .base import PlatformError

MAX_FILES = 300
MAX_FILE = 30 * 1024 * 1024         # bytes, after unpacking
MAX_TOTAL = 100 * 1024 * 1024
MAX_ROWS = 500_000                  # in one table
KINDS = {".csv", ".json", ".jsonl", ".txt", ".log", ".md", ".sql"}


class UnsafeFiles(PlatformError):
    """These files are refused. The message says which and why."""


@dataclass
class Table:
    """The rows of one file, each with the line it came from."""
    file: str
    columns: list[str]
    rows: list[dict]
    lines: list[int]


class Bundle:
    def __init__(self, path: Path | None = None, zipped: bytes | None = None, name: str | None = None):
        self.files: dict[str, bytes] = {}
        self.came_from: dict[str, str] = {}        # for files from a storage server: the exact place of each
        self.total = 0
        self.name = name or (path.stem if path else "files")
        if zipped is not None or (path and path.is_file()):
            self._read_zip(zipped if zipped is not None else self._small(path))
        elif path and path.is_dir():
            self._read_folder(path)
        else:
            raise UnsafeFiles("There is no such folder or ZIP file")
        if not self.files:
            raise UnsafeFiles("There are no files here that FAULTLINE can read: " + ", ".join(sorted(KINDS)))

    @classmethod
    def empty(cls, name: str) -> "Bundle":
        """For files that come one by one, each through _keep."""
        bundle = cls.__new__(cls)
        bundle.files, bundle.came_from, bundle.total, bundle.name = {}, {}, 0, name
        return bundle

    @staticmethod
    def _small(path: Path) -> bytes:
        if path.stat().st_size > MAX_TOTAL:
            raise UnsafeFiles(f"{path.name} is larger than {MAX_TOTAL // 1024 // 1024} MB")
        return path.read_bytes()

    def _keep(self, name: str, size: int, read) -> None:
        """The size is what the file or the ZIP says. What is really read is limited as well, because a ZIP can lie."""
        parts = PurePosixPath(name.replace("\\", "/")).parts
        if not parts or name.startswith(("/", "\\")) or ".." in parts or ":" in name or any(ord(c) < 32 for c in name):
            raise UnsafeFiles(f"Unsafe path in the files: {name[:100]!r}")
        if any(part.startswith((".", "__MACOSX")) for part in parts) or PurePosixPath(name).suffix.lower() not in KINDS:
            return
        if len(self.files) >= MAX_FILES:
            raise UnsafeFiles(f"There are more than {MAX_FILES} files")
        data = read(MAX_FILE + 1) if size <= MAX_FILE else b""
        self.total += len(data)
        if size > MAX_FILE or len(data) > MAX_FILE:
            raise UnsafeFiles(f"{name[:100]} is larger than {MAX_FILE // 1024 // 1024} MB")
        if self.total > MAX_TOTAL:
            raise UnsafeFiles(f"The files together are larger than {MAX_TOTAL // 1024 // 1024} MB")
        self.files["/".join(parts)] = data

    def _read_folder(self, folder: Path) -> None:
        root = folder.resolve()
        for where, folders, names in os.walk(root, followlinks=False):
            folders[:] = sorted(f for f in folders if not f.startswith("."))
            for name in sorted(folders + names):
                path = Path(where, name)
                if path.is_symlink() or not path.resolve().is_relative_to(root):
                    raise UnsafeFiles(f"{path.relative_to(root).as_posix()} is a link to another place")
            for name in sorted(names):
                path = Path(where, name)
                with open(path, "rb") as file:
                    self._keep(path.relative_to(root).as_posix(), path.stat().st_size, file.read)

    def _read_zip(self, data: bytes) -> None:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as pack:
                items = [item for item in pack.infolist() if not item.is_dir()]
                if len(items) > MAX_FILES:
                    raise UnsafeFiles(f"There are more than {MAX_FILES} files")
                for item in items:
                    if item.flag_bits & 1:
                        raise UnsafeFiles(f"{item.filename[:100]} is locked with a password")
                    if item.external_attr >> 16 & 0o170000 == 0o120000:
                        raise UnsafeFiles(f"{item.filename[:100]} is a link to another place")
                    with pack.open(item) as file:
                        self._keep(item.filename, item.file_size, file.read)
        except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError, RuntimeError) as error:
            raise UnsafeFiles(f"This ZIP file cannot be read ({type(error).__name__})") from None
        self._drop_outer_folder()

    def _drop_outer_folder(self) -> None:
        """A ZIP often holds one folder with everything in it."""
        first = {name.split("/")[0] for name in self.files}
        if len(first) == 1 and all("/" in name for name in self.files) and not first & {"sql", "tables", "logs"}:
            self.files = {name.split("/", 1)[1]: data for name, data in self.files.items()}

    # --- What is in a file ---

    def text(self, name: str) -> str:
        data = self.files[name]
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else encoding)
                return text.replace("\r\n", "\n").replace("\x00", "")
            except UnicodeDecodeError:
                continue
        raise UnsafeFiles(f"{name} is not text")

    def table(self, name: str) -> Table | None:
        """The rows of a CSV or JSON file, or None when it holds no table."""
        text = self.text(name)
        try:
            if name.lower().endswith((".json", ".jsonl")):
                return self._json_table(name, text)
            if name.lower().endswith((".csv", ".txt", ".log")):
                return self._csv_table(name, text)
        except (csv.Error, ValueError, RecursionError):
            return None
        return None

    @staticmethod
    def _json_table(name: str, text: str) -> Table | None:
        try:
            data, by_line = json.loads(text), False
        except ValueError:
            data, by_line = [json.loads(line) for line in text.splitlines() if line.strip()], True
        if isinstance(data, dict):          # {"items": [...]}: the only list in it
            lists = [value for value in data.values() if isinstance(value, list)]
            data = lists[0] if len(lists) == 1 else None
        if not isinstance(data, list) or not data or not all(isinstance(row, dict) for row in data) or len(data) > MAX_ROWS:
            return None
        columns = list(dict.fromkeys(key for row in data for key in row))
        numbers = [n for n, line in enumerate(text.splitlines(), 1) if line.strip()] if by_line else item_lines(text, len(data))
        return Table(name, columns, [{c: as_text(row.get(c)) for c in columns} for row in data], numbers)

    @staticmethod
    def _csv_table(name: str, text: str) -> Table | None:
        head = text.split("\n", 1)[0]
        mark = max(",;\t|", key=head.count)
        if not head.count(mark):
            return None
        csv.field_size_limit(1024 * 1024)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=mark)
        columns = [c.strip() for c in next(reader)]
        if len(set(columns)) != len(columns) or not all(re.fullmatch(r"[^\W\d][\w .%()/-]*", c) for c in columns):
            return None
        rows, lines, before = [], [], reader.line_num
        for row in reader:
            if row and len(row) != len(columns):
                return None
            if row:
                rows.append({c: value.strip() if value.strip() else None for c, value in zip(columns, row)})
                lines.append(before + 1)
            before = reader.line_num
            if len(rows) > MAX_ROWS:
                raise UnsafeFiles(f"{name} has more than {MAX_ROWS} rows")
        return Table(name, columns, rows, lines)        # no rows is fine: an empty table is a fact too


def item_lines(text: str, many: int) -> list[int]:
    """The line on which each item of a JSON list starts. The list is the first one that holds an object."""
    at, line, lines, reader = re.search(r"\[\s*\{", text).start() + 1, 1, [], json.JSONDecoder()
    line += text.count("\n", 0, at)
    while len(lines) < many:
        start = text.index("{", at)
        line += text.count("\n", at, start)
        lines.append(line)
        _, end = reader.raw_decode(text, start)
        line, at = line + text.count("\n", start, end), end
    return lines


def as_text(value) -> str | None:
    if value is None or isinstance(value, str):
        return value or None
    return json.dumps(value, ensure_ascii=False)
