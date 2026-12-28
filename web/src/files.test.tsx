import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Files } from "./pages/Files";
import { Investigation } from "./pages/Investigation";
import type { Opened, Report } from "./types";

const nothing = () => undefined;
const page = (opened: Opened | null, name = "") => renderToStaticMarkup(
  <Files examples={["complete.zip"]} opened={opened} problem="" busy={false} name={name} setName={nothing} open={nothing} start={nothing} setOpened={nothing} />);
const messy: Opened = {
  file_id: "files-1", standard: false, unknown: ["kpi.csv"], said: ["The AI looked at 1 file"], looks: { "kpi.csv": "columns: when, pct" }, columns: { "kpi.csv": ["when", "pct"] },
  plan: { about: {}, confirmed_by: null, files: [{ file: "kpi.csv", role: "metric", columns: { day: "when", value: "pct" }, name: null, version: null }],
    found: [{ file: "a.log", line: 7, quote: "limit changed to <b>5</b>", layer: "config", target: "limit", at: "2027-01-12T00:00:00Z", found_by: "ai" }] },
  roles: { metric: { needed: ["day", "value"], optional: ["first"] } },
};
const button = (html: string) => html.match(/<button[^>]*>(?:This is right\. )?Investigate<\/button>/)![0];

it("asks a person to confirm an unknown layout, and does not start without a name", () => {
  const html = page(messy);
  expect(html).toContain("Please check which file is what");
  expect(html).toContain("day (needed)");
  expect(html).toContain("a.log, line 7");
  expect(html).toContain("checked word for word");
  expect(html).not.toContain("<b>5</b>"); // text from a file is only text
  expect(button(html)).toContain("disabled");
  expect(button(page(messy, "Asha"))).not.toContain("disabled");
});

it("starts the standard layout without questions", () => {
  const html = page({ ...messy, standard: true, unknown: [] });
  expect(html).toContain("every file is known");
  expect(html).not.toContain("Your name");
  expect(button(html)).not.toContain("disabled");
});

it("offers no fix for an incident that came from files", () => {
  const report: Report = { ...JSON.parse(readFileSync(new URL("../sample/INC-0042.json", import.meta.url), "utf8")), status: "verdict_ready" };
  const html = (platform: string) => renderToStaticMarkup(<Investigation report={{ ...report, platform }} isSaved={false} connected />);
  expect(html("another_company")).toContain("/approval");
  expect(html("files")).not.toContain("/approval");
  expect(html("files")).toContain("came from files");
});
