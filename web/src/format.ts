// Small helpers that turn report values into readable words. They never invent a value.
import type { Detection, Names, ReplayRun, Report, Suspect, VerdictType } from "./types";

export const NOT_AVAILABLE = "not available";
/** The number itself, when the day has none. */
export const orNoNumber = (text: string) => (text === NOT_AVAILABLE ? "No number" : text);

/** A number and what kind it is. Reports from before the kinds only have the name of the metric. */
export type Named = Pick<Detection, "metric" | "measure">;

/** 87.7 becomes "87.7%", and 1800000 becomes "1,800,000 EUR", as the connector says it. */
export function metricValue(value: number | null | undefined, { metric, measure }: Named): string {
  if (value === null || value === undefined) return NOT_AVAILABLE;
  if (measure?.kind === "percent" || (!measure && metric.endsWith("_pct"))) return `${value.toFixed(1)}%`;
  if (!measure) return String(value);
  if (measure.kind === "rate") return value.toFixed(3);
  return value.toLocaleString("en-US", { minimumFractionDigits: measure.kind === "duration" || (measure.kind === "amount" && !Number.isInteger(value)) ? 2 : 0, maximumFractionDigits: measure.digits }) + (measure.unit ? ` ${measure.unit}` : "");
}

/** "same_day_pct" becomes "Same day". */
export function metricName(metric: string): string {
  const words = metric.replace(/_pct$/, "").replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** The connector's plain words for a step or a number. Without them, its technical name in a readable form. */
export function titleOf(name: string, names?: Names | null): string {
  const text = names?.titles[name];
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : metricName(name);
}

/** "1 of the batches", because only the word for several records is known. */
export const howMany = (count: number, records: string) => (count === 1 ? `1 of the ${records}` : `${count} ${records}`);

/** Ends with one full stop, also when the text brought its own. */
export const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);
export const sizeText = (bytes: number) => (bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`);

/** 12 January 2027 */
export function dayText(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", {
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  });
}

/** The step that stopped, when there is no new number. The same for every company, whatever its steps report. */
export function stoppedStep(d: Detection | null | undefined): string | null {
  return !d || d.actual !== null ? null : d.stopped_step ?? d.job_error?.job ?? null;
}

export function timeText(time: string): string {
  const text = new Date(time).toLocaleString("en-GB", {
    day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  }).replace(" at ", ", ");
  return `${text} UTC`;
}

export const VERDICT_WORDS: Record<VerdictType, string> = {
  PROVEN: "Proven",
  SUPPORTED: "Supported, not proven",
  NOT_CAUSED_BY_KNOWN_CHANGE: "No known change caused this",
  INSUFFICIENT_EVIDENCE: "Not enough evidence",
};

/** A suspect was tested only if replay ran both with it and without it. */
export function wasReplayed(suspect: Suspect, runs: ReplayRun[]): boolean {
  const on = (r: ReplayRun) => r.changes_on.concat(r.older_on ?? []).includes(suspect.suspect_id);
  return runs.some(on) && !runs.every(on);
}

export function suspectStatus(suspect: Suspect, runs: ReplayRun[]): string {
  if (suspect.status === "cleared" && !wasReplayed(suspect, runs)) return "Cleared, not tested";
  return { cause: "Cause", also_harm: "Also did harm", cleared: "Cleared", dropped: "Dropped", open: "Open" }[suspect.status];
}

/** The run where exactly these changes were in place, if there was one. */
export function runWith(changes: string[], runs: ReplayRun[], harmless: string[] = []): ReplayRun | undefined {
  const same = (on: string[]) => on.length === changes.length && changes.every((c) => on.includes(c));
  // A run that also has old harmless changes in place counts too, if there is no run without them.
  return runs.find((r) => same(r.changes_on)) ?? runs.find((r) => same(r.changes_on.filter((c) => !harmless.includes(c))));
}

/** A sentence of the report without codes: a change by its summary, a step by its plain name, a verdict in words. The codes stay in Details and in
 *  the evidence. Reports from before the plain names are shown word for word. */
export function inWords(text: string, report: Report): string {
  if (!report.names) return text;
  // A field can have an ordinary word as its name, such as "country". Only the names of steps and numbers are surely no ordinary words here.
  const codes = new Set([...(report.location?.steps ?? []).map((s) => s.name), ...[report.detection, ...(report.watched ?? [])].map((d) => d?.metric)]);
  const words = new Map<string, string>([...(report.suspects ?? []).map((s) => [s.suspect_id, `“${s.summary}”`] as const), ...Object.entries(VERDICT_WORDS).map(([k, v]) => [k, v.toLowerCase()] as const),
    ...Object.entries(report.names.titles).filter(([k]) => k.includes("_") || codes.has(k)).map(([k, v]) => [k, `“${v}”`] as const)]);
  for (const code of codes) if (code?.includes("_") && !words.has(code)) words.set(code, `“${titleOf(code)}”`);
  for (const s of report.suspects ?? []) {
    if (!s.change_ref) continue;
    text = text.replaceAll(`${s.change_ref} (${s.summary})`, s.suspect_id).replaceAll(`${s.change_ref}: ${s.summary}`, s.suspect_id);
    if (/\s/.test(s.change_ref)) text = text.replaceAll(s.change_ref, s.suspect_id);
    else if (/\d/.test(s.change_ref)) words.set(s.change_ref, `“${s.summary}”`);
  }
  for (const s of report.suspects ?? []) text = text.replaceAll(`${s.suspect_id} ${s.change_ref}, ${s.summary}`, s.suspect_id).replaceAll(`${s.suspect_id}: ${s.summary}`, s.suspect_id);
  return text.replace(/[A-Za-z_][\w-]*/g, (word) => words.get(word) ?? word);
}

/** The words and the look of a verdict. A normal number has no verdict. */
export function verdictWords(verdict: VerdictType | null | undefined, status?: string): { text: string; look: string } {
  if (verdict) return { text: VERDICT_WORDS[verdict], look: verdict === "PROVEN" ? "proven" : verdict === "NOT_CAUSED_BY_KNOWN_CHANGE" ? "real" : "weak" };
  if (status === "normal") return { text: "No incident", look: "normal" };
  return { text: "Verdict not available", look: "weak" };
}

/** What became of the fix, for the list and the incident. */
export const FIX_WORDS: Record<string, string> = {
  no_fix: "No fix passed", awaiting_approval: "Waiting for your decision", approved: "Approved, not applied yet", rejected: "Rejected",
  sent_back: "Sent back", verifying: "Checking the platform", resolved: "Recovered", partly: "The number is normal, but not every record is right", not_recovered: "Not recovered",
};

/** "173", or "216 to 222" when the comparisons do not agree. */
export function range(counts: number[]): string {
  const low = Math.min(...counts), high = Math.max(...counts);
  return low === high ? String(low) : `${low} to ${high}`;
}
