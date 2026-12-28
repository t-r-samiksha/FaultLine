// The page's own saved runs. The files in ../sample are exact reports about an invented test company, made by `python -m bench.samples`.
import type { Report } from "./types";

export const files: Record<string, () => Promise<Report>> = import.meta.glob<Report>("../sample/*.json", { import: "default" });
