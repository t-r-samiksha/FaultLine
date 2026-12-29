"""How a person applies an approved fix in the company's own system. The same two ways for every company: by hand, and with Git.

FAULTLINE only writes the text. It applies nothing, pushes nothing and opens no pull request."""
import re

from pydantic import BaseModel

from faultline.fixes import Fix, Package, make_patch
from faultline.formats import Investigation

SAFE_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.\-]*)*")


class WrongPath(ValueError):
    pass


class ByHand(BaseModel):
    text: str               # the whole new SQL, or the new value
    where: str
    steps: list[str]


class WithGit(BaseModel):
    path: str
    path_from: str          # "repository" when a connected repository named the file, "typed", or "guess"
    patch: str
    branch: str
    message: str
    commands: list[str]


class Handover(BaseModel):
    incident_id: str
    title: str
    kind: str
    by_hand: ByHand | None = None
    with_git: WithGit | None = None
    check: list[str] = []
    take_back: list[str] = []
    not_tested: list[str] = []      # for a cause that no SQL and no setting repairs


def plain(text: str) -> str:
    """For a command that a person copies. Titles can come from the AI or from a change log, so only harmless characters stay."""
    return " ".join(re.sub(r"[^\w .,:()/-]", " ", text).split())[:120].lstrip("-")


def hand_over(package: Package, report: Investigation, path: str | None = None) -> Handover:
    fix = package.chosen()
    untested = [f"Not tested: {text}" for text in package.not_drafted] + report.next_steps
    if fix is None or fix.after is None or package.status not in ("approved", "verifying", "resolved", "partly", "not_recovered"):
        return Handover(incident_id=package.incident_id, title=fix.title if fix else package.summary, kind="steps", not_tested=untested)
    setting, name = fix.kind == "setting", fix.step
    value = fix.after.splitlines()[0] if setting else fix.after
    return Handover(
        incident_id=package.incident_id, title=fix.title, kind=fix.kind, with_git=with_git(package, fix, report, path), not_tested=untested,
        by_hand=ByHand(text=value, where=f"The setting {name}" if setting else f"The SQL of the step {name}", steps=[
            f"Open {'the place where your system keeps this setting' if setting else f'the place where your system keeps the SQL of {name}'}",
            f"Check that it is still what it was when the fix was tested: {'the value is ' + fix.before.splitlines()[0] if setting and fix.before else 'compare it with the lines that start with a minus in the patch'}",
            "Replace all of it with the new text, and save it", "Run your pipeline"]),
        check=package.validate_after, take_back=package.rollback)


def safe_path(file: str) -> str:
    """A path that we guess is made of the company's own words, such as the key of a setting. Only harmless characters stay."""
    parts = (re.sub(r"[^A-Za-z0-9_.]+", "-", part).strip("-.") for part in file.split("/"))
    return "/".join(part for part in parts if part)


def with_git(package: Package, fix: Fix, report: Investigation, typed: str | None) -> WithGit:
    commit = next((s.commit for s in report.suspects if s.commit and s.commit.file and s.target == fix.step), None) if fix.kind == "sql" else None
    known = commit.file if commit else None
    if known and not SAFE_PATH.fullmatch(known):
        known = None                # a person must type it, because our commands do not work with such a name
    path = typed or known or safe_path(fix.file)
    if not SAFE_PATH.fullmatch(path):
        raise WrongPath("Type the path of the file inside the repository, such as models/daily.sql. Only letters, digits, and . _ - / are possible")
    before, after = fix.before or "", fix.after
    if commit and commit.ends_with_line_break and path == commit.file:
        before, after = before.rstrip("\n") + "\n", after.rstrip("\n") + "\n"
    branch, message = f"fix/{package.incident_id.lower()}", plain(f"{fix.title} ({package.incident_id})")
    file = f"{package.incident_id}.patch"
    return WithGit(path=path, path_from="typed" if typed else "repository" if known else "guess", patch=make_patch(fix.step, before, after, path), branch=branch, message=message, commands=[
        f"git switch -c {branch}", f"git apply --check {file}", f"git apply {file}", f"git add {path}", f'git commit -m "{message}"', f"git push -u origin {branch}"])
