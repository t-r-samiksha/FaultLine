// Follow one investigation. The steps come from the event stream and the rest from the saved report, so nothing is made up.
import { useEffect, useState } from "react";
import { followList, followSteps, NotFound, readIncidents, readReport } from "./data";
import type { IncidentRow, ReplayRun, Report, TraceStep } from "./types";

const OVER = ["verdict_ready", "closed_false_alarm", "closed_report_only", "failed"];
export const isOver = (status?: string) => status !== undefined && OVER.includes(status);

/** Every step once, in order. The saved copy wins, because it also links to the evidence. */
export function mergeSteps(streamed: TraceStep[], saved: TraceStep[]): TraceStep[] {
  const steps = new Map(streamed.map((s) => [s.step_id, s]));
  for (const s of saved) steps.set(s.step_id, s);
  return [...steps.values()].sort((a, b) => a.step_id - b.step_id);
}

/** Replay runs as they finish. The report lists them only when replay is over. */
export function runsFrom(steps: TraceStep[]): ReplayRun[] {
  return steps.filter((s) => s.name === "replay_run").map((s) => {
    const d = s.detail as { run_id: string; purpose: string; changes_on: string[]; value: number | null; is_bad: boolean | null; step?: string; error?: string | null };
    return {
      run_id: d.run_id, purpose: d.purpose, changes_on: d.changes_on, metric_value: d.value, is_bad: d.is_bad, failed_step: d.step, error: d.error,
      duration_ms: s.duration_ms ?? 0, evidence_id: s.saved_as?.[0] ?? null,
    };
  });
}

/** The report as it stands now: the saved parts, plus the steps that are newer than the file. */
export function combine(report: Report, streamed: TraceStep[]): Report {
  const items = mergeSteps(streamed, report.trace?.items ?? []);
  const count = (test: (s: TraceStep) => boolean) => items.filter(test).length;
  const runs = runsFrom(items);
  return {
    ...report,
    replay: report.replay ?? (runs.length ? { ran: true, runs } : null),
    trace: {
      items,
      totals: {
        tokens_in: 0, tokens_out: 0, ...report.trace?.totals,
        tool_calls: count((s) => s.kind === "tool_call"), replay_runs: runs.length, llm_calls: count((s) => s.kind === "llm_call"),
      },
    },
  };
}

/** Run a read now, or once more when the one in progress ends, however many events ask for it. */
export function oneAtATime(read: () => Promise<void>): () => void {
  let busy = false, again = false;
  const go = async () => {
    if (busy) { again = true; return; }
    busy = true;
    await read();
    busy = false;
    if (again) { again = false; void go(); }
  };
  return () => void go();
}

export interface LiveState { report: Report | null; missing: boolean; connected: boolean }

export function useInvestigation(id: string): LiveState {
  const [report, setReport] = useState<Report | null>(null);
  const [steps, setSteps] = useState<TraceStep[]>([]);
  const [missing, setMissing] = useState(false);
  const [connected, setConnected] = useState(true);

  useEffect(() => {
    let current = true;
    setReport(null); setSteps([]); setMissing(false); setConnected(true);
    const read = oneAtATime(async () => {
      try {
        const found = await readReport(id);
        if (!current) return;
        setReport(found);
        if (isOver(found.status)) setSteps([]);     // the file is complete, so nothing streamed is needed any more
      } catch (error) {
        if (!current) return;
        if (error instanceof NotFound) { setMissing(true); stop(); } else setConnected(false);
      }
    });
    const stop = followSteps(id,
      (step) => { setSteps((known) => mergeSteps([...known, step], [])); read(); },
      () => { stop(); setConnected(true); read(); },
      (ok) => { setConnected(ok); if (ok) read(); });
    read();
    return () => { current = false; stop(); };
  }, [id]);

  return { report: report && combine(report, steps), missing, connected };
}

export function useIncidents(): { rows: IncidentRow[] | null; connected: boolean } {
  const [rows, setRows] = useState<IncidentRow[] | null>(null);
  const [connected, setConnected] = useState(true);
  useEffect(() => {
    let current = true;
    const read = oneAtATime(() => readIncidents().then(
      (found) => { if (current) setRows(found); }, () => { if (current) setConnected(false); }));
    const stop = followList(read, (ok) => { setConnected(ok); if (ok) read(); });
    return () => { current = false; stop(); };
  }, []);
  return { rows, connected };
}
