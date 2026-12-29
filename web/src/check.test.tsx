import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { SeenBefore } from "./components/SeenBefore";
import { sentence, sizeText } from "./format";
import { Check, Result } from "./pages/Check";
import type { CheckAnswer, CheckPart, Memory, Report } from "./types";

const part = (more: Partial<CheckPart>): CheckPart => ({ incident_id: null, title: "Today's data, 18 March 2027", result: "same", text: "Every one of the 648 orders has the same result as today", records: 0, of: 648, repeats: 0, number_before: "5 EUR", number_after: "5 EUR", examples: [], ...more });
const answer = (more: Partial<CheckAnswer>): CheckAnswer => ({ step: "s", step_title: "Paid or unpaid", result: "no_known_problem", headline: "No known problem found", text: "FAULTLINE knows only today's data and 1 past incident", same_sql: false, parts: [part({})], at: "2027-03-19T00:00:00Z", ...more });
const memory = (more: Partial<Memory>): Memory => ({ incident_id: "INC-0001", title: "223 orders were counted as unpaid", day: "2027-03-18", causes: [], saved_at: "2027-03-19T00:00:00Z", usable: true, why_not: null, records: 658, record_word: "orders", wrong: 223, catches: ["s"], bytes: 34000, active: true, last_used: null, decisions: [], ...more });
const page = (tests: Memory[] | null) => renderToStaticMarkup(<Check steps={[{ step: "s", title: "Paid or unpaid", sql: "SELECT 1" }]} tests={tests} answer={null} problem="" busy={false} check={() => {}} decide={async () => {}} />);

it("says which incident comes back, with examples and a link, and never says safe", () => {
  const html = renderToStaticMarkup(<Result answer={answer({ result: "brings_back", headline: "This brings back INC-0001", parts: [part({}), part({ incident_id: "INC-0001", title: "223 orders", result: "brings_back", text: "223 of the 223 orders", examples: [{ priority: "business", before: "paid, 40.00 EUR", after: "unpaid, 0.00 EUR" }] })] })} />);
  expect(html).toContain('href="/incidents/INC-0001"');
  expect(html).toContain("Comes back");
  expect(html).toContain("paid, 40.00 EUR");
  expect(renderToStaticMarkup(<Result answer={answer({})} />).toLowerCase()).not.toContain("safe");
});

it("lists the tests with their size, their last use and who retired them", () => {
  const html = page([memory({ last_used: "2027-04-02T10:00:00Z" }), memory({ incident_id: "INC-0002", active: false, decisions: [{ active: false, name: "Priya", reason: "New rule.", at: "2027-04-03T00:00:00Z" }] })]);
  expect(html).toContain("658 orders, 34 KB. Last used 2 April 2027.");
  expect(html).toContain("Retired by Priya, 3 April 2027: New rule.<");
  expect(html).toContain("Use this test again");
});

it("says what to expect when there is no test, and why an incident is not one", () => {
  expect(page([])).toContain("There is no test yet");
  expect(page([memory({ usable: false, why_not: "The copy of this incident is gone" })])).toContain("The copy of this incident is gone.");
});

it("shows what was the same as in an earlier incident, as a hint", () => {
  const report = { names: { records: "orders", good: "paid", bad: "unpaid", titles: { payment: "Payment method" } }, suspects: [{ suspect_id: "SUS-02", summary: "Shorter check" }],
    seen_before: { incident_id: "INC-0001", title: "223 orders", step: null, groups: ["payment = bank transfer"], suspect_ids: ["SUS-02"], causes: ["A"] } } as unknown as Report;
  const html = renderToStaticMarkup(<SeenBefore report={report} />);
  expect(html).toContain("Payment method bank transfer");
  expect(html).toContain("Shorter check. It was tested first");
  expect(html).toContain("only a hint");
});

it("ends a sentence once, and writes a size", () => {
  expect([sentence("Gone"), sentence("Gone!"), sizeText(120), sizeText(2_400_000)]).toEqual(["Gone.", "Gone!", "1 KB", "2.4 MB"]);
});

it("does not claim a test when nothing was tested", () => {
  const report = { suspects: [{ suspect_id: "SUS-02", summary: "Shorter check" }], replay: { ran: false, runs: [] },
    seen_before: { incident_id: "INC-0001", title: "223 orders", step: null, groups: [], suspect_ids: ["SUS-02"], causes: ["A"] } } as unknown as Report;
  expect(renderToStaticMarkup(<SeenBefore report={{ ...report, replay: null } as Report} stopped />)).not.toContain("tested first");
});
