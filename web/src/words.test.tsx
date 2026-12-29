import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { howMany, inWords, metricValue } from "./format";
import { Incidents } from "./pages/Incidents";
import { Investigation } from "./pages/Investigation";
import type { Report } from "./types";

const saved: Report = JSON.parse(readFileSync(new URL("../sample/INC-0042.json", import.meta.url), "utf8"));
const names = { records: "parcels", good: "on time", bad: "late", titles: { parcel_promises: "Promised times" } };
const report = { ...saved, names, location: { ...saved.location!, steps: [...saved.location!.steps, { ...saved.location!.steps[0], name: "route_plan" }] },
  suspects: [{ ...saved.suspects![0], suspect_id: "SUS-03", change_ref: "CH-00019", summary: "Simpler SQL" }, { ...saved.suspects![0], suspect_id: "SUS-04", change_ref: "unlogged route_plan v3", summary: "New SQL, but nobody logged this" }] } as Report;
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("a sentence has no codes, also for steps that the company gave no title", () => {
  expect(inWords("Put back the SQL of parcel_promises from before CH-00019", report)).toBe("Put back the SQL of “Promised times” from before “Simpler SQL”");
  expect(inWords("Undo SUS-03 and CH-00019 (Simpler SQL)", report)).toBe("Undo “Simpler SQL” and “Simpler SQL”");
  expect(inWords("What unlogged route_plan v3 did to route_plan", report)).toBe("What “New SQL, but nobody logged this” did to “Route plan”");
});

test("the same number of decimals, and one is not many", () => {
  const percent = { metric: "m", measure: { kind: "percent" as const, unit: null, bad_when: null, digits: 2, min_change: 2, min_spread: 1, past_change: 0, gap: 0 } };
  expect([97, 97.12, 83.3333].map((v) => metricValue(v, percent))).toEqual(["97.0%", "97.1%", "83.3%"]);
  expect(howMany(1, "batches")).toBe("1 of the batches");
});

test("a failed investigation says why, and a person can start it again", () => {
  const failed = { ...saved, complete: false, status: "failed", failed_because: "The sandbox could not be used: no answer", detection: null, verdict: null } as unknown as Report;
  const page = text(renderToStaticMarkup(<Investigation report={failed} isSaved={false} />));
  expect(page).toContain("The sandbox could not be used: no answer.");
  expect(page).toContain("Investigate again");
  expect(text(renderToStaticMarkup(<Investigation report={failed} isSaved />))).not.toContain("Investigate again");
  const rows = [{ incident_id: "INC-0001", metric: null, status: "failed", severity: null, verdict: null, actual: null, expected: null, created_at: "2026-12-29T00:00:00Z", causes: [], also_wrong: [], failed_because: "The sandbox could not be used: no answer" }];
  expect(text(renderToStaticMarkup(<Incidents rows={rows as never} isSaved={false} />))).toContain("The sandbox could not be used");
});

test("an unknown address has a page with the menu", () => {
  const main = readFileSync(new URL("./main.tsx", import.meta.url), "utf8");
  expect(main).toContain("There is no page at this address");
});
