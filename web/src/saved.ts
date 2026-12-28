// The demo's saved runs. The files in ../sample are exact copies of real reports about our demo company.
import company from "../sample/company/names.json";
import type { Report } from "./types";

export const files: Record<string, () => Promise<Report>> = import.meta.glob<Report>("../sample/*.json", { import: "default" });

/** These runs were saved before a report held the company's name. Their evidence has the ID of the connector instead. */
export function withCompanyName(report: Report): Report {
  const evidence = report.evidence.map((e) => ({ ...e, source: e.source.startsWith(`${company.id} `) ? company.title + e.source.slice(company.id.length) : e.source }));
  return { ...report, platform_title: report.platform_title ?? company.title, evidence };
}
