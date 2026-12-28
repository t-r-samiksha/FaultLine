"""Find the commit behind each SQL change, in a local Git repository or in a public one on GitHub. No key is needed, and nothing is ever written.

A commit says who wrote what, when and why. It does not prove that the code ran. So we look for the commit whose file is exactly the SQL that the
pipeline used, and say so when there is none."""
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from .base import Fact, PlatformError, PlatformUnavailable

GITHUB = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?")
COMMIT = re.compile(r"[0-9a-f]{40}")
MOST_COMMITS = 50           # for one file
MOST_FILES = 3              # with the same name
MOST_DIFF = 6000            # characters that are kept


def same_sql(one: str, other: str) -> bool:
    """Line ends and spaces at the end of a line do not count. Everything else does."""
    clean = lambda text: "\n".join(line.rstrip() for line in text.strip().splitlines())      # noqa: E731
    return clean(one) == clean(other)


class LocalClone:
    """Runs git to read. No hook, no external diff program and no setting of the repository's own can start another program."""

    def __init__(self, folder: str):
        self.folder = folder
        if not Path(folder).is_dir():
            raise PlatformUnavailable("There is no such folder")
        self.git("rev-parse", "--git-dir")
        self.where = "Git repository"

    def git(self, *words: str) -> str:
        command = ["git", "--no-pager", "-c", "safe.directory=*", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false", "-C", self.folder, *words]
        clean = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        try:
            done = subprocess.run(command, capture_output=True, timeout=20, env=clean | {"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"})
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PlatformUnavailable(f"git could not be run ({type(error).__name__})") from None
        if done.returncode:
            raise PlatformUnavailable("git could not read this repository")
        return done.stdout.decode("utf-8", "replace")

    def files(self) -> list[str]:
        return self.git("ls-tree", "-r", "--name-only", "HEAD").splitlines()

    def commits(self, file: str) -> tuple[str, list[dict]]:
        """Newest first."""
        text = self.git("log", f"-n{MOST_COMMITS}", "--format=%H%x1f%an%x1f%aI%x1f%B%x1e", "HEAD", "--", file)
        rows = [row.strip("\n").split("\x1f") for row in text.split("\x1e") if row.strip()]
        return f"git log -n{MOST_COMMITS} HEAD -- {file}", [{"commit": c, "author": a, "at": t, "message": m.strip(), "link": None} for c, a, t, m in rows]

    def content(self, commit: str, file: str) -> str:
        return self.git("show", f"{commit}:{file}")

    def diff(self, commit: str, file: str) -> str:
        return self.git("show", "--format=", "--no-ext-diff", "--no-textconv", "--no-color", "--unified=2", commit, "--", file)


class GitHub:
    """The public pages that GitHub offers to everybody. Only the name of the repository and of the file are sent."""

    def __init__(self, owner: str, repo: str):
        self.base, self.raw = f"https://api.github.com/repos/{owner}/{repo}", f"https://raw.githubusercontent.com/{owner}/{repo}"
        self.page, self.where = f"https://github.com/{owner}/{repo}", "GitHub repository"
        self.ask("")

    def ask(self, path: str, kind: str = "application/vnd.github+json", base: str | None = None) -> str:
        request = urllib.request.Request((base or self.base) + path, headers={"Accept": kind, "User-Agent": "read-only-client"})
        try:
            with urllib.request.urlopen(request, timeout=15) as answer:
                return answer.read(2_000_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            why = {403: "the hourly limit without a key is used up", 429: "the hourly limit without a key is used up", 404: "not found, or not public"}
            raise PlatformUnavailable(f"GitHub answered {error.code}: {why.get(error.code, 'no answer that we can use')}") from None
        except OSError as error:
            raise PlatformUnavailable(f"GitHub cannot be reached ({type(error).__name__})") from None

    def files(self) -> list[str]:
        return [item["path"] for item in json.loads(self.ask("/git/trees/HEAD?recursive=1"))["tree"] if item["type"] == "blob"]

    def commits(self, file: str) -> tuple[str, list[dict]]:
        path = f"/commits?path={urllib.request.quote(file)}&per_page={MOST_COMMITS}"
        rows = [{"commit": c["sha"], "author": c["commit"]["author"]["name"], "at": c["commit"]["author"]["date"], "message": c["commit"]["message"],
                 "link": f"{self.page}/commit/{c['sha']}"} for c in json.loads(self.ask(path))]
        return f"GET {self.base}{path}", rows

    def content(self, commit: str, file: str) -> str:
        return self.ask(f"/{commit}/{urllib.request.quote(file)}", "text/plain", self.raw)

    def diff(self, commit: str, file: str) -> str:
        whole = self.ask(f"/commits/{commit}", "application/vnd.github.diff")
        return next((part for part in re.split(r"(?m)^(?=diff --git )", whole) if part.startswith(f"diff --git a/{file} ")), "")


class CodeHistory:
    name, title, kind, address = "code_history", "Code repository", "Git or GitHub", "CONNECT_CODE"
    can_prove = "Names the commit behind a change. It proves nothing by itself"
    tested = "Real git repositories, and a real public one on GitHub"

    def __init__(self, url: str, disguise=None):
        found = GITHUB.fullmatch(url)
        if "://" in url and not found:
            raise PlatformError("Use a folder with a Git repository, or https://github.com/owner/repository")
        self.code = GitHub(*found.groups()) if found else LocalClone(url)
        self._files = None

    def close(self) -> None:
        pass

    def about(self) -> str:
        sql = [file for file in self.files() if file.endswith(".sql")]
        return f"{self.code.where}, {len(sql)} SQL files"

    def files(self) -> list[str]:
        if self._files is None:
            self._files = self.code.files()
        return self._files

    def behind(self, step: str, ran: str | None, before: str | None) -> Fact:
        """The commit whose version of this step is exactly the SQL that ran. The fact holds one row, whether it was found or not."""
        where, files = self.code.where, [file for file in self.files() if file.rsplit("/", 1)[-1] == f"{step}.sql"]
        if 1 < len(files) <= MOST_FILES:        # another project in the same repository can use the same name. Only the exact SQL tells which one ran
            answers = [self.behind_file(file, ran, before) for file in files]
            found = [answer for answer in answers if answer.result[0]["found"]]
            if len(found) == 1:
                return found[0]
        if len(files) != 1:
            return Fact(where, f"Find {step}.sql", [{"found": False, "why": f"The repository has {len(files)} files with the name {step}.sql"}])
        return self.behind_file(files[0], ran, before)

    def behind_file(self, file: str, ran: str | None, before: str | None) -> Fact:
        where = self.code.where
        request, commits = self.code.commits(file)
        commits = [row for row in commits if COMMIT.fullmatch(row["commit"])]
        for row in commits:
            text = self.code.content(row["commit"], file)
            if ran and same_sql(text, ran):
                # The same text can be in an older commit too. The newest one that brought it is the change.
                return Fact(where, f"{request}\n-- then: compare the file of each commit with the SQL that the pipeline used",
                            [row | {"found": True, "file": file, "ends_with_line_break": text.endswith("\n"), "diff": self.code.diff(row["commit"], file)[:MOST_DIFF]}])
        why = "No commit holds the SQL that the pipeline used" if ran else "The SQL that the pipeline used is not known"
        if commits and before and same_sql(self.code.content(commits[0]["commit"], file), before):
            why += ". The newest commit is still the version from before the change, so somebody deployed it without a commit"
        return Fact(where, f"{request}\n-- then: compare the file of each commit with the SQL that the pipeline used", [{"found": False, "file": file, "why": why}])
