import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import "./style.css";
import { get } from "./api";
import { Compare, Overview, Packs, PackView, Results, Runs, SampleView } from "./views";

function useRoute(): string[] {
  const parse = () => location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    let view = parse()[0];
    const on = () => {
      const next = parse();
      setRoute(next);
      if (next[0] !== view) window.scrollTo(0, 0); // a new page starts at the top; a new filter on the same page does not
      view = next[0];
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

function stored(key: string, fallback: string): [string, (v: string) => void] {
  const [value, setValue] = useState(() => localStorage.getItem(key) ?? fallback);
  return [value, (v: string) => {
    localStorage.setItem(key, v);
    setValue(v);
  }];
}

function App() {
  const route = useRoute();
  const [reference, setReference] = stored("lae.reference", "");
  const [spectrum, setSpectrum] = stored("lae.spectrum", "");
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const prefs = { reference, spectrum: spectrum === "1", setReference };
  const [view, ...args] = route;

  const reindex = async () => {
    setBusy(true);
    try {
      await get("reindex");
      setTick(tick + 1);
    } finally {
      setBusy(false);
    }
  };

  let page;
  // refresh re-reads the logs and reloads the data in place (refresh={tick}); pages are not re-created, nothing jumps
  if (view === "runs") page = <Runs refresh={tick} />;
  else if (view === "compare") page = <Compare a={args[0]} b={args[1]} />;
  else if (view === "results") page = <Results model={args[0]} pack={args[1]} run={args[2]} />;
  else if (view === "sample") page = <SampleView log={args[0]} task={args[1]} epoch={args[2] ?? "1"} />;
  else if (view === "packs" && args[0]) page = <PackView name={args[0]} />;
  else if (view === "packs") page = <Packs />;
  else if (view === "details") page = <Overview refresh={tick} prefs={prefs} tab="details" pack={args[0]} />;
  else if (view === "best") page = <Overview refresh={tick} prefs={prefs} tab="best" pack={args[0]} />;
  else page = <Overview refresh={tick} prefs={prefs} />;

  return (
    <div class={spectrum === "1" ? "spectrum" : ""}>
      <header>
        <a class="brand" href="#/">
          <img src="./logo.png" alt="" width="24" height="24" />
          local-verdict
        </a>
        <nav>
          <a href="#/" class={!view || view === "details" || view === "best" ? "on" : ""}>verdicts</a>
          <a href="#/runs" class={view === "runs" || view === "compare" ? "on" : ""}>runs</a>
          <a href="#/packs" class={view === "packs" ? "on" : ""}>packs</a>
        </nav>
        <span class="spacer" />
        <label class="inline small">
          <input type="checkbox" checked={spectrum === "1"} onChange={() => setSpectrum(spectrum === "1" ? "" : "1")} /> ZX reports
        </label>
        <button onClick={reindex} disabled={busy}>{busy ? "reading logs…" : "refresh"}</button>
      </header>
      <main>{page}</main>
      <footer class="muted small">
        Local only (127.0.0.1). Settings (reference model, ZX reports, best-set options) are remembered in this browser only.
      </footer>
    </div>
  );
}

render(<App />, document.getElementById("app")!);
