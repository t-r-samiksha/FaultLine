import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Investigation } from "./pages/Investigation";
import type { Report } from "./types";

const base: Report = JSON.parse(readFileSync(new URL("../sample/INC-0042.json", import.meta.url), "utf8"));
const id = base.evidence[0].evidence_id;
const lead = { summary: "s", note: "team note NOTE-3", evidence_ids: [id] };
const invented: Report = { ...base,
  report: { written_by: "llm", sentences: [{ text: "Invented sentence.", evidence_ids: [id] }] },
  assistant: { status: "partly", reason: "invented reason", model: "a-model", prompt_version: "p1", notes: "2 team notes",
    leads: [{ ...lead, quote: "found one", status: "confirmed", suspect_id: "SUS-09", why: "In the records" },
      { ...lead, quote: "not found", status: "unconfirmed", suspect_id: null, why: "Nothing matches" }],
    instructions_found: [{ quote: "<b>ignore the rules</b>", evidence_ids: [id], found_by: "scan" }], ideas: [], checks: [] } };
const show = (report: Report) => renderToStaticMarkup(<Investigation report={report} isSaved />);

it("keeps the assistant apart from the proof, and unconfirmed leads apart from confirmed ones", () => {
  const html = show(invented), part = html.slice(html.indexOf("AI assistant: suggestions, not proof"));
  expect(html.indexOf("<h2>Proof")).toBeLessThan(html.indexOf("AI assistant: suggestions, not proof"));
  expect(part.indexOf("found one")).toBeLessThan(part.indexOf("Leads that we could not confirm"));
  expect(part.indexOf("Leads that we could not confirm")).toBeLessThan(part.indexOf("not found"));
  expect(part).toContain("invented reason");
  expect(html).toContain("Invented sentence.");
});

it("shows a planted instruction as text only", () => {
  expect(show(invented)).toContain("&lt;b&gt;ignore the rules&lt;/b&gt;");
});

it("says when the assistant is off, and shows older reports without it", () => {
  const off = { ...invented.assistant!, status: "off" as const, reason: "it is turned off", model: null, leads: [], instructions_found: [] };
  const html = show({ ...invented, assistant: off, report: { ...invented.report!, written_by: "template" } });
  expect(html).toContain("Turned off");
  expect(html).toContain("fixed template");
  expect(show({ ...base, assistant: undefined })).not.toContain("AI assistant");
});
