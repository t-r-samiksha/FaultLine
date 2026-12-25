// Ask for the same page again and show it if it changed: every second while work is running, otherwise every 3 seconds.
// Nobody loses what they are typing, or a text they have opened. Then only the progress is renewed.
async function look() {
  let wait = 3000;
  try {
    const answer = await fetch(location.href, { cache: "no-store" });
    const page = new DOMParser().parseFromString(await answer.text(), "text/html");
    const using = document.activeElement?.closest("form") || document.querySelector("details[open]") || document.querySelector("#patchfile")?.files.length;
    const running = page.querySelector(".work.busy");
    if (running) wait = 1000;
    // While the tables are rebuilt the page has no numbers, so the old ones stay and only the progress changes.
    swap(!answer.ok || (using && !running) ? "#work" : "main", page);
  } catch { /* the site is not reachable right now, so try again */ }
  setTimeout(look, wait);
}
function swap(part, page) {
  const fresh = page.querySelector(part), shown = document.querySelector(part);
  if (fresh && shown && fresh.innerHTML !== shown.innerHTML) shown.replaceWith(fresh);
}
setTimeout(look, document.querySelector(".work.busy") ? 700 : 3000);

// The patch file is sent as text.
document.addEventListener("change", async (event) => {
  if (event.target.id === "patchfile" && event.target.files.length) event.target.form.elements.patch.value = await event.target.files[0].text();
});
