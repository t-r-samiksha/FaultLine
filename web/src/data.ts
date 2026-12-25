// The only file that loads data. Live data comes from the API, and only with GET requests: no token is needed or held here.
// The saved runs in ../sample are exact copies of real reports, and are always labelled "Saved run".
import type { IncidentRow, Report, TraceStep } from "./types";

// In development the page has its own server. Otherwise the API itself serves the page.
export const API = import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? "http://127.0.0.1:8000/api/v1" : "/api/v1");

export interface Loaded {
  report: Report;
  isSaved: boolean; // true shows the "Saved run" label
}

export class NotFound extends Error {}

const files = import.meta.glob<Report>("../sample/*.json", { import: "default" });

export async function loadInvestigation(id: string): Promise<Loaded> {
  const load = files[`../sample/${id}.json`];
  if (!load) throw new NotFound(id);
  return { report: withCompanyName(await load()), isSaved: true };
}

/** These runs were saved before a report held the company's name. Their evidence has the ID of the connector instead. */
function withCompanyName(report: Report): Report {
  const evidence = report.evidence.map((e) => ({ ...e, source: e.source.replace(/^mini_fedex /, "Demo Parcel Network ") }));
  return { ...report, platform_title: report.platform_title ?? "Demo Parcel Network", evidence };
}

/** Newest first. */
export async function listIncidents(): Promise<{ rows: IncidentRow[]; isSaved: boolean }> {
  const reports = await Promise.all(Object.values(files).map((load) => load()));
  reports.sort((a, b) => b.incident_id.localeCompare(a.incident_id));
  return { rows: reports.map(toRow), isSaved: true };
}

function toRow(report: Report): IncidentRow {
  const causes = report.verdict?.cause_ids ?? [];
  const d = report.detection;
  return {
    incident_id: report.incident_id,
    status: "verdict_ready",
    metric: d?.metric ?? null, day: d?.day ?? null, result: d?.status ?? null,
    actual: d?.actual ?? null, expected: d?.expected ?? null, severity: d?.severity ?? null,
    also_wrong: (report.watched ?? []).filter((w) => w.status === "incident"),
    verdict: report.verdict?.verdict ?? null,
    finding: report.verdict?.finding ?? null,
    causes: (report.suspects ?? []).filter((s) => causes.includes(s.suspect_id)).map((s) => s.summary),
  };
}

export async function get<T>(path: string): Promise<T> {
  const answer = await fetch(API + path, { cache: "no-store" });
  if (answer.status === 404) throw new NotFound(path);
  if (!answer.ok) throw new Error(`The API answered ${answer.status}`);
  return answer.json();
}

export const readReport = (id: string) => get<Report>(`/incidents/${encodeURIComponent(id)}`);
export const readIncidents = async () => (await get<{ items: IncidentRow[] }>("/incidents?limit=50")).items;

const STEP_EVENTS = ["state", "tool_call", "replay", "rule", "verdict", "llm_call"];
const RETRY_MS = 1000;
type Source = Pick<EventSource, "readyState" | "close" | "addEventListener"> & { onopen: unknown; onerror: unknown };

/** Follow one event stream and reconnect until stopped. The caller gets every event, and hears when the line drops. */
export function follow(path: string, names: string[], onEvent: (name: string, data: unknown) => void,
  onLine: (connected: boolean) => void, connect: (url: string) => Source = (url) => new EventSource(url)): () => void {
  let source: Source, timer: ReturnType<typeof setTimeout> | undefined;
  const open = () => {
    source = connect(API + path);
    source.onopen = () => onLine(true);
    source.onerror = () => {
      onLine(false);
      // The browser reconnects by itself after a break. It gives up (2) when the server answered with an error.
      if (source.readyState === 2) timer = setTimeout(open, RETRY_MS);
    };
    for (const name of names) source.addEventListener(name, (e) => onEvent(name, JSON.parse((e as MessageEvent).data)));
  };
  open();
  return () => { clearTimeout(timer); source.close(); };
}

export const followSteps = (id: string, onStep: (step: TraceStep) => void, onEnd: () => void, onLine: (ok: boolean) => void) =>
  follow(`/incidents/${encodeURIComponent(id)}/events`, [...STEP_EVENTS, "end"],
    (name, data) => (name === "end" ? onEnd() : onStep(data as TraceStep)), onLine);

export const followList = (onChange: () => void, onLine: (ok: boolean) => void) =>
  follow("/events", ["incidents"], onChange, onLine);
