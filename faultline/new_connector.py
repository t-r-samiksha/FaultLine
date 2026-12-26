"""Make the files that a company starts with, in the current folder. Nothing that is already there is replaced.

faultline new-connector [company_connector]"""
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
TEMPLATES = HERE / "templates"


def files(module: str) -> dict[Path, str]:
    """Each new file with its text."""
    name = f"{module}:Connector"
    read = lambda file: file.read_text(encoding="utf-8")        # noqa: E731
    return {Path(f"{module}.py"): read(HERE / "connectors" / "starter.py").replace("company_connector:Connector", name),
            Path(f"test_{module}.py"): read(TEMPLATES / "test_connector.txt").replace("CONNECTOR_NAME", name),
            Path("faultline_sandbox/docker-compose.yml"): read(TEMPLATES / "sandbox.yml"),
            Path("faultline_sandbox/sandbox.sql"): read(HERE / "db" / "sandbox.sql"),
            Path(".env"): read(TEMPLATES / "env").replace("CONNECTOR_NAME", name)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a starter connector, its test, a sandbox and a settings file in this folder")
    parser.add_argument("module", nargs="?", default="company_connector", help="the name of the new Python file, without .py")
    module = parser.parse_args().module
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", module) or module in sys.stdlib_module_names or module == "faultline":
        sys.exit(f"{module} cannot be the name. Use small letters, numbers and _, and no name that Python uses itself")
    new = files(module)
    kept = {path for path in new if path.exists()}
    if there := [path.name for path in kept if path.name.endswith(".py")]:
        sys.exit(f"Nothing was written, because these files are here already: {', '.join(sorted(there))}")
    for path, text in new.items():
        if path in kept:            # a sandbox or settings from before
            continue
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"  {path.as_posix()}")
    if Path(".env") in kept:
        print(f"\nYour .env was not changed. Add this line to it: FAULTLINE_CONNECTOR={module}:Connector")
    print(f"""
Next:
  1. Put your read-only login in .env, as PLATFORM_DB_URL
  2. Start the sandbox:  docker compose -f faultline_sandbox/docker-compose.yml up -d --wait
  3. Change every place marked CHANGE in {module}.py
  4. faultline check
  5. faultline start""")


if __name__ == "__main__":
    main()
