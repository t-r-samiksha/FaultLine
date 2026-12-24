// The shape of one saved report. It mirrors faultline/formats.py.
// Fields marked "?" were added to the engine later, so older reports do not have them.

export interface Evidence {
  evidence_id: string;
  source: string;
  request: string;
  result: unknown;
  result_sha256: string;
  retrieved_at: string;
}

export interface Suspect {
  suspect_id: string;
  change_ref: string;
  summary: string;
  layer: string;
  target: string;
  effective_at: string;
  replayable: boolean;
  status: "open" | "dropped" | "cleared" | "cause";
  reason: string | null;
  evidence_ids: string[];
}

export interface Claim {
  text: string;
  evidence_ids: string[];
}

export interface Check {
  kind: string;
  suspect_id: string | null;
  result: "supports" | "contradicts" | "unknown";
  text: string;
  finding: string | null;
  evidence_ids: string[];
}

export type VerdictType = "PROVEN" | "SUPPORTED" | "NOT_CAUSED_BY_KNOWN_CHANGE" | "INSUFFICIENT_EVIDENCE";

export interface Verdict {
  verdict: VerdictType;
  finding: string | null;
  cause_ids: string[];
  causal_chain: Claim[];
  missing: string[];
}

export interface Detection {
  status: "incident" | "normal" | "uncertain";
  metric: string;
  day: string;
  actual: number | null;
  expected: number | null;
  severity: string | null;
  evidence_ids: string[];
}

export interface Step {
  name: string;
  ok: boolean | null;
  finding: string | null;
  notes: string[];
  evidence_ids: string[];
}

export interface SharedValue {
  field: string;
  value: string;
  records: number;
  bad: number;
  explains_pct: number;
  evidence_ids: string[];
}

export interface Location {
  first_bad_step: string | null;
  steps: Step[];
  shared_by_affected: SharedValue[];
  priority_bad: number | null;
  missing: string[];
}

export interface ReplayRun {
  run_id: string;
  purpose: string;
  changes_on: string[];
  metric_value: number | null;
  is_bad: boolean | null;
  duration_ms: number;
  evidence_id: string;
}

export interface Replay {
  ran: boolean;
  runs: ReplayRun[];
}

export interface Report {
  incident_id: string;
  complete: boolean;
  detection: Detection | null;
  watched?: Detection[];
  location: Location | null;
  suspects?: Suspect[];
  replay?: Replay | null;
  checks?: Check[];
  verdict?: Verdict | null;
  evidence: Evidence[];
}
