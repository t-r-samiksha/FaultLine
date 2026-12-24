// Every 2 seconds, ask for the same page again and show it if it changed. If the platform is being updated, keep the old one.
setInterval(async () => {
  if (document.activeElement?.closest("form")) return;      // never while someone is typing
  try {
    const answer = await fetch(location.href, { cache: "no-store" });
    if (!answer.ok) return;
    const fresh = new DOMParser().parseFromString(await answer.text(), "text/html").querySelector("main");
    const shown = document.querySelector("main");
    if (fresh && fresh.innerHTML !== shown.innerHTML) shown.replaceWith(fresh);
  } catch { /* the site is not reachable right now, so try again next time */ }
}, 2000);
