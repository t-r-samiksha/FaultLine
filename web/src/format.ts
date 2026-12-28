// Small helpers that turn report values into readable words. They never invent a value.
import type { Detection, ReplayRun, Suspect, VerdictType } from "./types";

export const NOT_AVAILABLE = "not available";

/** A number and what kind it is. Reports from before the kinds only have the name of the metric. */
export type Named = Pick<Detection, "metric" | "measure">;

/** 87.7 becomes "87.7%", and 1800000 becomes "1,800,000 EUR", as the connector says it. */
export function metricValue(value: number | null | undefined, { metric, measure }: Named): string {
  if (value === null || value === undefined) return NOT_AVAILABLE;
  if (!measure || measure.kind === "percent") return metric.endsWith("_pct") ? `${value}%` : String(value);
  if (measure.kind === "rate") return String(value);
  return value.toLocaleString("en-US", { maximumFractionDigits: measure.digits }) + (measure.unit ? ` ${measure.unit}` : "");
}

/** "same_day_pct" becomes "Same day". */
export function metricName(metric: string): string {
  const words = metric.replace(/_pct$/, "").replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function dayText(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  });
}

export function timeText(time: string): string {
  const text = new Date(time).toLocaleString("en-GB", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  });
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
  return { cause: "Cause", cleared: "Cleared", dropped: "Dropped", open: "Open" }[suspect.status];
}

/** The run where exactly these changes were in place, if there was one. */
export function runWith(changes: string[], runs: ReplayRun[], harmless: string[] = []): ReplayRun | undefined {
  const same = (on: string[]) => on.length === changes.length && changes.every((c) => on.includes(c));
  // A run that also has old harmless changes in place counts too, if there is no run without them.
  return runs.find((r) => same(r.changes_on)) ?? runs.find((r) => same(r.changes_on.filter((c) => !harmless.includes(c))));
}

/** The words and the look of a verdict. A normal number has no verdict. */
export function verdictWords(verdict: VerdictType | null | undefined, status?: string): { text: string; look: string } {
  if (verdict) return { text: VERDICT_WORDS[verdict], look: verdict === "PROVEN" ? "proven" : "weak" };
  if (status === "normal") return { text: "No incident", look: "normal" };
  return { text: "Verdict not available", look: "weak" };
}

/** What became of the fix, for the list and the incident. */
export const FIX_WORDS: Record<string, string> = {
  no_fix: "No fix passed", awaiting_approval: "Waiting for your decision", approved: "Approved, not applied yet", rejected: "Rejected",
  sent_back: "Sent back", verifying: "Checking the platform", resolved: "Recovered", not_recovered: "Not recovered",
};

/** "173", or "216 to 222" when the comparisons do not agree. */
export function range(counts: number[]): string {
  const low = Math.min(...counts), high = Math.max(...counts);
  return low === high ? String(low) : `${low} to ${high}`;
}
