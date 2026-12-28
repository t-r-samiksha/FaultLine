import { useEffect, useState } from "react";
import { readNotebook } from "../data";
import type { NotebookLine, Report } from "../types";
import { Tags } from "./Evidence";

const KINDS: Record<NotebookLine["kind"], string> = { noticed: "Noticed", suspects: "Suspects", tested: "Tested", wrong: "Was wrong", next: "Did next", stopped: "Stopped", wrote: "Wrote" };
const FIRST = 6;        // lines that are visible at once when the investigation is over

/** Reads the notebook again whenever the investigation has made another step. */
export function NotebookLive({ report, running = false }: { report: Report; running?: boolean }) {
  const [lines, setLines] = useState<NotebookLine[]>([]);
  const steps = report.trace?.items.length ?? 0, id = report.incident_id;
  useEffect(() => {
    let current = true;
    readNotebook(id).then((found) => { if (current) setLines(found); }, () => {});
    return () => { current = false; };
  }, [id, steps, running]);
  return <Notebook lines={lines} running={running} />;
}

/** Opens the trace and goes to the step that this line comes from. */
function show(step: number) {
  const line = document.getElementById(`step-${step}`), closed = line?.closest("details");
  if (closed) closed.open = true;
  line?.scrollIntoView({ block: "center" });
  line?.focus({ preventScroll: true });
}

/** The investigation in simple sentences. Each one is made from a real step, by the code or by the AI. */
export function Notebook({ lines, running }: { lines: NotebookLine[]; running: boolean }) {
  const [all, setAll] = useState(false);
  if (!lines.length) return null;
  // While it runs, the newest lines matter. Afterwards the story starts at the beginning.
  const seen = all ? lines : running ? lines.slice(-FIRST) : lines.slice(0, FIRST), ai = lines.filter((l) => l.by === "AI").length;
  return (
    <section className="panel notebook" aria-labelledby="notebook-title" aria-live={running ? "polite" : undefined}>
      <h2 id="notebook-title">The agent&apos;s notebook</h2>
      <p className="quiet">What it noticed, tested and decided, step by step. {ai ? `${ai} of ${lines.length} lines are from the AI. They never decide anything.` : "Every line is from the code. The AI added nothing."}</p>
      <ol>
        {seen.map((l, i) => (
          <li key={`${l.step_id}-${i}`} className={`${l.kind} ${l.by} ${i && seen[i - 1].kind === l.kind && seen[i - 1].by === l.by ? "same" : ""}`}>
            <span>{KINDS[l.kind]}</span>
            <p><b className="by">{l.by === "AI" ? "AI" : "Code"}:</b> {l.text}. <Tags ids={l.evidence_ids} /> <button className="link from" onClick={() => show(l.step_id)}>Step {l.step_id}</button></p>
          </li>
        ))}
      </ol>
      {lines.length > FIRST && <button aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show less" : `Show all ${lines.length} lines`}</button>}
    </section>
  );
}
