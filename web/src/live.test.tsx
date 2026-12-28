import { readdirSync, readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { follow } from "./data";
import { combine, isOver, mergeSteps, oneAtATime } from "./live";
import { Incidents } from "./pages/Incidents";
import { Investigation } from "./pages/Investigation";
import type { Report, TraceStep } from "./types";

const done: Report = JSON.parse(readFileSync(new URL("../sample/INC-0042.json", import.meta.url), "utf8"));
const steps = done.trace!.items;
const streamed = (s: TraceStep): TraceStep => { const { saved_as: _, ...rest } = s; return rest; };

/** The same real run as it looked after its first n steps: the report is behind, the stream is not. */
function partWay(n: number): Report {
  const report: Report = { ...done, status: "investigating", complete: false, replay: null, verdict: null, impact: null, checks: [],
    trace: { ...done.trace!, items: steps.slice(0, n - 3) } };
  return combine(report, steps.slice(0, n).map(streamed));
}
const html = (report: Report, connected = true) => renderToStaticMarkup(<Investigation report={report} isSaved={false} connected={connected} />);

describe("steps", () => {
  it("are neither lost nor repeated when the stream starts again", () => {
    const before = steps.slice(0, 20).map(streamed), after = steps.slice(5).map(streamed);
    const all = mergeSteps([...before, ...after], steps.slice(0, 10));
    expect(all.map((s) => s.step_id)).toEqual(steps.map((s) => s.step_id));
    expect(all[2].saved_as).toEqual(steps[2].saved_as);     // the saved copy links to the evidence
  });

  it("fill the proof grid run by run", () => {
    const runs = steps.filter((s) => s.name === "replay_run");
    expect(html(partWay(runs[0].step_id)).match(/Not run yet/g)).toHaveLength(3);
    expect(html(partWay(runs[1].step_id)).match(/Not run yet/g)).toHaveLength(2);
    const all = html(partWay(runs[runs.length - 1].step_id));
    expect(all).not.toContain("Not run yet");
    expect(all).toContain("Proof, still running");
    expect(all).toContain("Investigating");
    expect(all).not.toContain("Proven");
  });

  it("give the same page as the saved report once it is over", () => {
    expect(isOver("verdict_ready") && !isOver("investigating")).toBe(true);
    const over = html(combine({ ...done, status: "verdict_ready" }, []));
    expect(over).toContain("Proven");
    expect(over).not.toMatch(/Happening now|Saved run<|Running/);
  });
});

describe("a dropped connection", () => {
  it("is shown", () => {
    expect(html(done, false)).toContain("Connection lost");
    expect(renderToStaticMarkup(<Incidents rows={[]} isSaved={false} connected={false} />)).toContain("Connection lost");
  });

  it("is opened again when the browser gave up, until it is stopped", () => {
    vi.useFakeTimers();
    const made: { readyState: number; close(): void; onerror?: () => void; onopen?: () => void; addEventListener(): void }[] = [], line: boolean[] = [];
    const connect = () => { made.push({ readyState: 0, close() {}, addEventListener() {} }); return made[made.length - 1] as never; };
    const stop = follow("/events", ["incidents"], () => {}, (ok) => line.push(ok), connect);
    made[0].onopen!();
    made[0].onerror!();                                     // still connecting: the browser does it by itself
    vi.advanceTimersByTime(5000);
    expect(made).toHaveLength(1);
    made[0].readyState = 2;
    made[0].onerror!();
    vi.advanceTimersByTime(5000);
    expect(made).toHaveLength(2);
    made[1].readyState = 2;
    made[1].onerror!();
    stop();
    vi.advanceTimersByTime(5000);
    expect(made).toHaveLength(2);
    expect(line).toEqual([true, false, false, false]);
    vi.useRealTimers();
  });
});

it("reads again once after many events, never twice at the same time", async () => {
  let running = 0, most = 0, reads = 0;
  const go = oneAtATime(async () => { reads++; most = Math.max(most, ++running); await Promise.resolve(); running--; });
  for (let i = 0; i < 10; i++) go();
  await new Promise((r) => setTimeout(r, 5));
  expect([most, reads]).toEqual([1, 2]);
});

it("holds no token, and sends nothing but GET requests outside decide.ts", () => {
  const files = readdirSync(new URL(".", import.meta.url), { recursive: true, encoding: "utf8" }).filter((f) => /\.tsx?$/.test(f) && !f.includes(".test."));
  expect(files.length).toBeGreaterThan(10);
  const text = (file: string) => readFileSync(new URL(file.replaceAll("\\", "/"), import.meta.url), "utf8");
  for (const file of files) expect(text(file)).not.toMatch(file === "decide.ts" ? /MONITOR_TOKEN|authorization|\/signals/i : /MONITOR_TOKEN|authorization|\/signals|method:/i);
  expect(text("decide.ts").match(/post(<\w+>)?\(`[^`]*`/g)).toEqual([
    "post<Package>(`${incident(id)}/package`", "post<AgainAnswer>(`${incident(id)}/decision`", "post(`${incident(id)}/again`", "post(`${incident(id)}/applied`",
    "post<CheckAnswer>(`/check-change`", "post<Memory>(`/memory/${encodeURIComponent(id)}/decision`", "post<Opened>(`/files/open`"]);
});
