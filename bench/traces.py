"""Save the final reasoning trace of every benchmark incident in docs/traces/, as JSON and as Markdown.

    python -m bench.traces results-mini_fedex-seed-1.json results-demo_courier-seed-1.json
"""
import json
import sys
from pathlib import Path

from faultline.api.store import trace_markdown

HERE = Path(__file__).parent
OUT = HERE.parent / "docs" / "traces"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    lines = ["# Reasoning traces", "", "One real run for each incident, made with the final code. The JSON holds every step. The Markdown is the same, readable.",
             "", "| Platform | Incident | Verdict | Steps | Tool calls | Replay runs | LLM calls | Files |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for name in sys.argv[1:]:
        for row in json.loads((HERE / name).read_text(encoding="utf-8")):
            report = json.loads((HERE / "runs" / row["platform"] / f"{row['faultline']['incident_id']}.json").read_text(encoding="utf-8"))
            title = f"{row['platform']}-{row['fault']}"
            verdict, totals = report["verdict"], report["trace"]["totals"]
            saved = {"incident": title, "seed": row["seed"], "verdict": verdict, "suspects": report["suspects"], "trace": report["trace"]}
            (OUT / f"{title}.json").write_text(json.dumps(saved, indent=1, ensure_ascii=False), encoding="utf-8")
            text = trace_markdown(report).replace(f"# Reasoning trace of {report['incident_id']}", f"# Reasoning trace: {title}")
            (OUT / f"{title}.md").write_text(text, encoding="utf-8")
            lines.append(f"| {row['platform']} | `{row['fault']}` | {verdict['verdict'] if verdict else 'normal, no incident'} | {len(report['trace']['items'])} | "
                         f"{totals['tool_calls']} | {totals['replay_runs']} | {totals['llm_calls']} | [Markdown]({title}.md), [JSON]({title}.json) |")
    (OUT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved {len(lines) - 6} traces in {OUT}")


if __name__ == "__main__":
    main()
