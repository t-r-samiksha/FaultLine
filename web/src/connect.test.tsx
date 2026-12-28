import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Connect } from "./pages/Connect";
import type { Connection } from "./types";

const found: Connection = {
  platform: "a_platform", platform_title: "A Company", can_start: true, best: ["PROVEN for changes of SQL"],
  systems: [{ name: "Files", kind: "ZIP", state: "connected", text: "Always ready", tested: "Real files", best: "PROVEN" },
    { name: "Bookings", kind: "MySQL", state: "not connected", text: "Put an address in .env", tested: "A real server", best: "PROVEN for one setting" },
    { name: "Scanners", kind: "MongoDB", state: "cannot be read", text: "No answer", tested: "A real server", best: "SUPPORTED" }],
  items: [{ name: "Read-only login", state: "ready", text: "A write was refused" }, { name: "Change log", state: "missing", text: "Not found" }, { name: "Sandbox", state: "not possible", text: "Same server" }],
};
const html = (shown: Connection | null, problem = "") => renderToStaticMarkup(<Connect found={shown} problem={problem} busy={false} check={() => {}} />);

it("shows what the check found, in words and not only in colour", () => {
  expect(html(found)).toMatch(/Ready[\s\S]*A write was refused[\s\S]*Missing[\s\S]*Not found[\s\S]*Not possible[\s\S]*Same server/);
  expect(html(found)).toContain("PROVEN for changes of SQL");
});

it("lists every connector with how it was tested, and one that is not connected does not look like an error", () => {
  const rows = html(found).split("Every connector")[1].split("<tr>").slice(2);
  expect(rows[0]).toMatch(/ok-text">Connected[\s\S]*Real files[\s\S]*PROVEN/);
  expect(rows[1]).toMatch(/quiet">Not connected[\s\S]*MySQL[\s\S]*A real server/);
  expect(rows[1]).not.toMatch(/bad-text|warn-text/);
  expect(rows[2]).toMatch(/bad-text">Cannot be read[\s\S]*No answer/);
});

it("never asks for a login, and claims no connection without code", () => {
  expect(html(found)).not.toContain("<input");
  expect(html(found)).toContain("A developer writes one connector file");
});

it("shows no result when the check could not run", () => {
  expect(html(null, "The API answered 500")).toContain("could not run");
  expect(html(null, "x")).not.toContain("Best verdict");
});

it("says for a missing part what it is good for, what to write and an example, and nothing for a ready one", () => {
  const hint = { good_for: "Only listed changes can be tested", write: "`changes`: what was changed", example: 'changes = Changes("SELECT 1")' };
  const page = html({ ...found, items: [found.items[0], { ...found.items[1], hint }] });
  expect(page).toMatch(/What to write[\s\S]*Only listed changes can be tested[\s\S]*what was changed[\s\S]*Changes\(/);
  expect(page.split("What to write")).toHaveLength(2);
  expect(page).toContain("<code>changes</code>: what was changed");
});
