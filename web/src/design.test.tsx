import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { EvidenceDialog, Tags } from "./components/Evidence";
import { Layers, layersOf, slipOf } from "./components/Layers";
import { dayText, inWords, metricValue } from "./format";
import { Incidents } from "./pages/Incidents";
import { Investigation } from "./pages/Investigation";
import type { IncidentRow, Measure, Report, Step } from "./types";

const sample = (id: string): Report => JSON.parse(readFileSync(new URL(`../sample/${id}.json`, import.meta.url), "utf8"));
const steps = (n: number): Step[] => Array.from({ length: n }, (_, i) => ({ name: `s${i + 1}`, ok: true, finding: null, notes: [], evidence_ids: [] }) as unknown as Step);
const names = { records: "orders", good: "paid", bad: "unpaid", titles: { arrivals: "Paid or unpaid" } };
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
    unknown.detection!.actual = null;
    unknown.detection!.job_error = { job: "arrivals", text: "ERROR" };
    expect(draw({ ...unknown, names })).toContain("“Paid or unpaid” stopped before it finished");
  });
});

it("writes sentences without codes, and keeps an old report word for word", () => {
  const report = sample("INC-0042"), cause = report.suspects!.find((s) => s.status === "cause")!;
  const said = `${cause.suspect_id} changed arrivals, so it is INSUFFICIENT_EVIDENCE`;
  expect(inWords(said, { ...report, names: undefined })).toBe(said);        // saved before a report held the names
  expect(inWords(said, { ...report, names })).toBe(`“${cause.summary}” changed “Paid or unpaid”, so it is not enough evidence`);
});

it("does not mistake an ordinary word for the name of a field", () => {
  const said = "186 of the 444 orders with payment method card are unpaid";
  expect(inWords(said, { ...sample("INC-0042"), names: { ...names, titles: { payment: "Payment method" } } })).toBe(said);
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

describe("a step that stopped", () => {
  const stopped = (firstBad: string | null): Report => {
    const report = sample("INC-0042");
    Object.assign(report.detection!, { actual: null, change: null, stopped_step: "arrivals" });
    report.location!.first_bad_step = firstBad;
    return { ...report, names };
  };

  it("looks the same for every company, whether its steps report something wrong or nothing", () => {
    const [one, other] = [draw(stopped("arrivals")), draw(stopped(null))];
    expect(one).toBe(other);
    expect(one).toContain("Stopped here");
    expect(one).not.toContain("goes wrong here");
    expect(one).not.toContain('class="cut"');
    expect(one.match(/class="empty"/g)).toHaveLength(3);         // the step that stopped, the one after it, and the number
    for (const color of ["#E3C98F", "#9FC3B4"]) expect(one.split(`fill="${color}"`)).toHaveLength(2);       // drawn once, only for the past
  });

  it("has the same words in the list and in the details", () => {
    const row: IncidentRow = {
      incident_id: "INC-0002", status: "verdict_ready", metric: "revenue", day: "2027-03-18", result: "incident", actual: null, expected: 40, severity: "S1", breaks: true, stopped_at: "Paid or unpaid",
      also_wrong: [], verdict: "SUPPORTED", finding: null, causes: [], headline: "Revenue is missing",
    };
    const html = renderToStaticMarkup(<Incidents rows={[row]} isSaved={false} />);
    expect(html).toMatch(/Stopped here:<\/span> Paid or unpaid/);
    expect(html).toContain("The newest number is missing");
    expect(html).not.toContain("The newest number is wrong");
    expect(renderToStaticMarkup(<Investigation report={stopped(null)} isSaved />)).toMatch(/<b>Paid or unpaid<\/b>[^/]*<\/code><span>Stopped here/);
  });
});

it("shows several pieces of evidence as one link that opens the list", () => {
  const link = renderToStaticMarkup(<Tags ids={["EV-0001", "EV-0002", "EV-0001", "EV-0003"]} />);
  expect(link.match(/<button/g)).toHaveLength(1);
  expect(link).toContain("3 pieces of evidence");
  const items = sample("INC-0042").evidence, ids = items.slice(0, 3).map((e) => e.evidence_id);
  const list = renderToStaticMarkup(<EvidenceDialog ids={ids} items={items} onClose={() => {}} />);
  for (const id of ids) expect(list).toContain(`>${id}</button>`);
  expect(renderToStaticMarkup(<EvidenceDialog ids={ids.slice(0, 1)} items={items} onClose={() => {}} />)).toContain("What was asked");
});

it("explains how the counts of separate causes add up, and says what was not checked, also for a proof", () => {
  const report = sample("INC-0042"), causes = report.verdict!.cause_ids.map((id) => ({ cause_ids: [id], records: 3, run_id: id, alone: [] }));
  const shown: Report = { ...report, names, not_looked_at: ["Changes from before 13 December 2026"], story: { headline: null, causes: null, counts: "5 orders are wrong in total." }, impact: { ...report.impact!, causes: [...causes, ...causes].slice(0, 2) as never } };
  const html = renderToStaticMarkup(<Investigation report={shown} isSaved />);
  expect(html).toContain("5 orders are wrong in total.");
  expect(html).toMatch(/What we could not check<\/h2><ul[^>]*>.*Changes from before 13 December 2026/);
});

it("writes a percentage, an amount and a date as people do", () => {
  const measure = (kind: Measure["kind"], unit: string | null) => ({ kind, unit, digits: 2 }) as Measure;
  expect(metricValue(87.7, { metric: "share", measure: measure("percent", null) })).toBe("87.7%");
  expect(metricValue(0.96, { metric: "share", measure: measure("rate", null) })).toBe("0.960");
  expect(dayText("2027-01-12")).toBe("12 January 2027");
});
