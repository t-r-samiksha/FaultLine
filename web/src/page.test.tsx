import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { listIncidents, loadInvestigation, NotFound } from "./data";
import { inWords, runWith, suspectStatus } from "./format";
import { Incidents } from "./pages/Incidents";
import { Investigation } from "./pages/Investigation";
import type { Report, Suspect } from "./types";

const ALL = ["INC-0029", "INC-0032", "INC-0040", "INC-0042", "INC-0045", "INC-0047", "INC-0049"];
const sample = (id: string): Report => JSON.parse(readFileSync(new URL(`../sample/${id}.json`, import.meta.url), "utf8"));

/** The page as plain text, with tags removed. */
function text(report: Report): string {
  return renderToStaticMarkup(<Investigation report={report} isSaved />)
    .replace(/<[^>]+>/g, " ").replaceAll("&gt;", ">").replaceAll("&lt;", "<").replaceAll("&#x27;", "'")
    .replaceAll("&quot;", '"').replaceAll("&amp;", "&").replace(/\s+/g, " ");
}

// INVENTED, for this test only: no saved run has "what would settle it" yet. It is not a real investigation and must never be shown on the page.
const invented: Report = {
  incident_id: "TEST-ONLY", complete: true,
  detection: { status: "incident", metric: "made_up_pct", day: "2000-01-02", actual: 1, expected: 2, severity: "S3", evidence_ids: ["EV-0001"] },
  watched: [], location: { first_bad_step: null, steps: [], shared_by_affected: [], priority_bad: null, missing: [] },
  suspects: [{
    suspect_id: "SUS-01", change_ref: "X", summary: "Invented change", layer: "code", target: "x", effective_at: "2000-01-01T00:00:00Z",
    replayable: false, status: "open", reason: "Invented reason", evidence_ids: ["EV-0001"],
  }],
  replay: { ran: false, runs: [] }, checks: [],
  verdict: {
    verdict: "INSUFFICIENT_EVIDENCE", finding: null, cause_ids: [], missing: ["Invented gap one", "Invented gap two"], would_settle: ["Invented answer"],
    causal_chain: [{ text: "Invented claim", evidence_ids: ["EV-0001"] }],
  },
  evidence: [{ evidence_id: "EV-0001", source: "test", request: "none", result: [{ day: "2000-01-02", value: 1 }], result_sha256: "none", retrieved_at: "2000-01-02T00:00:00Z" }],
};

describe("the proven report", () => {
  const report = sample("INC-0042");
  const page = text(report);

  it("shows the values, claims and suspects from the file", () => {
    expect(page).toContain(`${report.detection!.actual!.toFixed(1)}%`);
    expect(page).toContain("Saved run");
    expect(page).toContain("Proven");
    for (const claim of report.verdict!.causal_chain) expect(page).toContain(inWords(claim.text, report));
    for (const s of report.suspects!) {
      expect(page).toContain(s.summary);
      expect(page).toContain(inWords(s.reason!, report));
    }
  });

  it("fills all four cells of the proof grid from the matching runs", () => {
    const [a, b] = report.verdict!.cause_ids;
    const cells = [[], [b], [a], [a, b]].map((on) => runWith(on, report.replay!.runs)!);
    const html = renderToStaticMarkup(<Investigation report={report} isSaved />);
    const grid = html.slice(html.indexOf('class="grid"'), html.indexOf("</table>", html.indexOf('class="grid"')));
    expect([...grid.matchAll(/<b>([^<]+)<\/b>/g)].map((m) => m[1])).toEqual(cells.map((r) => `${r.metric_value!.toFixed(1)}%`));
    expect([...grid.matchAll(/>(EV-\d+)</g)].map((m) => m[1])).toEqual(cells.map((r) => r.evidence_id));
  });

  it("says when a cleared suspect was never replayed", () => {
    const untested = report.suspects!.filter((s) => s.status === "cleared" && !s.replayable);
    expect(untested.length).toBeGreaterThan(0);
    for (const s of untested) expect(suspectStatus(s, report.replay!.runs)).toBe("Cleared, not tested");
    const tested = { ...report.suspects!.find((s) => s.status === "cause")!, status: "cleared" } as Suspect;
    expect(suspectStatus(tested, report.replay!.runs)).toBe("Cleared");
  });

  it("does not show buttons for pages that do not exist", () => {
    expect(page).not.toMatch(/Review the fix/);
    expect(renderToStaticMarkup(<Investigation report={report} isSaved />)).not.toMatch(/>Report<|disabled/);
  });
});

describe("other results", () => {
  it("shows no proof grid and no cause when no known change is to blame", () => {
    const page = text(sample("INC-0032"));
    expect(page).toContain("No known change caused this");
    expect(page).toContain("What we could not check");
    expect(page).toContain(inWords(sample("INC-0032").verdict!.missing[0], sample("INC-0032")));
    expect(page).not.toMatch(/ Proof | Cause | Cleared/);
  });

  it("lists what is missing and names no cause when evidence is insufficient", () => {
    const page = text(invented);
    expect(page).toContain("Not enough evidence");
    expect(page).toContain("What we could not check");
    expect(page).toContain("Invented gap one");
    expect(page).toContain("Invented gap two");
    expect(page).toContain("What would settle it Invented answer");
    expect(page).not.toMatch(/ Proof | Cause | Proven /);
  });

  it("shows no incident, suspects or proof when the number is normal", () => {
    const page = text(sample("INC-0029"));
    expect(page).toContain("No incident");
    expect(page).not.toMatch(/ Proof | What we could not check | Impact /);
  });
});

describe("missing and broken data", () => {
  it.each(ALL)("has every evidence item that %s cites", (id) => {
    const report = sample(id);
    const known = new Set(report.evidence.map((e) => e.evidence_id));
    const cited = renderToStaticMarkup(<Investigation report={report} isSaved />).match(/EV-\d+/g)!;
    expect(cited.filter((c) => !known.has(c))).toEqual([]);
  });

  it("says not available instead of guessing", () => {
    const report = sample("INC-0042");
    report.replay!.runs = report.replay!.runs.filter((r) => r.changes_on.length !== 1);
    report.location!.priority_bad = null;
    report.evidence = [];
    delete report.impact;
    delete report.trace;
    delete report.watched;
    const page = text(report);
    expect(page).toContain("Daily values: not available");
    expect(page).toContain("Bad priority records counted for severity: not available");
    expect(page).toContain("Impact not available");
    expect(page).toContain("Reasoning trace not available");
    expect(page).toContain("Other numbers checked not available");
  });

  it("rejects an unknown ID", async () => {
    await expect(loadInvestigation("INC-9999")).rejects.toBeInstanceOf(NotFound);
    expect((await loadInvestigation("INC-0042")).isSaved).toBe(true);
  });

  it("shows the company's name and never the connector's ID", async () => {
    for (const id of ALL) {
      const { report } = await loadInvestigation(id);
      expect(text(report)).toContain("Example Ferries");
      expect(text(report) + JSON.stringify(report.evidence)).not.toMatch(/\bfleet\b(?!_)/);
    }
  });
});

describe("impact", () => {
  /** The cells of one impact row, as text. */
  function row(report: Report, label: string): string[] {
    const html = renderToStaticMarkup(<Investigation report={report} isSaved />);
    const found = html.match(new RegExp(`<th scope="row">${label}[^<]*</th>(.*?)</tr>`))!;
    return [...found[1].matchAll(/<td>(?:<b>)?([^<]+)/g)].map((m) => m[1]);
  }

  it("shows one count, with the split by priority, when the comparisons agree", () => {
    const g = sample("INC-0042").impact!.groups.find((x) => x.name === "wrongly_bad")!;
    expect(row(sample("INC-0042"), g.label)).toEqual([g.records, g.by_priority.medical, g.by_priority.passenger].map(String));
  });

  it("shows a range when they differ", () => {
    const report = sample("INC-0049");
    const counts = report.impact!.results!.map((r) => r.groups.find((g) => g.name === "wrongly_bad")!.records);
    expect(Math.min(...counts)).toBeLessThan(Math.max(...counts));
    expect(row(report, "wrongly marked late")[0]).toBe(`${Math.min(...counts)} to ${Math.max(...counts)}`);
    expect(text(report)).toContain(report.impact!.summary!);
  });

  it("gives the reason when there is no count", () => {
    expect(text(sample("INC-0032"))).toContain(sample("INC-0032").impact!.reasons[0]);
  });
});

it("lists every step of the trace, closed at first", () => {
  const report = sample("INC-0042");
  const html = renderToStaticMarkup(<Investigation report={report} isSaved />);
  const trace = html.slice(html.indexOf('<details class="panel log trace">'), html.indexOf("Evidence log"));
  expect(trace.match(/<li>/g)!.length).toBe(report.trace!.items.length);
});

it("shows the gaps of the real insufficient-evidence run", () => {
  const report = sample("INC-0045");
  for (const m of report.verdict!.missing) expect(text(report)).toContain(inWords(m, report));
  const settle = report.verdict!.would_settle;
  expect(text(report)).toContain(`What would settle it ${settle?.length ? settle[0] : "not available"}`);
});

describe("the incidents page", () => {
  it("lists every saved run with a link, number, severity and verdict", async () => {
    const { rows } = await listIncidents();
    expect(rows.map((r) => r.incident_id)).toEqual([...ALL].reverse());
    const html = renderToStaticMarkup(<Incidents rows={rows} isSaved />);
    for (const id of ALL) {
      const tr = html.split("<tr").find((part) => part.includes(`/incidents/${id}"`))!;
      const d = sample(id).detection!;
      expect(tr).toContain(`${d.actual!.toFixed(1)}%`);
      if (d.severity) expect(tr).toContain(`severity: ${d.severity}`);
      else expect(tr).not.toContain("severity");        // a normal day has none
    }
  });

  it("has an empty state", () => {
    expect(renderToStaticMarkup(<Incidents rows={[]} isSaved />)).toContain("No incidents yet");
  });
});

it("shows each further check: what was unknown, who chose it and why, what came back and what it changed", () => {
  const report = sample("INC-0032");
  report.rounds = [{ number: 1, unknown: "What else changed", check_id: "test_older_changes", question: "Undo the older changes", chosen_by: "ai", why: "One of them may matter",
    rows: 2, came_back: "The number is 96.4, which is normal", changed: "The fixed rules now say PROVEN: SUS-09", evidence_ids: [] }];
  const page = text(report);
  for (const part of ["Undo the older changes", "Chosen by the AI", "What else changed", "One of them may matter", "which is normal", "The fixed rules now say proven", "It never decides the verdict"])
    expect(page).toContain(part);
  expect(text(sample("INC-0042"))).not.toContain("What we checked next");
});

it("fills all four boxes when an old harmless change stayed in place", () => {
  const run = (id: string, changes_on: string[], is_bad: boolean) => ({ ...sample("INC-0042").replay!.runs[0], run_id: id, changes_on, is_bad });
  // The real runs of a case where one cause is 12 days old (S9) and another old change is harmless (S8).
  const runs = [run("1", ["S5", "S8", "S9"], true), run("2", ["S8", "S9"], false), run("3", ["S5"], false), run("4", ["S8"], false), run("5", ["S9"], false), run("6", ["S5", "S9"], true)];
  expect([[], ["S5"], ["S9"], ["S5", "S9"]].map((on) => runWith(on, runs, ["S8"])?.run_id)).toEqual(["4", "3", "5", "6"]);
  expect(runWith([], runs)).toBeUndefined();
});

it("fills the four boxes while the replay still runs, also with an old change in the list", () => {
  const report = sample("INC-0042");
  report.suspects!.push({ ...report.suspects![0], suspect_id: "SUS-99", older: true, replayable: true, status: "open" });
  const page = text({ ...report, status: "investigating", verdict: null });
  expect(page).toContain("the 2 changes");
  expect(page).toContain("In place:");
});
