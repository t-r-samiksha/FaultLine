"""What a person does with an approved patch. FAULTLINE has no login that could do this."""
import re
from datetime import timedelta, timezone

from mini_fedex import pipeline


def patched(before: str, patch: str) -> str:
    """Apply a normal diff of one file. Every unchanged and removed line must be exactly as the patch says."""
    lines, result, at = before.splitlines(True), [], 0
    parts = re.split(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@.*\n", patch, flags=re.MULTILINE)[1:]
    for start, body in zip(map(int, parts[::2]), parts[1::2]):
        result += lines[at:start - 1]
        at = start - 1
        for line, no_newline in re.findall(r"(.*\n)(\\ No newline at end of file\n)?", body):
            line = line[:-1] if no_newline else line
            if line[0] in " -":
                if at >= len(lines) or lines[at] != line[1:]:
                    raise ValueError("The patch does not fit the SQL that runs now, so nothing was changed")
                at += 1
            if line[0] in " +":
                result.append(line[1:])
    return "".join(result + lines[at:])


def apply_patch(conn, patch: str) -> str:
    """Deploy the patched SQL as a new version and write it in the change log. Returns the name of the step."""
    if setting := re.search(r"^\+\+\+ b/settings/(\w+)/(.+)/(\w+)$", patch, re.MULTILINE):
        return apply_setting(conn, *setting.groups(), patch)
    found = re.search(r"^\+\+\+ b/models/(\w+)\.sql$", patch, re.MULTILINE)
    row = found and conn.execute("SELECT sql_text, version FROM deployed_models WHERE model = %s ORDER BY version DESC LIMIT 1", (found[1],)).fetchone()
    if not row:
        raise ValueError("This file is not a patch for a step of this pipeline, so nothing was changed")
    step, (before, version) = found[1], row
    after, at = patched(before, patch), pipeline.now(conn)
    new = pipeline.deploy(conn, step, after, at)
    conn.execute("INSERT INTO change_log VALUES (%s, 'code', %s, 'Applied an approved patch', %s, %s, %s, %s)", (f"FIX-{step}-{new}", step, f"v{version}", f"v{new}", at, at))
    return step


def apply_setting(conn, table: str, key: str, setting: str, patch: str) -> str:
    """Correct a setting from the moment on which its present value applies. The history keeps the wrong value too."""
    row = table in pipeline.SETTING_KEYS and conn.execute(
        "SELECT value, valid_from FROM settings_history WHERE table_name = %s AND key = %s AND setting = %s ORDER BY valid_from DESC LIMIT 1",
        (table, key, setting)).fetchone()
    if not row:
        raise ValueError("This file is not about a setting of this company, so nothing was changed")
    (before, since), at = row, pipeline.now(conn)
    after = patched(f"{before}\nvalid from {since.astimezone(timezone.utc).isoformat()}\n", patch).splitlines()[0]
    pipeline.change_setting(conn, table, key, setting, after, since + timedelta(microseconds=1))
    target = f"{table}.{key}.{setting}"
    conn.execute("INSERT INTO change_log VALUES (%s, 'config', %s, 'Applied an approved patch', %s, %s, %s, %s)",
                 (f"FIX-{target}-{at:%d%H%M%S}", target, before, after, since + timedelta(microseconds=1), at))
    return target
