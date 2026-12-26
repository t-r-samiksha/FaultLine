# Live demo, about five minutes

Everything is done in the browser, on two websites: the company (`http://127.0.0.1:8010`) and FAULTLINE (`http://127.0.0.1:8000/live`).

## Before you go on stage

1. `docker compose up --build -d` and wait until both websites open. Do this on good internet: the first build downloads images.
2. On **Demo controls**, press both team buttons once and let FAULTLINE reach Proven. This warms everything up.
3. Press **Back to healthy**. FAULTLINE shows a new, normal run ("No incident").
4. Put two browser windows side by side, zoom 125%: the company's Dashboard and FAULTLINE's Follow live.

## The demo

| Time | Do | Say |
| --- | --- | --- |
| 0:00 | Company: Track, open the first parcel to try | "This parcel was promised by 12:00 and arrived before. So it is on time." |
| 0:30 | Demo controls: **Merge two stations**, then the Dashboard | "One team joins two stations. The number stays the same." |
| 0:55 | Demo controls: **Tidy up the SQL**, then the Dashboard and the same parcel | "Another team removes a lookup that seems to do nothing. Now the number falls, and our parcel is called late. No job has failed." |
| 1:20 | FAULTLINE: the new incident opens by itself | "I did not ask it to look. It saw that a pipeline run ended." |
| 1:40 | Point at "Where it breaks" and the suspects | "It found the first step that goes wrong, and it lists every change." |
| 1:55 | The four boxes | "It runs the pipeline again in a safe copy, with each change undone. Either change alone is fine. Both together break it. That is proof." |
| 2:20 | Click an evidence tag, then show Impact | "Every sentence links to the exact query. These parcels were on time but marked late." Read the number from the page |
| 2:40 | "AI assistant: suggestions, not proof" | "The AI can choose what to check next. It never decides the verdict. One note orders it to blame another change. That is reported, and not followed." |
| 3:00 | **Draft and review a fix**, then **Draft and test fixes** | "One fix passes. The other makes the number look good but hides parcels that really were late, so it is rejected." |
| 3:30 | Type your name, approve it and download the patch. Company: Pipeline, **Deploy and run** | "A person decides, and the company applies it. FAULTLINE cannot." |
| 4:00 | The Dashboard, the parcel, then FAULTLINE: "Recovered" | "The number is right again, and FAULTLINE saw that by itself." |
| 4:20 | Back to healthy, then let someone press **Surprise me** | "This page keeps the answer, and FAULTLINE cannot read it. Let us see what it says." Then press Show the answer |
| 5:00 | End on the verdict | "The AI suggests, our code proves, and a human decides." |

**The other questions:** *What if the parcels really are late?* Press **Storm at a hub**. *When does the AI help?* Press **Merge that nobody logged**, and show "What we checked next".

**Extra, if you have a minute more:** open **Connect** and show the list of connectors with how each was tested. Start it with `docker compose --env-file connectors.env up --build -d` before you go on stage, because it needs about 3.5 GB of images. Then `docker compose --env-file connectors.env run --rm platform break scanners_and_sql` breaks the number with one change in MongoDB and one in PostgreSQL.

**No system to connect?** Open files, choose `complete.zip`, and it is Proven from files alone. `messy` shows the honest "Not enough evidence".

## If something fails

| Problem | Do this |
| --- | --- |
| The page says "Connection lost" | Wait. It reconnects by itself. If not: `docker compose restart faultline` |
| Docker does not start | Open `docs/media/demo.mp4` |
| No internet | Nothing changes, except that a fixed order chooses the checks and the summary comes from a template |
| A button is grey | Another problem is in place. Press Back to healthy first |
| It takes too long | Open "Saved runs" in the menu and explain the finished report |
| The company's website does not open | The same faults work in a terminal: `docker compose run --rm platform break station_merge`, and `setup` to go back |
