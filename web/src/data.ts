// The only file that loads data. To use the real API, change this file and nothing else:
// call the endpoints in section 14 of the design, combine them into one Report, and set isSample to false.
import type { Report } from "./types";

export const DEFAULT_ID = "INC-0014";

export interface Loaded {
  report: Report;
  isSample: boolean; // true shows the "Sample data" label
}

export class NotFound extends Error {}

const files = import.meta.glob<Report>("../sample/*.json", { import: "default" });

export async function loadInvestigation(id: string): Promise<Loaded> {
  const load = files[`../sample/${id}.json`];
  if (!load) throw new NotFound(id);
  return { report: await load(), isSample: true };
}
