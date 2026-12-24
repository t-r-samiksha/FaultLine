// The only file that loads data. To use the real API, change this file and nothing else:
// call the endpoints in section 14 of the design, combine them into these shapes, and set isSaved to false.
import type { IncidentRow, Report } from "./types";

export interface Loaded {
  report: Report;
  isSaved: boolean; // true shows the "Saved run" label
}

export class NotFound extends Error {}

const files = import.meta.glob<Report>("../sample/*.json", { import: "default" });

export async function loadInvestigation(id: string): Promise<Loaded> {
  const load = files[`../sample/${id}.json`];
  if (!load) throw new NotFound(id);
  return { report: await load(), isSaved: true };
}

/** Newest first. */
export async function listIncidents(): Promise<{ rows: IncidentRow[]; isSaved: boolean }> {
  const reports = await Promise.all(Object.values(files).map((load) => load()));
  reports.sort((a, b) => b.incident_id.localeCompare(a.incident_id));
  return { rows: reports.map(toRow), isSaved: true };
}

function toRow(report: Report): IncidentRow {
  const causes = report.verdict?.cause_ids ?? [];
  return {
    incident_id: report.incident_id,
    detection: report.detection,
    also_wrong: (report.watched ?? []).filter((w) => w.status === "incident"),
    verdict: report.verdict?.verdict ?? null,
    finding: report.verdict?.finding ?? null,
    causes: (report.suspects ?? []).filter((s) => causes.includes(s.suspect_id)).map((s) => s.summary),
  };
}
