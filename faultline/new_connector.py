"""Make the files that a company starts with, in the current folder. Nothing that is already there is replaced.

faultline new-connector [company_connector] [--look] [--full]

It asks for a login that can only read, looks at the tables and writes a first connector with its guesses (guess.py). Without a login every part is
left for a person. --look takes the login from .env, for a computer where nobody can type. --full writes the example with every function of base.py."""
import argparse
import getpass
import os
import re
import sys
from pathlib import Path

from faultline import guess
from faultline.connectors.base import PlatformError
from faultline.env import load_env

HERE = Path(__file__).parent
TEMPLATES = HERE / "templates"


def files(module: str, connector: str, url: str) -> dict[Path, str]:
    """Each new file with its text."""
    name = f"{module}:Connector"
    read = lambda file: file.read_text(encoding="utf-8")        # noqa: E731
    return {Path(f"{module}.py"): connector,
            Path(f"test_{module}.py"): read(TEMPLATES / "test_connector.txt").replace("CONNECTOR_NAME", name),
            Path("faultline_sandbox/docker-compose.yml"): read(TEMPLATES / "sandbox.yml"),
            Path("faultline_sandbox/sandbox.sql"): read(HERE / "db" / "sandbox.sql"),
            Path(".env"): with_login(read(TEMPLATES / "env").replace("CONNECTOR_NAME", name), url)}


def with_login(text: str, url: str) -> str:
    if not url:
        return text
    if guess.is_file(url):
        return text + f"CONNECT_DUCKDB={Path(url).resolve().as_posix()}\n"
    return re.sub(r"(?m)^#PLATFORM_DB_URL=.*$", lambda _: f"PLATFORM_DB_URL={url}", text)


def ask_for_login(look: bool) -> str:
    """The address holds a password, so it is not shown while it is typed, and it is written only to .env."""
    if look:
        load_env()
        return os.getenv("PLATFORM_DB_URL") or os.getenv("CONNECT_DUCKDB") or sys.exit("There is no PLATFORM_DB_URL or CONNECT_DUCKDB in .env")
    if not sys.stdin.isatty():
        return ""
    print("Address of your database, with a login that can ONLY READ, such as postgresql://reader:password@host:5432/database\n"
          "or the path of a DuckDB file. What you type is not shown. Press Enter to go on without one")
    return getpass.getpass("Address: ").strip()


def first_connector(module: str, url: str, full: bool) -> tuple[str, list[str]]:
    """The text of the connector, and what was guessed."""
    if full:
        return (HERE / "connectors" / "starter.py").read_text(encoding="utf-8").replace("company_connector:Connector", f"{module}:Connector"), []
    if not url:
        return guess.write(guess.nothing_seen(), False, module), []
    try:
        tables, _ = guess.look(url)
    except PlatformError as problem:
        sys.exit(f"Nothing was written. {problem}")
    parts = guess.guess(tables)
    said = [f"  {'guessed  ' if part.why else 'NOT FOUND'} {name}" for name, part in parts.items()]
    return guess.write(parts, guess.is_file(url), module), [f"\nLooked at {len(tables)} tables:", *said]


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a starter connector, its test, a sandbox and a settings file in this folder")
    parser.add_argument("module", nargs="?", default="company_connector", help="the name of the new Python file, without .py")
    parser.add_argument("--look", action="store_true", help="take the read-only login from .env instead of asking for it")
    parser.add_argument("--full", action="store_true", help="the long example with every function, for a special case")
    args = parser.parse_args()
    module = args.module
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", module) or module in sys.stdlib_module_names or module == "faultline":
        sys.exit(f"{module} cannot be the name. Use small letters, numbers and _, and no name that Python uses itself")
    if there := [name for name in (f"{module}.py", f"test_{module}.py") if Path(name).exists()]:
        sys.exit(f"Nothing was written, because these files are here already: {', '.join(sorted(there))}")
    url = "" if args.full else ask_for_login(args.look)
    text, said = first_connector(module, url, args.full)
    new = files(module, text, url)
    kept = {path for path in new if path.exists()}
    for path, text in new.items():
        if path in kept:            # a sandbox or settings from before
            continue
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"  {path.as_posix()}")
    if Path(".env") in kept:
        print(f"\nYour .env was not changed. Add this line to it: FAULTLINE_CONNECTOR={module}:Connector")
    print("\n".join(said))
    login = "Your read-only login is in .env. Never put that file in Git" if url and Path(".env") not in kept else "Put your read-only login in .env, as PLATFORM_DB_URL (or CONNECT_DUCKDB for a DuckDB file)"
    print(f"""
Next:
  1. {login}
  2. Start the sandbox:  docker compose -f faultline_sandbox/docker-compose.yml up -d --wait
  3. In {module}.py, read every place marked GUESS and write every place marked CHANGE
  4. faultline check
  5. faultline start""")


if __name__ == "__main__":
    main()
