"""Incident folders in a real S3-compatible server. The rest is tested in test_files.py. docker compose -f tests/docker-compose.yml --profile more up -d --wait"""
import csv
import io
import json
import socket
import zipfile
from pathlib import Path

import pytest

from faultline.connectors.base import PlatformError, PlatformUnavailable
from faultline.connectors.bundle import UnsafeFiles
from faultline.connectors.files import FilesConnector
from faultline.connectors.storage import Storage
from faultline.formats import VerdictType
from faultline.investigate import investigate
from faultline.open_files import make_plan

EXAMPLES, BUCKET = Path(__file__).parents[1] / "incident_files", "incidents-and-archive"
READER = f"s3+http://faultline-reader:reader-secret@127.0.0.1:8333/{BUCKET}"
OWNER = f"s3+http://company:company-secret@127.0.0.1:8333/{BUCKET}"


def as_company():
    import boto3
    from botocore.config import Config
    return boto3.client("s3", endpoint_url="http://127.0.0.1:8333", aws_access_key_id="company", aws_secret_access_key="company-secret", region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))


def fill(s3) -> None:
    """The complete example without its calls, which go to the archive as one file for each day. Then the other examples."""
    files, days = {}, {}
    if BUCKET not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
        s3.create_bucket(Bucket=BUCKET)
    with zipfile.ZipFile(EXAMPLES / "complete.zip") as pack:
        for name in pack.namelist():
            if name != "tables/calls.csv":
                files[f"incidents/complete/{name}"] = pack.read(name)
        first, *rows = csv.reader(io.StringIO(pack.read("tables/calls.csv").decode()))
    for row in rows:
        days.setdefault(row[first.index("received_at")][:10], []).append(row)
    for day, calls in days.items():
        text = io.StringIO()
        csv.writer(text, lineterminator="\n").writerows([first, *calls])
        files[f"archive/calls/{day}.csv"] = text.getvalue().encode()
    for folder in ("logs_only", "messy"):
        files |= {f"incidents/{path.relative_to(EXAMPLES).as_posix()}": path.read_bytes() for path in (EXAMPLES / folder).rglob("*") if path.is_file()}
    for key, data in files.items():
        s3.put_object(Bucket=BUCKET, Key=key, Body=data)


@pytest.fixture(scope="module", autouse=True)
def filled():
    try:
        socket.create_connection(("127.0.0.1", 8333), timeout=2).close()
    except OSError:
        pytest.skip("The file storage is not running")
    fill(as_company())


@pytest.fixture
def owner():
    """The company's own key, for putting files there. What a test adds, it removes."""
    s3, added = as_company(), []

    def put(key: str, data: bytes):
        s3.put_object(Bucket=BUCKET, Key=key, Body=data)
        added.append(key)
    yield put
    for key in added:
        s3.delete_object(Bucket=BUCKET, Key=key)


def look(name: str, folder):
    bundle = Storage(READER).open(name)
    plan, _, _ = make_plan(bundle)
    with FilesConnector(bundle, plan) as connector:
        return bundle, investigate(connector, connector.main_metric, folder=folder)


def test_an_incident_from_storage_is_proven_with_the_archived_calls(tmp_path):
    bundle, run = look("complete", tmp_path)
    assert run.verdict.verdict == VerdictType.PROVEN
    assert bundle.came_from["tables/calls.csv"].startswith("9 archived parts")
    metric = next(e for e in run.evidence if "Read metric.csv" in e.request)
    assert "s3://incidents-and-archive/incidents/complete/metric.csv, ETag " in metric.request and "changed 20" in metric.request
    assert "reader-secret" not in (tmp_path / f"{run.incident_id}.json").read_text(encoding="utf-8")


def test_without_the_archive_nothing_is_proven(tmp_path, monkeypatch):
    monkeypatch.setattr(Storage, "_add_archive", lambda self, bundle: None)
    _, run = look("complete", tmp_path)
    assert run.verdict.verdict != VerdictType.PROVEN and "calls" in json.dumps(run.verdict.model_dump(mode="json"))


def test_a_folder_with_only_logs(tmp_path):
    assert look("logs_only", tmp_path)[1].verdict.verdict == VerdictType.SUPPORTED


def test_a_key_that_can_write_is_refused():
    with pytest.raises(PlatformError, match="can delete files"):
        Storage(OWNER)


@pytest.mark.parametrize("url", [READER.replace("reader-secret", "not-the-secret"), READER.replace("8333", "1"), READER.replace("incidents-and-archive", "no-such-bucket")])
def test_a_storage_that_cannot_be_read_says_so_without_the_secret(url):
    with pytest.raises(PlatformUnavailable) as problem:
        Storage(url)
    assert "secret" not in str(problem.value)


def test_only_names_from_the_list_can_be_opened():
    storage = Storage(READER)
    for name in ("../archive", "complete/../messy", "", "none", "storage:complete"):
        with pytest.raises(UnsafeFiles):
            storage.open(name)


def test_too_large_and_unsafe_files_are_refused(owner, monkeypatch):
    owner("incidents/large/logs/a.log", b"x" * 2000)
    monkeypatch.setattr("faultline.connectors.bundle.MAX_FILE", 1000)
    with pytest.raises(UnsafeFiles, match="larger"):
        Storage(READER).open("large")
    monkeypatch.undo()
    owner("incidents/strange/a:b.log", b"2027-01-12 10:00 changed")
    with pytest.raises(UnsafeFiles, match="Unsafe path"):
        Storage(READER).open("strange")


def test_archived_parts_with_other_columns_are_refused(owner):
    owner("archive/calls/2099-01-01.csv", b"other,columns\n1,2\n")
    with pytest.raises(UnsafeFiles, match="different columns"):
        Storage(READER).open("complete")
