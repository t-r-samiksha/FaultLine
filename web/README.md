# FAULTLINE web: Incidents and Investigation pages

Shows the saved reports in `sample/`. They are labelled "Saved run" until the pages are connected to the API.

## Run it

From the project folder:

```
npm --prefix web install     (first time only)
npm --prefix web run dev
```

Then open http://localhost:5173/ and choose an incident.

Tests: `npm --prefix web test`. Type check and build: `npm --prefix web run build`.

## Saved runs

The files in `sample/` are exact copies from `runs/`. Do not edit them.
To replace one, delete the old file, copy the new one in, and update the IDs at the top of `src/page.test.tsx`.

| Report | Scenario |
| --- | --- |
| INC-0029 | healthy |
| INC-0032 | hub_storm |
| INC-0040 | new_scan_code |
| INC-0042 | station_merge |
| INC-0045 | secret_c, insufficient evidence |
| INC-0047 | secret_a |
| INC-0049 | secret_b |

INC-0032, INC-0040, INC-0042 and INC-0045 were saved before the severity fix and need a new run.

## Switch to the real API

Change `src/data.ts` only. Call the section 14 endpoints, combine them into the shapes in `src/types.ts`,
and return `isSaved: false`. Live progress is not built yet.

## Libraries

| Library | Version | Licence | Used for |
| --- | --- | --- | --- |
| react, react-dom | 19.3.1 | MIT | The page |
| recharts | 3.11.3 | MIT | The chart |
| vite | 8.4.6 | MIT | Development server and build |
| @vitejs/plugin-react | 6.4.0 | MIT | React support in Vite |
| typescript | 7.1.2 | Apache-2.0 | Type checking |
| vitest | 5.1.2 | MIT | Tests |
| @types/react, @types/react-dom, @types/node | 19.3.4, 19.3.0, 26.6.12 | MIT | Types |
