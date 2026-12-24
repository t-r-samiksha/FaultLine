# FAULTLINE web: Investigation page

Shows one saved report from `sample/`. It is labelled "Sample data" until it is connected to the API.

## Run it

From the project folder:

```
npm --prefix web install     (first time only)
npm --prefix web run dev
```

Then open one of these:

- http://localhost:5173/incidents/INC-0014 : proven, two causes together
- http://localhost:5173/incidents/INC-0009 : no known change caused it
- http://localhost:5173/incidents/INC-0006 : the number is normal

Tests: `npm --prefix web test`. Type check and build: `npm --prefix web run build`.

## Switch to the real API

Change `src/data.ts` only. Call the section 14 endpoints, combine them into the `Report` shape in `src/types.ts`,
and return `isSample: false`. Live progress is not built yet.

## Samples

The files in `sample/` are exact copies from `runs/`. Do not edit them.
There is no real insufficient-evidence run yet, so that state is checked with invented data inside `src/page.test.tsx`.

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
