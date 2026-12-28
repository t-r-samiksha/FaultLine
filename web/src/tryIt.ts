// "Try it": the choices of a person, and what the sandbox gave for them. The report itself never changes.
import { get } from "./data";
import type { Detection, Example, Names, Report, Switch, Tried, TryOverview } from "./types";
import { post } from "./decide";

const at = (id: string) => `/incidents/${encodeURIComponent(id)}/try`;
export const readTry = (id: string) => get<TryOverview>(at(id));
const viewer = Math.random().toString(36).slice(2);
export const runTry = (id: string, on: string[]) => post<Tried & { replaced: boolean }>(at(id), { on, viewer });

/** Why this change cannot be switched now. A state that never existed is never offered. */
export function whyNot(change: Switch, all: Switch[], on: string[]): string | null {
  const name = (id: string) => all.find((s) => s.suspect_id === id)?.summary ?? id;
  if (on.includes(change.suspect_id)) return change.carries && on.includes(change.carries) ? `“${name(change.carries)}” was built on this change. Turn that one off first` : null;
  return change.built_on && all.some((s) => s.suspect_id === change.built_on) && !on.includes(change.built_on) ? `This was built on “${name(change.built_on)}”. Turn that one on first` : null;
}

/** Asks one after another. While one is running, only the newest wish is kept. */
export function newestOnly<Wish, Result>(run: (wish: Wish) => Promise<Result>, done: (result: Result | null, error: string | null, last: boolean) => void) {
  let busy = false, next: { wish: Wish } | null = null;
  const start = async (wish: Wish) => {
    busy = true;
    let result: Result | null = null, error: string | null = null;
    try { result = await run(wish); } catch (problem) { error = (problem as Error).message; }
    busy = false;
    const waiting = next;
    next = null;
    if (waiting) return void start(waiting.wish);      // an older answer is not shown
    done(result, error, true);
  };
  return (wish: Wish) => { if (busy) next = { wish }; else void start(wish); };
}

/** The report as it would look with this result, only for the drawing of the layers. */
export function reportWith(report: Report, tried: Pick<Tried, "value" | "is_bad" | "wrong" | "broken_step" | "stopped_step">): Report {
  const d = report.detection as Detection, wrong = tried.is_bad !== false || !!tried.wrong;
  return {
    ...report,
    detection: { ...d, actual: tried.value, shown: null, change: tried.value === null || d.expected === null ? null : tried.value - d.expected, status: wrong ? "incident" : "normal",
      stopped_step: tried.stopped_step, job_error: null } as Detection,
    location: report.location && { ...report.location, first_bad_step: wrong ? tried.broken_step ?? (tried.is_bad ? report.location.first_bad_step : null) : null },
    verdict: null,
  };
}

const word = (result: string, names?: Names | null) => (result === "missing" ? "not counted" : result === "good" ? names?.good ?? "right" : names?.bad ?? "wrong");
/** One record in plain words. It has no ID, because the copy never held the real one. */
export function exampleText(e: Example, names: Names | null | undefined, then: string): string {
  const value = (v?: string | null) => (v && e.today_value !== e.now_value ? ` with ${v}` : "");
  const now = `${word(e.now, names)}${value(e.now_value)}`, today = `${word(e.today, names)}${value(e.today_value)}`;
  return `One of the ${names?.records ?? "records"}${e.priority ? ` (${e.priority})` : ""} is ${today} today, and ${now === today ? `still ${now}` : now} ${then}.`;
}
