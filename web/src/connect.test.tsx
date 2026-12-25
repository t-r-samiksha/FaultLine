import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Connect } from "./pages/Connect";
import type { Connection } from "./types";

const found: Connection = {
  platform: "a_platform", platform_title: "A Company", can_start: true, best: ["PROVEN for changes of SQL"],
  items: [{ name: "Read-only login", state: "ready", text: "A write was refused" }, { name: "Change log", state: "missing", text: "Not found" }, { name: "Sandbox", state: "not possible", text: "Same server" }],
};
const html = (shown: Connection | null, problem = "") => renderToStaticMarkup(<Connect found={shown} problem={problem} busy={false} check={() => {}} />);

it("shows what the check found, in words and not only in colour", () => {
  expect(html(found)).toMatch(/Ready[\s\S]*A write was refused[\s\S]*Missing[\s\S]*Not found[\s\S]*Not possible[\s\S]*Same server/);
  expect(html(found)).toContain("PROVEN for changes of SQL");
});

it("never asks for a login, and claims no connection without code", () => {
  expect(html(found)).not.toContain("<input");
  expect(html(found)).toContain("A developer writes one connector file");
});

it("shows no result when the check could not run", () => {
  expect(html(null, "The API answered 500")).toContain("could not run");
  expect(html(null, "x")).not.toContain("Best verdict");
});
