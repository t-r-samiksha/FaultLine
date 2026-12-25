"""Save real approval packages in docs/packages/, as JSON and as Markdown. The AI is used when it is set up, as in a normal run.

    python -m bench.packages                                    all of them. It resets the Mini FedEx data
    python -m bench.packages --faults wrong_timezone
"""
import argparse
import tempfile
from pathlib import Path

from bench.run import load
from faultline.connectors.mini_fedex import MiniFedexConnector
from faultline.env import load_env
from faultline.fixes import WRITTEN_BY, Package, as_markdown, propose
from faultline.investigate import investigate
from faultline.llm.client import LLMClient

OUT = Path(__file__).parent.parent / "docs" / "packages"
FAULTS = ["station_merge", "wrong_timezone", "earlier_promise", "resent_batch"]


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
    parser.add_argument("--faults", nargs="+", default=FAULTS)
    args = parser.parse_args()
    load_env()
    OUT.mkdir(parents=True, exist_ok=True)
    for fault in args.faults:
        load(fault, 1)
        with tempfile.TemporaryDirectory() as folder, MiniFedexConnector() as connector:
            report = investigate(connector, MiniFedexConnector.main_metric, folder=Path(folder))
        with MiniFedexConnector() as connector:
            package = propose(connector, report, llm=LLMClient.from_env())
        (OUT / f"{fault}.json").write_text(package.model_dump_json(indent=1) + "\n", encoding="utf-8")
        (OUT / f"{fault}.md").write_text(as_markdown(package), encoding="utf-8")
        print(f"{fault}: {package.status}, {len(package.fixes)} fixes, AI {package.ai.status}", flush=True)
    write_index()


if __name__ == "__main__":
    main()
