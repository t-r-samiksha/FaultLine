# Live demo, about five minutes

Everything is done in the browser, on two websites: the company Tadam (`http://127.0.0.1:8030`) and FAULTLINE (`http://127.0.0.1:8000/live`). Tadam is a project of its own and knows nothing about FAULTLINE.

## Before you go on stage

1. `docker compose down -v`, then `docker compose up --build -d`. Wait until both websites open. Do this on good internet: the first build downloads images. `down -v` deletes the demo data and FAULTLINE's reports.
2. Log in on `http://127.0.0.1:8030/staff/login` as Meera: `meera@tadam.example`, password `local-demo-meera`.
3. **Close the day.** Wait until it is published. FAULTLINE says that the number is normal.
4. **Stations**, **Merge two stations**: Guindy and Velachery, name `Guindy Velachery`, code `GVY`. Then **Close the day** once more. FAULTLINE says "normal" again. This is "yesterday".
5. In a private window, log in as Arun: `arun@tadam.example`, password `local-demo-arun`.
6. Put Tadam and FAULTLINE side by side, zoom 125%.

## The demo

| Time | Do | Say |
| --- | --- | --- |
| 0:00 | Tadam's home page: track `TDM000073177` | "This parcel was promised by 2 in the afternoon. It came on time." |
| 0:25 | Arun: **Changes**, point at the merge | "Yesterday one team joined two stations. The number stayed the same." |
| 0:45 | Arun: **Pipeline**, **Parcel promises**, **Open draft**, **Check**, **Deploy**, then **Run now** | "Today an engineer makes a query simpler. The check is green, and every step finishes." |
| 1:15 | Arun: **Dashboard**. Then load the parcel again | "The number falls. No job failed. The same parcel is now called late." |
| 1:35 | FAULTLINE: the new incident is there already | "I did not ask it to look. It saw that a pipeline run ended." |
| 1:50 | The proof | "It ran the pipeline again in a safe copy, with each change undone. Either change alone is fine. Both together break it. That is proof." |
| 2:15 | **Try it**: turn one change off, then on again | "You can try it yourself. Each answer is a real run." |
| 2:35 | An evidence tag, then the impact | "Every sentence links to the exact query. These parcels were on time but are called late." Read the numbers from the page |
| 2:55 | The notebook | "The AI had a first suspicion, and our code tested it. The AI never decides the verdict." |
| 3:15 | **Draft and review a fix**, then **Draft and test fixes** | "One fix repairs every parcel. Another makes the number look good but leaves parcels wrong, so it is rejected." |
| 3:45 | Type your name and approve. Copy the SQL | "A person decides. FAULTLINE cannot change anything at Tadam." |
| 4:00 | Arun: **Pipeline**, **Parcel promises**, deploy the approved SQL, then **Run now** | "The company applies it, on its own page." |
| 4:25 | FAULTLINE: "Recovered". Load the parcel again | "The number is right again, and FAULTLINE saw that by itself." |
| 4:45 | End on the verdict | "The AI suggests, our code proves, and a human decides." |

**No system to connect?** Open files, choose `complete.zip`, and it is Proven from files alone. `messy` shows the honest "Not enough evidence".

**How was it connected?** `docker compose exec faultline faultline check` shows what FAULTLINE can read. The connector is one file, in Tadam's own repository.

## If something fails

| Problem | Do this |
| --- | --- |
| The page says "Connection lost" | Wait. It reconnects by itself. If not: `docker compose restart faultline` |
| Docker does not start | Open the pictures in `web/screenshots/` |
| No internet | Nothing changes, except that a fixed order chooses the checks and the summary comes from a template |
| It takes too long | Open "Saved runs" in the menu and explain the finished report |
| Something else is wrong with Tadam | `docker compose down -v`, `docker compose up -d`, and prepare "yesterday" again. It takes about two minutes |
