/** Says where the data comes from: a saved run, the live API, or a live API that cannot be reached right now. */
export function Top({ isSaved, connected = true }: { isSaved: boolean; connected?: boolean }) {
  return (
    <header className="top">
      <a className="brand" href="/" aria-label="FAULTLINE, all incidents">FAULTLINE</a>
      <nav aria-label="Pages"><a href="/live">Follow live</a><a href="/">Incidents</a><a href="/saved">Saved runs</a><a href="/connect">Connect</a></nav>
      {isSaved ? <span className="saved">Saved run</span>
        : <span className={connected ? "live" : "live lost"} role="status">{connected ? "Live" : "Connection lost. Reconnecting"}</span>}
    </header>
  );
}
