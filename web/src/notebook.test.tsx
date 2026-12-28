import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Notebook } from "./components/Notebook";
import type { NotebookLine } from "./types";

const line = (n: number, more: Partial<NotebookLine> = {}): NotebookLine => ({ step_id: n, by: "code", kind: "tested", text: `Line ${n}`, evidence_ids: [], ...more });
const many = Array.from({ length: 10 }, (_, i) => line(i + 1));

it("marks each line as AI or code, and links to its step", () => {
  const html = renderToStaticMarkup(<Notebook lines={[line(3), line(9, { by: "AI", kind: "suspects", text: "My first suspicion" })]} running={false} />);
  expect(html).toContain("Code:</b> Line 3.");
  expect(html).toContain("AI:</b> My first suspicion.");
  expect(html).toContain("Step 9");
  expect(html).toContain("1 of 2 lines are from the AI");
});

it("says so when the AI added nothing", () => {
  expect(renderToStaticMarkup(<Notebook lines={[line(1)]} running={false} />)).toContain("The AI added nothing");
});

it("shows the newest lines while it runs, and the beginning afterwards", () => {
  const live = renderToStaticMarkup(<Notebook lines={many} running />), over = renderToStaticMarkup(<Notebook lines={many} running={false} />);
  expect(live).toContain("Line 10.");
  expect(live).not.toContain("Line 1.");
  expect(over).toContain("Line 1.");
  expect(over).not.toContain("Line 10.");
  expect(over).toContain("Show all 10 lines");
});
