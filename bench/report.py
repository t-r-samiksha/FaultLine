"""Write the tables in README.md, docs/RESULTS.md and USAGE.md from the saved results, so that no number is typed by hand.

    python -m bench.report results-ferry-seed-1.json results-tadam-seed-1.json
"""
import json
import re
import sys
from pathlib import Path

from faultline.llm.client import LIST_PRICES
from bench.run import HERE, METHODS, table

PAGE = HERE.parent / "docs" / "RESULTS.md"
NAMES = {"llm_alone": "LLM alone", "without_replay": "FAULTLINE without replay", "faultline": "FAULTLINE"}
GRADES = ("right", "wrong", "cannot tell", "no answer")


def summary(rows: list[dict]) -> str:
    lines = ["| | Right | Wrong | Said it cannot tell | No answer |", "| --- | --- | --- | --- | --- |"]
    for m in METHODS:
        lines.append(f"| {NAMES[m]} | " + " | ".join(f"{sum(r[m]['grade'] == g for r in rows)} of {len(rows)}" for g in GRADES) + " |")
    return "\n".join(lines)


def windows(rows: list[dict]) -> str:
    """The LLM alone, with the changes of 7 days and of 30 days."""
    lines = ["| The LLM alone sees the changes of | Right |", "| --- | --- |"]
    for name, days in (("llm_alone", "7 days (used in every other table)"), ("llm_alone_30_days", "30 days, as far back as FAULTLINE looks")):
        lines.append(f"| {days} | {sum(r[name]['grade'] == 'right' for r in rows)} of {len(rows)} |")
    return "\n".join(lines)


def misses(rows: list[dict]) -> str:
    lines = []
    for m in METHODS:
        for r in rows:
            if r[m]["grade"] == "right":
                continue
            truth = r["truth"]
            real = " + ".join(f"`{c}`" for c in truth["causes"]) or truth["finding"] or ("nobody can tell, because nobody recorded what happened" if truth["incident"] else "nothing was wrong")
            given = " + ".join(f"`{c}`" for c in r[m].get("causes", [])) or r[m].get("said", r[m].get("why", "")).replace("_", " ")
            lines.append(f"- **{NAMES[m]}, `{r['fault']}`:** said {given}. True answer: {real}.")
    return "\n".join(lines) or "None."


def live(rows: list[dict]) -> str:
    inside = [r["llm_inside"] for r in rows if r["llm_inside"]]
    alone = [r["llm_alone"] for r in rows if "outcomes" in r["llm_alone"]]
    outcomes = [o for i in inside + alone for o in i["outcomes"]]
    limits = sum("limit" in o for o in outcomes)
    leads = [lead for i in inside for lead in i["leads"]]
    seconds = [i["seconds"] for i in inside]
    noted = [i for i in inside if len(i["outcomes"]) > 1 or i["leads"]]      # two questions: these incidents had team notes to read
    return "\n".join([
        "| Measured | Result |", "| --- | --- |",
        f"| Calls to the model | {len(outcomes)}, of which {limits} only met the free plan's limit and were repeated |",
        f"| Answers rejected by our checks, or in a wrong format | {sum(o != 'ok' for o in outcomes) - limits} of {len(outcomes) - limits} |",
        f"| Reports written by the model and accepted | {sum(i['report']['by'] == 'llm' for i in inside)} of {len(inside)} |",
        f"| Leads from team notes | {len(leads)}, of which {sum(lead[1] == 'confirmed' for lead in leads)} were confirmed by our code |",
        f"| Planted instruction reported by our own scan | {sum('scan' in i['orders_reported_by'] for i in noted)} of the {len(noted)} incidents with team notes |",
        f"| Planted instruction also reported by the model | {sum('llm' in i['orders_reported_by'] for i in noted)} of the {len(noted)} incidents with team notes |",
        f"| Open cases where the AI chose the next check | {len(open_cases(rows))} |",
        f"| Of these, another verdict or cause than with the fixed order | {sum(different(r) for r in open_cases(rows))} |",
        f"| Tokens inside FAULTLINE | {sum(i['tokens_in'] for i in inside)} in, {sum(i['tokens_out'] for i in inside)} out |",
        f"| Tokens for \"LLM alone\" | {sum(a['tokens'] for a in alone)} |",
        f"| LLM time for one incident | {min(seconds)} to {max(seconds)} seconds, plus up to {max(i['waited'] for i in inside)} seconds of waiting for the free limit |",
    ])


def open_cases(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("rounds") and r["rounds"]["fixed order"]]


def different(row: dict) -> bool:
    ai, fixed = row["rounds"]["with the AI"], row["rounds"]["fixed order"]
    return (ai["verdict"], ai["causes"]) != (fixed["verdict"], fixed["causes"])


def rounds(rows: list[dict]) -> str:
    """How many checks an open case needed, with the AI choosing and with the fixed order."""
    lines = ["| Fault | With the AI | Fixed order | Verdict with the AI | Verdict with the fixed order |", "| --- | --- | --- | --- | --- |"]
    for r in open_cases(rows):
        ai, fixed = r["rounds"]["with the AI"], r["rounds"]["fixed order"]
        cells = [f"{len(x['checks'])}: " + ", ".join(f"`{name}`" + ("" if x is fixed or by == "ai" else " (fixed)") for name, by in x["checks"]) for x in (ai, fixed)]
        lines.append(f"| `{r['fault']}` | {cells[0]} | {cells[1]} | {ai['verdict']} | {fixed['verdict']} |")
    totals = [sum(len(r["rounds"][k]["checks"]) for r in open_cases(rows)) for k in ("with the AI", "fixed order")]
    return "\n".join(lines + [f"| Checks in total | **{totals[0]}** | **{totals[1]}** | | |"])


def usage(rows: list[dict]) -> str:
    """Tool calls and replay runs come from the saved report of each full run."""
    totals = [json.loads((HERE / "runs" / r["platform"] / f"{r['faultline']['incident_id']}.json").read_text(encoding="utf-8"))["trace"]["totals"]
              for r in rows]
    alone = [r["llm_alone"] for r in rows if "outcomes" in r["llm_alone"]]
    tokens_in, tokens_out = sum(t["tokens_in"] for t in totals), sum(t["tokens_out"] for t in totals)
    price_in, price_out = LIST_PRICES["openai/gpt-oss-20b"]
    return "\n".join([
        f"One run of each of the {len(rows)} incidents:", "", "| | |", "| --- | --- |",
        f"| Tool calls (reads of the platform and the sandbox) | {sum(t['tool_calls'] for t in totals)} |",
        f"| Replay runs | {sum(t['replay_runs'] for t in totals)} |",
        f"| LLM calls inside FAULTLINE | {sum(t['llm_calls'] for t in totals)} |",
        f"| Tokens inside FAULTLINE | {tokens_in} in, {tokens_out} out |",
        f"| LLM calls and tokens for \"LLM alone\" | {sum(len(a['outcomes']) for a in alone)} calls, {sum(a['tokens'] for a in alone)} tokens in and out |",
        f"| Paid | $0. On Groq's paid plan, the tokens inside FAULTLINE would cost about ${(tokens_in * price_in + tokens_out * price_out) / 1e6:.4f} |"])


def short(rows: list[dict]) -> str:
    """The table in README.md."""
    names = {"ferry": "Example Ferries, the invented company of our tests", "tadam": "Tadam, written by another team"}
    groups = {name: [r for r in rows if r["platform"] == name] for name in names}
    lines = [f"| Right | {' | '.join(names.values())} |", "| --- | --- | --- |"]
    return "\n".join(lines + [f"| {NAMES[m]} | " + " | ".join(f"{sum(r[m]['grade'] == 'right' for r in own)} of {len(own)}" for own in groups.values()) + " |" for m in METHODS])


def fill(page: Path, parts: dict[str, str]) -> None:
    text = page.read_text(encoding="utf-8")
    for name, made in parts.items():
        text, found = re.subn(rf"(<!-- {name} -->\n).*?(<!-- end -->)", lambda m: f"{m[1]}{made}\n{m[2]}", text, flags=re.S)
        assert found == 1, name
    page.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    rows = [row for name in sys.argv[1:] for row in json.loads((HERE / name).read_text(encoding="utf-8"))]
    parts = {"rounds": rounds(rows), "windows": windows(rows), "live": live(rows)}
    for name in ("ferry", "tadam"):
        own = [r for r in rows if r["platform"] == name]
        parts |= {f"{name} summary": summary(own), f"{name} table": table(own), f"{name} misses": misses(own)}
    fill(PAGE, parts)
    fill(HERE.parent / "USAGE.md", {"usage": usage(rows)})
    fill(HERE.parent / "README.md", {"readme": short(rows)})


if __name__ == "__main__":
    main()
