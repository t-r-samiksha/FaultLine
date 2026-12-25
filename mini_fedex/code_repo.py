"""The company's Git repository with the SQL of its pipeline. Every version that was deployed is one commit, with the change ID in its message.

Only the company uses this file. Without COMPANY_CODE there is no repository. FAULTLINE only reads the repository."""
import os
import subprocess
from pathlib import Path

AUTHORS = ["Meera Rao", "Dev Patel", "Asha Iyer"]       # invented people


def address() -> str | None:
    return os.getenv("COMPANY_CODE")


def write(conn, leave_out: set[tuple[str, int]] = frozenset()) -> None:
    """Write the whole history again from the deployed versions. The same versions always give the same commits.

    leave_out holds versions that somebody deployed by hand and never committed."""
    if not address():
        return
    rows = conn.execute("SELECT m.model, m.version, m.sql_text, m.deployed_at, c.change_id, c.summary FROM deployed_models m "
                        "LEFT JOIN change_log c ON c.layer = 'code' AND c.target = m.model AND c.after_ref = 'v' || m.version ORDER BY m.deployed_at, m.model, m.version").fetchall()
    folder, stream = Path(address()), b""
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(folder)], check=True)
    for number, (model, version, text, at, change_id, summary) in enumerate(rows):
        if (model, version) in leave_out:
            continue
        name, data = AUTHORS[sum(map(ord, change_id or model)) % len(AUTHORS)], text.encode()
        message = (f"{summary} ({change_id})" if change_id else f"Add {model}" if version == 1 else f"Change {model}").encode()
        person = f"{name} <{name.split()[0].lower()}@example.com> {int(at.timestamp()) - 600} +0000"       # ten minutes before it was deployed
        stream += f"commit refs/heads/main\nauthor {person}\ncommitter {person}\ndata {len(message)}\n".encode() + message + b"\n"
        if not stream.count(b"commit refs/heads/main\n") > 1:
            stream += b"deleteall\n"
        stream += f"M 100644 inline models/{model}.sql\ndata {len(data)}\n".encode() + data + b"\n"
    subprocess.run(["git", "-C", str(folder), "fast-import", "--quiet", "--force"], input=b"reset refs/heads/main\n" + stream, check=True)
