// Used instead of saved.ts in the installed page: a company sees only its own incidents.
import type { Report } from "./types";

export const files: Record<string, () => Promise<Report>> = {};
export const withCompanyName = (report: Report): Report => report;
