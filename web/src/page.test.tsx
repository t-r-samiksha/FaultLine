import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { loadInvestigation, NotFound } from "./data";
import { runWith, suspectStatus } from "./format";
import { Investigation } from "./pages/Investigation";
import type { Report, Suspect } from "./types";

const sample = (id: string): Report => JSON.parse(readFileSync(new URL(`../sample/${id}.json`, import.meta.url), "utf8"));

/** The page as plain text, with tags removed. */
function text(report: Report): string {
  return renderToStaticMarkup(<Investigation report={report} isSample />)
    .replace(/<[^>]+>/g, " ").replaceAll("&gt;", ">").replaceAll("&lt;", "<").replaceAll("&#x27;", "'")
    .replaceAll("&quot;", '"').replaceAll("&amp;", "&").replace(/\s+/g, " ");
}

// INVENTED, for this test only. It is not a real investigation and must never be shown on the page.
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
    verdict: "INSUFFICIENT_EVIDENCE", finding: null, cause_ids: [], missing: ["Invented gap one", "Invented gap two"],
    causal_chain: [{ text: "Invented claim", evidence_ids: ["EV-0001"] }],
  },
  evidence: [{ evidence_id: "EV-0001", source: "test", request: "none", result: [{ day: "2000-01-02", value: 1 }], result_sha256: "none", retrieved_at: "2000-01-02T00:00:00Z" }],
};

describe("the proven report", () => {
  const report = sample("INC-0014");
  const page = text(report);

  it("shows the values, claims and suspects from the file", () => {
    expect(page).toContain(`${report.detection!.actual}%`);
    expect(page).toContain("Sample data");
    expect(page).toContain("Proven");
    for (const claim of report.verdict!.causal_chain) expect(page).toContain(claim.text);
    for (const s of report.suspects!) {
      expect(page).toContain(s.summary);
      expect(page).toContain(s.reason!);
    }
  });

  it("fills all four cells of the proof grid from the matching runs", () => {
    const [a, b] = report.verdict!.cause_ids;
    const cells = [[], [b], [a], [a, b]].map((on) => runWith(on, report.replay!.runs)!);
    const html = renderToStaticMarkup(<Investigation report={report} isSample />);
    const grid = html.slice(html.indexOf('class="grid"'), html.indexOf("</table>", html.indexOf('class="grid"')));
    expect([...grid.matchAll(/<b>([^<]+)<\/b>/g)].map((m) => m[1])).toEqual(cells.map((r) => `${r.metric_value}%`));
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
    expect(renderToStaticMarkup(<Investigation report={report} isSample />)).not.toMatch(/>Report<|disabled/);
  });
});

describe("other results", () => {
  it("shows no proof grid and no cause when no known change is to blame", () => {
    const page = text(sample("INC-0009"));
    expect(page).toContain("No known change caused this");
    expect(page).toContain("What we could not check");
    expect(page).toContain(sample("INC-0009").verdict!.missing[0]);
    expect(page).not.toMatch(/ Proof | Cause | Cleared/);
  });

  it("lists what is missing and names no cause when evidence is insufficient", () => {
    const page = text(invented);
    expect(page).toContain("Not enough evidence");
    expect(page).toContain("What we could not check");
    expect(page).toContain("Invented gap one");
    expect(page).toContain("Invented gap two");
    expect(page).not.toMatch(/ Proof | Cause | Proven /);
  });

  it("shows no incident, suspects or proof when the number is normal", () => {
    const page = text(sample("INC-0006"));
    expect(page).toContain("No incident");
    expect(page).not.toMatch(/ Proof | What we could not check | Impact /);
  });
});

describe("missing and broken data", () => {
  it.each(["INC-0014", "INC-0009", "INC-0006"])("has every evidence item that %s cites", (id) => {
    const report = sample(id);
    const known = new Set(report.evidence.map((e) => e.evidence_id));
    const cited = renderToStaticMarkup(<Investigation report={report} isSample />).match(/EV-\d+/g)!;
    expect(cited.filter((c) => !known.has(c))).toEqual([]);
  });

  it("says not available instead of guessing", () => {
    const report = sample("INC-0014");
    report.replay!.runs = report.replay!.runs.filter((r) => r.changes_on.length !== 1);
    report.location!.priority_bad = null;
    report.evidence = [];
    const page = text(report);
    expect(page).toContain("Daily values: not available");
    expect(page).toContain("Bad priority records in that group not available");
    expect(page.match(/not available/g)!.length).toBeGreaterThanOrEqual(7);
  });

  it("rejects an unknown ID", async () => {
    await expect(loadInvestigation("INC-9999")).rejects.toBeInstanceOf(NotFound);
    expect((await loadInvestigation("INC-0014")).isSample).toBe(true);
  });
});
