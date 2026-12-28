# FAULTLINE web: Incidents and Investigation pages

The pages read the API and update from its real events. Nothing moves on a timer.

| Page | Shows |
| --- | --- |
| `/live` | The newest investigation. Changes to a new one by itself |
| `/` | All incidents, live |
| `/incidents/INC-0001` | One investigation, live until it is over |
| `/saved` | The saved reports in `sample/`, labelled "Saved run". Works without the API |

## Run it

Start the API first (`faultline start`). Then, from the project folder:

```
npm --prefix web install     (first time only)
npm --prefix web run dev
```

Then open http://localhost:5173/live.

Tests: `npm --prefix web test`. Type check and build of the demo's page: `npm --prefix web run build`.

The page that is installed with FAULTLINE is `faultline/page`, in Git, so a company needs no Node. After every change here, make it again with
`npm --prefix web run build:package` and commit it. It has no saved runs. `tests/test_package.py` fails if it is older than the source.

## Saved runs

The files in `sample/` are exact reports about Example Ferries, the invented company of our tests. Do not edit them. `python -m bench.samples` makes all of them again.

| Report | What happened | Verdict |
| --- | --- | --- |
| INC-0029 | Nothing | Normal |
| INC-0032 | A storm | A real delay, no change to blame |
| INC-0040 | A new kind of call that the SQL does not know | PROVEN |
| INC-0042 | Two harbours became one, and new SQL forgot the old names | PROVEN, both |
| INC-0045 | The arrivals of one harbour are lost, and nothing explains it | INSUFFICIENT_EVIDENCE |
| INC-0047 | A wrong clock setting | PROVEN |
| INC-0049 | The same as INC-0042, but the two harbours had different limits | PROVEN, with a range |

## How the live page works

- `src/data.ts` is the only file that loads data. It sends only GET requests, so it needs no token.
- `src/live.ts` keeps every step once, by its number. If the connection drops, the page says "Connection lost" and
  reconnects. The API then repeats the steps that were missed.
- The proof grid fills from real `replay_run` steps. The verdict comes only from the report.
- `e2e/tadam_story.py` plays the whole story with Tadam in a real browser. Its first lines say how to run it.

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
