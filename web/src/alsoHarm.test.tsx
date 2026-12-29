import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { Top } from "./components/Top";
import { FIX_WORDS, suspectStatus } from "./format";
import { Approval } from "./pages/Approval";
import { Investigation } from "./pages/Investigation";
import type { Package, Report } from "./types";

const saved: Report = JSON.parse(readFileSync(new URL("../sample/INC-0042.json", import.meta.url), "utf8"));
const cause = saved.verdict!.cause_ids[0], other = saved.suspects!.find((s) => !saved.verdict!.cause_ids.includes(s.suspect_id) && s.replayable)!;
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
/** One cause, and a smaller mistake that was undone while the cause was tested. */
const report: Report = {
  ...saved, suspects: saved.suspects!.map((s) => ({ ...s, status: s.suspect_id === cause ? "cause" : s === other ? "also_harm" : "cleared" })),
  verdict: { ...saved.verdict!, cause_ids: [cause] },
  detection: { ...saved.detection!, actual: 89.4 },
  replay: { ran: true, also_harm: [[other.suspect_id]], runs: [
    { ...saved.replay!.runs[0], run_id: "1", older_on: [], changes_on: [cause, other.suspect_id], metric_value: 89.4, is_bad: true },
    { ...saved.replay!.runs[0], run_id: "2", older_on: [], changes_on: [cause], metric_value: 92.7, is_bad: true },
    { ...saved.replay!.runs[0], run_id: "3", older_on: [], changes_on: [], metric_value: 97.1, is_bad: false }] },
  story: { headline: "93 parcels were counted as late, but they were on time", causes: null, also: [`${other.summary}: 39 parcels`] },
};

describe("a smaller mistake next to the cause", () => {
  const page = text(renderToStaticMarkup(<Investigation report={report} isSaved />));

  test("it stands at the top, apart from the cause", () => {
    expect(page).toContain(`Also did harm: ${other.summary}: 39 parcels`);
    expect(suspectStatus(report.suspects!.find((s) => s.suspect_id === other.suspect_id)!, report.replay!.runs)).toBe("Also did harm");
  });

  test("the proof says why its number is not the one at the top", () => {
    expect(page).toContain(`89.4% at the top is with every change in place. The runs below were made without “${other.summary}” too, so that only the cause differs between them.`);
  });

  test("the grid compares two runs that differ only in the cause, and does not stay empty", () => {
    // The runs of a real incident: the cause alone, without any other change, was never run.
    const ids = saved.suspects!.map((s) => s.suspect_id).filter((id) => id !== cause && id !== other.suspect_id), sample = saved.replay!.runs[0];
    const made = (run_id: string, changes_on: string[], metric_value: number, is_bad: boolean) => ({ ...sample, run_id, older_on: [], changes_on, metric_value, is_bad });
    const runs = [made("1", [...ids, other.suspect_id, cause], 89.4, true), made("2", [], 97.1, false), made("3", [...ids, cause], 92.7, true), made("4", [...ids, other.suspect_id], 93.9, false), made("5", ids, 97.1, false)];
    const html = renderToStaticMarkup(<Investigation report={{ ...report, replay: { ...report.replay!, runs } }} isSaved />), from = html.indexOf('class="grid"');
    expect([...html.slice(from, html.indexOf("</table>", from)).matchAll(/<b>([^<]+)<\/b>/g)].map((m) => m[1])).toEqual(["93.9%", "89.4%"]);
    expect(text(html)).toContain("The other changes were in place in all of these runs, so only the cause differs between them.");
  });

  test("without other undone changes there is no such sentence", () => {
    const plain = { ...report, replay: { ...report.replay!, also_harm: [], runs: [{ ...report.replay!.runs[1], metric_value: 89.4 }, report.replay!.runs[2]] } };
    expect(text(renderToStaticMarkup(<Investigation report={plain} isSaved />))).not.toContain("at the top is with every change");
  });
});

test("a repair that leaves something wrong is not called right again", () => {
  expect(FIX_WORDS.partly).toBe("The number is normal, but not every record is right");
  const pack = { incident_id: "INC-0042", version: 1, status: "partly", summary: "", causes: [], fixes: [], recommended: null, not_drafted: [], rollback: [], past_data: "", unknowns: [], decisions: [],
    left: "39 parcels are still wrong after this fix", recovery: { result: "partly", text: "The number is normal again, but 39 parcels are still wrong because of “x”", checks: {} } } as unknown as Package;
  const page = text(renderToStaticMarkup(<Approval {...{ id: "INC-0042", pack, problem: "", busy: false, note: "", setNote: () => {}, name: "", setName: () => {}, answer: "", act: () => {}, report }} />));
  expect(page).toContain("39 parcels are still wrong because of");
  expect(page).toContain("39 parcels are still wrong after this fix.");
  expect(page).toContain("Draft and test fixes");         // for what is left
  expect(page).not.toContain("right again");
});

test("on a phone every page of the menu can be seen", () => {
  const css = readFileSync(new URL("./style.css", import.meta.url), "utf8"), phone = css.split("@media (max-width: 860px)").slice(1).join("\n");
  expect(phone).toMatch(/\.top nav \{[^}]*flex-wrap: wrap/);
  expect(phone).not.toMatch(/\.top nav \{[^}]*overflow-x: auto/);
  expect(text(renderToStaticMarkup(<Top isSaved={false} />))).toContain("Open files");
});
