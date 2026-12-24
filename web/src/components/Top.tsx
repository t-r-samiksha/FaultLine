export function Top({ isSaved }: { isSaved: boolean }) {
  return (
    <header className="top">
      <a className="brand" href="/" aria-label="FAULTLINE, all incidents">FAULTLINE</a>
      {isSaved && <span className="saved">Saved run</span>}
    </header>
  );
}
