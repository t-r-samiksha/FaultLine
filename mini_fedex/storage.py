"""The company's file storage: incident folders, and the scans of each day in an archive. Only the company uses this file.

python -m mini_fedex.storage puts the examples of incident_files/ there."""
import csv
import io
import os
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

EXAMPLES = Path(__file__).parent.parent / "incident_files"
OWNER = "s3+http://company:company-secret@127.0.0.1:8333/incidents-and-archive"


def fill(url: str) -> int:
    """The complete example without its scans, which go to the archive as one file for each day. Then the other examples."""
    import boto3
    from botocore.config import Config
    at = urlsplit(url)
    s3 = boto3.client("s3", endpoint_url=f"http://{at.hostname}:{at.port}", aws_access_key_id=at.username, aws_secret_access_key=at.password,
                      region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
    bucket, files = at.path.strip("/"), {}
    if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
        s3.create_bucket(Bucket=bucket)
    with zipfile.ZipFile(EXAMPLES / "complete.zip") as pack:
        for name in pack.namelist():
            if name != "tables/raw_scans.csv":
                files[f"incidents/complete/{name}"] = pack.read(name)
        rows = list(csv.reader(io.StringIO(pack.read("tables/raw_scans.csv").decode())))
    when, days = rows[0].index("received_at"), {}
    for row in rows[1:]:
        days.setdefault(row[when][:10], []).append(row)
    for day, scans in days.items():
        text = io.StringIO()
        csv.writer(text, lineterminator="\n").writerows([rows[0], *scans])
        files[f"archive/raw_scans/{day}.csv"] = text.getvalue().encode()
    for folder in ("logs_only", "messy"):
        files |= {f"incidents/{path.relative_to(EXAMPLES).as_posix()}": path.read_bytes() for path in (EXAMPLES / folder).rglob("*") if path.is_file()}
    for key, data in files.items():
        s3.put_object(Bucket=bucket, Key=key, Body=data)
    return len(files)


if __name__ == "__main__":
    print(f"{fill(os.getenv('COMPANY_STORAGE') or OWNER)} files are in the storage now")
