"""Save real approval packages in docs/packages/, as JSON and as Markdown. The AI is used when it is set up, as in a normal run.

    python -m bench.packages                                    all of them: one for each kind of fix, on the test company
    python -m bench.packages --platform tadam                   the same on Tadam. Start it first: docker compose up -d --build
"""
import argparse
import tempfile
from pathlib import Path

from bench.run import PLATFORMS
from faultline.env import load_env
from faultline.fixes import WRITTEN_BY, Package, as_markdown, propose
from faultline.investigate import investigate
from faultline.llm.client import LLMClient

OUT = Path(__file__).parent.parent / "docs" / "packages"
FAULTS = {"ferry": ["two_changes", "wrong_clock_setting", "every_day", "sent_twice"], "tadam": ["merge_and_sql", "wrong_promised_time"]}


def write_index() -> None:
    lines = ["# Approval packages", "", "Real packages, made with the final code by `python -m bench.packages`. Each fix was tested in the sandbox. "
             "Nobody has decided about these yet, and FAULTLINE has changed nothing.", "",
             "| Incident | Fixes tested | Recommended | Written by | Files |", "| --- | --- | --- | --- | --- |"]
    for path in sorted(OUT.glob("*.json")):
        package = Package.model_validate_json(path.read_text(encoding="utf-8"))
        good = package.chosen()
        lines.append(f"| `{path.stem}` | {len(package.fixes)} | {good.title if good else 'none passed'} | {WRITTEN_BY[good.drafted_by] if good else ''} | "
                     f"[Markdown]({path.stem}.md), [JSON]({path.name}) |")
    (OUT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Save real approval packages in docs/packages/")
    parser.add_argument("--faults", nargs="+")
    parser.add_argument("--platform", choices=list(PLATFORMS), default="ferry")
    args = parser.parse_args()
    load_env()
    OUT.mkdir(parents=True, exist_ok=True)
    platform = PLATFORMS[args.platform]
    chosen = platform.connector()
    for fault in args.faults or FAULTS[args.platform]:
        platform.load(fault, 1)
        with tempfile.TemporaryDirectory() as folder, chosen() as connector:
            report = investigate(connector, chosen.main_metric, folder=Path(folder))
        with chosen() as connector:
            package = propose(connector, report, llm=LLMClient.from_env())
        name = f"{args.platform}-{fault}"
        (OUT / f"{name}.json").write_text(package.model_dump_json(indent=1) + "\n", encoding="utf-8")
        (OUT / f"{name}.md").write_text(as_markdown(package), encoding="utf-8")
        print(f"{name}: {package.status}, {len(package.fixes)} fixes, AI {package.ai.status}", flush=True)
    write_index()


if __name__ == "__main__":
    main()
