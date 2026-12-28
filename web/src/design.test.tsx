import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Layers, layersOf, slipOf } from "./components/Layers";
import { inWords, metricValue } from "./format";
import { Incidents } from "./pages/Incidents";
import { Investigation } from "./pages/Investigation";
import type { IncidentRow, Measure, Report, Step } from "./types";

const sample = (id: string): Report => JSON.parse(readFileSync(new URL(`../sample/${id}.json`, import.meta.url), "utf8"));
const steps = (n: number): Step[] => Array.from({ length: n }, (_, i) => ({ name: `s${i + 1}`, ok: true, finding: null, notes: [], evidence_ids: [] }) as unknown as Step);
const names = { records: "orders", good: "paid", bad: "unpaid", titles: { fct_on_time: "Paid or unpaid" } };
const draw = (report: Report) => renderToStaticMarkup(<Layers report={report} />);

describe("the layers", () => {
  it("keep every step, in order, and the first wrong one always has its own layer", () => {
    for (let n = 2; n <= 12; n++) for (let bad = 1; bad <= n; bad++) {
      const layers = layersOf(steps(n), `s${bad}`, (s) => s);
      expect(layers.flatMap((l) => l.steps.map((s) => s.name))).toEqual(steps(n).map((s) => s.name));
      expect(layers.length).toBeLessThanOrEqual(6);
      const first = layers.find((l) => l.broken)!;
      expect(first.steps.map((s) => s.name)).toEqual([`s${bad}`]);
      expect(layers.slice(layers.indexOf(first)).every((l) => l.broken)).toBe(true);
    }
  });

  it("slip more when the number moved more, but stay in the picture", () => {
    expect(slipOf(-9, 97)).toBeLessThan(slipOf(-15, 97));
    expect([slipOf(-0.1, 97), slipOf(-97, 97), slipOf(9, 97)].every((s) => s >= 18 && s <= 52)).toBe(true);
  });

  it("break only where the report names a wrong step, and never for something that really happened", () => {
    expect(draw(sample("INC-0042"))).toContain('class="cut"');
    const real = draw(sample("INC-0032"));
    expect(real).not.toContain('class="cut"');
    expect(real).toContain("No layer is broken");
    const unknown = sample("INC-0042");
    unknown.location!.first_bad_step = null;
    expect(draw(unknown)).not.toContain('class="cut"');
    expect(draw(unknown)).toContain("was not found");
    unknown.detection!.job_error = { job: "fct_on_time", text: "ERROR" };
    expect(draw({ ...unknown, names })).toContain("“Paid or unpaid” stopped before it finished");
  });
});

it("writes sentences without codes, and keeps an old report word for word", () => {
  const report = sample("INC-0042"), cause = report.suspects!.find((s) => s.status === "cause")!;
  const said = `${cause.suspect_id} changed fct_on_time, so it is INSUFFICIENT_EVIDENCE`;
  expect(inWords(said, report)).toBe(said);
  expect(inWords(said, { ...report, names })).toBe(`“${cause.summary}” changed “Paid or unpaid”, so it is not enough evidence`);
});

it("opens with the sentence of the report, and says so when the number looks better than it is", () => {
  const report: Report = { ...sample("INC-0042"), names, story: { headline: "9 orders were counted as unpaid, but they were paid", causes: null } };
  report.detection!.looks_better = true;
  const html = renderToStaticMarkup(<Investigation report={report} isSaved />);
  expect(html).toContain("<h1>9 orders were counted as unpaid, but they were paid</h1>");
  expect(html).toContain("The number looks better than it really is.");
});

it("shows money with both digits and its unit", () => {
  const measure = { kind: "amount", unit: "EUR", digits: 2 } as Measure;
  expect(metricValue(30212.4, { metric: "revenue", measure })).toBe("30,212.40 EUR");
  expect(metricValue(1800000, { metric: "revenue", measure })).toBe("1,800,000 EUR");
});

it("names every missing number in the list, and draws a break only when a wrong step was found", () => {
  const row: IncidentRow = {
    incident_id: "INC-0002", status: "verdict_ready", metric: "revenue", day: "2027-03-18", result: "incident", actual: null, expected: 40, severity: "S1", breaks: false,
    also_wrong: [{ metric: "orders_counted", title: "Orders counted", actual: null, expected: 100 }], verdict: "INSUFFICIENT_EVIDENCE", finding: null, causes: [], headline: "Revenue is missing",
  };
  const list = (r: IncidentRow) => renderToStaticMarkup(<Incidents rows={[r]} isSaved={false} />);
  expect(list(row).match(/No number/g)).toHaveLength(2);
  expect(list(row)).toContain("Orders counted");
  const cut = (html: string) => html.split("small-layers")[1].split("</svg>")[0];
  expect(cut(list(row))).not.toBe(cut(list({ ...row, breaks: true })));
});

it("calls a cause likely when it is supported but not proven", () => {
  const report = sample("INC-0042"), page = (r: Report) => renderToStaticMarkup(<Investigation report={r} isSaved />);
  expect(page(report)).not.toContain("Likely cause");
  report.verdict!.verdict = "SUPPORTED";
  expect(page(report)).toContain("Likely cause");
});
