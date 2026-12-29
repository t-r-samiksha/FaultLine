import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import { decide } from "./decide";
import { againText, aiText, Approval } from "./pages/Approval";
import type { Fix, Package, Report } from "./types";

const ok = { passed: true, text: "fine", records: 0 };
const fix = (id: string, result: "pass" | "reject"): Fix => ({
  fix_id: id, title: `Fix ${id}`, drafted_by: "faultline", file: "models/a.sql", patch: "-old\n+new\n", patch_sha256: `hash-${id}`, risks: ["A risk"],
  value: 96.4, result, evidence_id: "EV-0040",
  tests: { recovered: ok, repaired: ok, honest: result === "pass" ? ok : { passed: false, text: "6 parcels are hidden", records: 6 }, contained: ok, reversible: ok },
});
const pack = (more: Partial<Package> = {}): Package => ({
  incident_id: "INC-0002", version: 3, status: "awaiting_approval", summary: "The number is wrong", causes: [], fixes: [fix("FIX-A", "pass"), fix("FIX-B", "reject")],
  recommended: "FIX-A", not_drafted: [], rollback: [], past_data: "Run it again", unknowns: [], recovery: null, decisions: [], ...more,
});
const html = (shown: Package | null, note = "", name = "Test Engineer") => renderToStaticMarkup(
  <Approval id="INC-0002" pack={shown} problem="" busy={false} note={note} setNote={() => {}} name={name} setName={() => {}} answer="" act={() => {}} />);
afterEach(() => vi.unstubAllGlobals());

it("shows why a fix was rejected, and which one is recommended", () => {
  expect(html(pack())).toMatch(/6 parcels are hidden[\s\S]*Rejected/);
  expect(html(pack())).toContain("Recommended");
  expect(html(pack())).toContain("Approving changes nothing on the platform");
});

it("says at the top that the recommended fix passed all five tests, but only when that is true", () => {
  const all = html(pack());
  expect(all.match(/Recommended: passed all 5 tests/g)).toHaveLength(2);        // at the top, and in its own block
  expect(all.indexOf("Recommended: passed all 5 tests")).toBeLessThan(all.indexOf("Your decision"));
  const { reversible: _, ...four } = fix("FIX-A", "pass").tests;
  expect(html(pack({ fixes: [{ ...fix("FIX-A", "pass"), tests: four }] }))).not.toContain("passed all");
  expect(html(pack({ status: "no_fix", recommended: null, fixes: [fix("FIX-B", "reject")] }))).not.toContain("Recommended");
});

it("shows each fix as a block with its five tests and no wide table, and how to take it back once", () => {
  const all = html(pack({ rollback: ["Take the patch back", "Run the pipeline again"] })), blocks = all.split('<ul class="fixes">')[1].split("</ul>")[0].split("<li").slice(1);
  expect(blocks).toHaveLength(2);
  for (const block of blocks) expect([...block.matchAll(/<dt>(\w+)<\/dt>/g)].map((m) => m[1])).toEqual(["recovered", "repaired", "honest", "contained", "reversible"]);
  expect(all).not.toContain('<table class="fixes"');
  expect(all.match(/To take it back/g)).toHaveLength(1);
  expect(all).toMatch(/To take it back:<\/b><ol[^>]*><li>Take the patch back<\/li><li>Run the pipeline again/);
});

it("needs a note to reject or send back, but not to approve", () => {
  const without = html(pack());
  expect(without).toMatch(/<button>Approve this patch/);
  expect(without).toMatch(/<button disabled="">Send back/);
  expect(without).toMatch(/<button disabled="">Reject/);
  expect(html(pack(), "Not now")).toMatch(/<button>Reject/);
  expect(html(pack(), "   ")).toMatch(/<button disabled="">Reject/);
});

it("needs a name for every decision, and says that it is not verified", () => {
  for (const name of ["", "  "]) expect(html(pack(), "Not now", name)).not.toContain("<button>");
  expect(html(pack())).toContain("does not verify it");
  const decided = html(pack({ decisions: [{ decision: "send_back", name: "Asha", note: "Look again", at: "2027-01-12T10:20:30Z", package_version: 1 }] }));
  expect(decided).toContain("send back by Asha, 12 January 2027, 10:20 UTC");
});

it("lets a person send back an incident without a fix, and says when nothing new was tested", () => {
  expect(html(pack({ status: "no_fix", recommended: null }), "See CHG-1")).toMatch(/<button>Send back/);
  expect(html(pack({ status: "no_fix", recommended: null }))).not.toContain("Approve this patch");
  expect(againText({ again: { started: false, why: "It points to nothing" } })).toContain("no new investigation started. It points to nothing");
  expect(againText({ again: { started: true, round: 2 } })).toContain("Round 2");
});

it("offers 'I have applied this' only after an approval", () => {
  expect(html(pack())).not.toContain("I have applied this");
  expect(html(pack({ status: "approved" }))).toContain("I have applied this");
  expect(html(pack({ status: "approved" }))).not.toContain("Approve this patch");
  expect(html(pack({ status: "rejected" }))).not.toContain("<button");
});

it("offers to draft when there is no package", () => expect(html(null)).toContain("Draft and test fixes"));

it("sends the exact version and patch that was shown", async () => {
  const fetched = vi.fn(async (_url: string, _options?: RequestInit) => new Response("{}"));
  vi.stubGlobal("fetch", fetched);
  await decide("INC-0002", pack(), "approve", "", "Test Engineer");
  expect(fetched.mock.calls[0][0]).toMatch(/\/incidents\/INC-0002\/decision$/);
  expect(JSON.parse(fetched.mock.calls[0][1]!.body as string)).toEqual({ decision: "approve", name: "Test Engineer", package_version: 3, patch_sha256: "hash-FIX-A", note: null });
});

it("shows who wrote each fix, and what the AI did", () => {
  const shown = pack(), fixes = shown.fixes.map((f, n) => ({ ...f, drafted_by: (["ai", "person", "faultline"] as const)[n % 3], changed_lines: 2 }));
  expect(html({ ...shown, fixes })).toMatch(/Written by AI, 2 changed lines/);
  expect(aiText(shown)).toContain("turned off");
  expect(aiText(pack({ ai: { status: "unavailable", reason: "it is busy", drafts: 0, asked_again: false } }))).toContain("no draft: it is busy");
  expect(aiText(pack({ ai: { status: "ok", reason: null, drafts: 2, asked_again: true } }))).toMatch(/2 drafts.*went back to it once/);
});

it("offers a new draft after a rejection only when a new round came after it", () => {
  const no = { decision: "reject", name: "Ann", note: "No", package_version: 3, patch_sha256: "x", at: "2027-01-12T10:00:00Z" } as Package["decisions"][number];
  const shown = (at: string) => renderToStaticMarkup(
    <Approval id="INC-0002" pack={pack({ status: "rejected", decisions: [no] })} problem="" busy={false} note="" setNote={() => {}} name="" setName={() => {}} answer="" act={() => {}}
      report={{ sent_back: { round: 1, at } } as unknown as Report} />);
  expect(shown("2027-01-12T11:00:00Z")).toContain("Draft and test fixes");
  expect(shown("2027-01-12T09:00:00Z")).not.toContain("Draft and test fixes");
});

it("does not say that every company has a website", () => {
  expect(html(pack({ fixes: [{ ...fix("FIX-A", "pass"), kind: "setting" }] }))).not.toContain("website");
});
