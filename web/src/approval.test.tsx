import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import { decide } from "./decide";
import { Approval } from "./pages/Approval";
import type { Fix, Package } from "./types";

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
const html = (shown: Package | null, note = "") => renderToStaticMarkup(<Approval id="INC-0002" pack={shown} problem="" busy={false} note={note} setNote={() => {}} act={() => {}} />);
afterEach(() => vi.unstubAllGlobals());

it("shows why a fix was rejected, and which one is recommended", () => {
  expect(html(pack())).toMatch(/6 parcels are hidden[\s\S]*Rejected/);
  expect(html(pack())).toContain("Recommended");
  expect(html(pack())).toContain("Approving changes nothing on the platform");
});

it("needs a note to reject or send back, but not to approve", () => {
  const without = html(pack());
  expect(without).toMatch(/<button>Approve this patch/);
  expect(without).toMatch(/<button disabled="">Send back/);
  expect(without).toMatch(/<button disabled="">Reject/);
  expect(html(pack(), "Not now")).toMatch(/<button>Reject/);
  expect(html(pack(), "   ")).toMatch(/<button disabled="">Reject/);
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
  await decide("INC-0002", pack(), "approve", "");
  expect(fetched.mock.calls[0][0]).toMatch(/\/incidents\/INC-0002\/decision$/);
  expect(JSON.parse(fetched.mock.calls[0][1]!.body as string)).toEqual({ decision: "approve", package_version: 3, patch_sha256: "hash-FIX-A", note: null });
});
