"""Does the short connector of Tadam (docs/examples/tadam_short.py) give the same results as Tadam's own full one? On the same database, in every case of the benchmark.

Start Tadam first: docker compose up -d --build. Then: python -m bench.tadam_short"""
import importlib.util
import tempfile
from pathlib import Path

from bench import tadam
from faultline.investigate import investigate

FILE = Path(__file__).parent.parent / "docs" / "examples" / "tadam_short.py"


def short():
    spec = importlib.util.spec_from_file_location("tadam_short", FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Connector


def result(connector: type, folder: Path) -> dict:
    with connector() as company:
        run = investigate(company, connector.main_metric, folder=folder)
    refs = {s.suspect_id: s.change_ref for s in run.suspects}
    return {"number": (run.detection.status.value, run.detection.actual, run.detection.expected), "verdict": run.verdict and run.verdict.verdict.value,
            "causes": sorted(refs[i] for i in run.verdict.cause_ids) if run.verdict else [], "also did harm": sorted(refs[i] for harm in (run.replay.also_harm if run.replay else []) for i in harm),
            "counts": {g.name: g.records for g in run.impact.groups if g.records} if run.impact else {}, "changes": len(run.suspects)}


def main() -> None:
    full, small, same = tadam.connector(), short(), 0       # the first line also says where the database is
    small.default_url = full.default_url
    with tempfile.TemporaryDirectory() as folder:
        for case in tadam.FAULTS:
            tadam.load(case, 1)
            one, other = (result(connector, Path(folder) / f"{case}-{name}") for name, connector in (("full", full), ("short", small)))
            differ = [key for key in one if one[key] != other[key]]
            same += not differ
            print(f"{case}: " + ("the same" if not differ else "DIFFERENT. " + "; ".join(f"{key}: {one[key]} and {other[key]}" for key in differ)), flush=True)
    print(f"\n{same} of {len(tadam.FAULTS)} cases are the same")


if __name__ == "__main__":
    main()
