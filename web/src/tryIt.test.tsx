import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Layers } from "./components/Layers";
import { TryView } from "./components/TryIt";
import { Apply } from "./pages/Apply";
import { exampleText, newestOnly, reportWith, whyNot } from "./tryIt";
import type { Handover, Report, Switch, Tried } from "./types";

const report: Report = JSON.parse(readFileSync(new URL("../sample/INC-0042.json", import.meta.url), "utf8"));
const change = (id: string, more: Partial<Switch> = {}): Switch => ({ suspect_id: id, change_ref: id, summary: `Change ${id}`, is_cause: false, older: false, built_on: null, carries: null, ...more });
const tried = (more: Partial<Tried> = {}): Tried => ({ on: [], value: 96.4, shown: "96.4%", is_bad: false, error: null, broken_step: null, stopped_step: null, wrong: 0, example: null, seconds: 0.4, at: "2027-01-12T18:00:00Z", earlier: false, ...more });
const names = { records: "orders", good: "paid", bad: "unpaid", titles: {} };
const nothing = () => {};

describe("the switches", () => {
  const all = [change("A", { is_cause: true, carries: "B" }), change("B", { is_cause: true, built_on: "A" }), change("C")];
  it("never offer a state that did not exist, and say why", () => {
    expect(whyNot(all[0], all, ["A", "B", "C"])).toContain("Turn that one off first");
    expect(whyNot(all[1], all, ["A", "B", "C"])).toBeNull();
    expect(whyNot(all[0], all, ["A", "C"])).toBeNull();
    expect(whyNot(all[1], all, ["C"])).toContain("Turn that one on first");
  });
  it("show their state in words, for the keyboard and a screen reader too", () => {
    const html = renderToStaticMarkup(<TryView report={report} about={{ available: true, switches: all }} on={["B", "C", "A"]} tried={null} busy={false} problem="" choose={nothing} back={nothing} />);
    expect(html.match(/role="switch"/g)).toHaveLength(3);
    expect(html).toContain('aria-disabled="true"');
    expect(html).toContain("1 other change that can be turned off");
    expect(html).toContain("The verdict of the investigation stays as it is");
  });
  it("say why when the copy is gone", () => {
    expect(renderToStaticMarkup(<TryView report={report} about={{ available: false, why: "The copy is gone", switches: [] }} on={[]} tried={null} busy={false} problem="" choose={nothing} back={nothing} />)).toContain("The copy is gone.");
  });
  it("say when a result was not run now", () => {
    const show = (t: Tried) => renderToStaticMarkup(<TryView report={report} about={{ available: true, switches: all }} on={[]} tried={t} busy={false} problem="" choose={nothing} back={nothing} />);
    expect(show(tried({ earlier: true }))).toContain("From an earlier identical run, 12 January 2027");
    expect(show(tried())).toContain("in 0.4 seconds");
    expect(show(tried({ wrong: 5 }))).toContain("The number looks normal, but records are wrong");
  });
});

it("runs only the newest of several quick choices, and shows only its result", async () => {
  const free: (() => void)[] = [], ran: string[] = [], done = vi.fn();
  const ask = newestOnly((wish: string) => { ran.push(wish); return new Promise<string>((ok) => free.push(() => ok(wish))); }, done);
  ask("one"); ask("two"); ask("three");
  free[0]();
  await vi.waitFor(() => expect(ran).toEqual(["one", "three"]));
  expect(done).not.toHaveBeenCalled();
  free[1]();
  await vi.waitFor(() => expect(done).toHaveBeenCalledWith("three", null, true));
});

describe("the drawing with a result", () => {
  const draw = (t: Tried) => renderToStaticMarkup(<Layers report={reportWith(report, t)} />);
  it("is whole when it is healed, and breaks where it is still wrong", () => {
    expect(draw(tried())).not.toContain('class="cut"');
    expect(draw(tried({ is_bad: true, value: 90, wrong: 4, broken_step: report.location!.steps[1].name }))).toContain('class="cut"');
    expect(draw(tried({ is_bad: null, value: null, error: "ERROR", stopped_step: report.location!.steps[1].name }))).toContain("Stopped here");
  });
  it("leaves the report itself alone", () => {
    const before = JSON.stringify(report);
    reportWith(report, tried());
    expect(JSON.stringify(report)).toBe(before);
  });
});

it("tells about one record without an ID", () => {
  expect(exampleText({ priority: "business", today: "bad", now: "good", right: "good", today_value: "0 EUR", now_value: "48.20 EUR" }, names, "with the fix")).toBe("One of the orders (business) is unpaid with 0 EUR today, and paid with 48.20 EUR with the fix.");
  expect(exampleText({ priority: null, today: "missing", now: "missing", right: "good" }, names, "with your choice")).toBe("One of the orders is not counted today, and still not counted with your choice.");
});

it("shows both ways to apply a fix, and nothing before the approval", () => {
  const found: Handover = { title: "Put it back", kind: "sql", check: ["Run it"], take_back: ["Take it back"], not_tested: [], by_hand: { text: "SELECT 1", where: "The SQL of the step x", steps: ["Open it"] },
    with_git: { path: "models/x.sql", path_from: "guess", patch: "", branch: "fix/inc-1", message: "Put it back", commands: ["git switch -c fix/inc-1"] } };
  const html = renderToStaticMarkup(<Apply id="INC-0001" found={found} report={null} problem="" usePath={nothing} />);
  for (const text of ["By hand", "With Git", "SELECT 1", "git switch -c fix/inc-1", "only a guess", "Take it back", "Check it"]) expect(html).toContain(text);
  expect(renderToStaticMarkup(<Apply id="INC-0001" found={{ ...found, by_hand: null, with_git: null }} report={null} problem="" usePath={nothing} />)).toContain("There is no approved fix to apply");
});
