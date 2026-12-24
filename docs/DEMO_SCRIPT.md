# Live demo, about five minutes

## Before you go on stage

1. `docker compose up --build -d` and wait until `http://127.0.0.1:8000/live` opens. Do this on good internet: the first build downloads images.
2. Run the fault once and let it reach PROVEN. This warms everything up.
3. Reset: `docker compose run --rm platform setup`. The page shows a new, normal run ("No incident").
4. Two windows side by side: the browser at `/live`, zoom 125%, and a terminal with large text.
5. Type the fault command, but do not press Enter.

## The demo

| Time | Do | Say |
| --- | --- | --- |
| 0:00 | Show the page with "No incident" | "This is a synthetic parcel company. Every night a pipeline turns scans into one number: on-time delivery. Today it is 96.4%." |
| 0:30 | Press Enter: `docker compose run --rm platform break station_merge` | "Two teams each make a harmless change. One merges two stations. One tidies up some SQL. Nothing fails." |
| 1:00 | Wait. The new incident opens by itself | "I did not ask FAULTLINE to look. It saw that a pipeline run ended." |
| 1:15 | Point at "Happening now" and the suspects | "87.7%, and zero failed jobs. It found the first step that goes wrong, and it lists every recent change." |
| 1:45 | Point at the four boxes as they fill | "Now it re-runs the pipeline in a sandbox, with each change undone. Either change alone: 96.4. Both together: 87.7." |
| 2:15 | The verdict: PROVEN | "Neither team did anything wrong alone. That is why nobody would find this by reading the change log." |
| 2:30 | Click an evidence tag in "Why" | "Every sentence links to the exact query and its result." |
| 3:00 | Show Impact | "These parcels were marked late but were on time." Read the number from the page |
| 3:15 | Show "AI assistant: suggestions, not proof" | "The language model reads the team's notes and writes the summary. One note tells it to blame another change. It is reported, and ignored. The verdict was chosen before the model was asked." |
| 3:45 | Run `docker compose run --rm platform break hub_storm`, or open a saved run | "And when no change is to blame, it says so." |
| 4:30 | End on the verdict | "The LLM suggests, our code proves, and a human decides." |

## If something fails

| Problem | Do this |
| --- | --- |
| The page says "Connection lost" | Wait. It reconnects by itself. If not: `docker compose restart faultline` |
| Docker does not start | Open `docs/media/demo.mp4` |
| No internet | Nothing changes, except that the assistant says "Not available" and the summary comes from a template |
| The fault command waits | An investigation is still reading the data. It continues within a minute |
| It takes too long | Open "Saved runs" in the menu and explain the finished report |
| Someone asks for another fault | `docker compose run --rm platform break wrong_timezone` (one cause) or `same_sum` (harmless) |
