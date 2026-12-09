import type { ComponentChildren } from "preact";
import { useEffect, useState } from "preact/hooks";
import type { VerdictName } from "./api";

/** Short report codes for the heat map cells (the full ones do not fit). */
export const SPECTRUM_SHORT: Record<VerdictName, string> = {
  ADMIT: "0 OK",
  REJECT: "R Tape error",
  INCONCLUSIVE: "D BREAK",
  REFERENCE: "9 STOP",
};

export const SPECTRUM: Record<VerdictName, string> = {
  ADMIT: "0 OK, 0:1",
  REJECT: "R Tape loading error, 0:1",
  INCONCLUSIVE: "D BREAK - CONT repeats, 0:1",
  REFERENCE: "9 STOP statement, 0:1",
};

export function pct(x: number | null | undefined, sign = false): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "-";
  const v = Math.round(x * 100);
  return `${sign && v > 0 ? "+" : ""}${v}%`;
}

export function secs(x: number | null | undefined): string {
  if (x === null || x === undefined) return "-";
  return x >= 10 ? `${Math.round(x)} s` : `${x.toFixed(1)} s`;
}

export function href(...parts: string[]): string {
  return "#/" + parts.map(encodeURIComponent).join("/");
}

export function Badge({ verdict, spectrum }: { verdict: VerdictName; spectrum: boolean }) {
  return <span class={`badge v-${verdict.toLowerCase()}`}>{spectrum ? SPECTRUM[verdict] : verdict}</span>;
}

/** A bar from 0 to 100%: the interval as a band, the observed value as a tick, an optional threshold line. */
export function IntervalBar({ low, high, value, mark, range = [0, 1] }: {
  low: number; high: number; value: number; mark?: number; range?: [number, number];
}) {
  const [a, b] = range;
  const x = (v: number) => `${Math.max(0, Math.min(100, ((v - a) / (b - a)) * 100))}%`;
  return (
    <span class="ibar" title={`${pct(value)} [${pct(low)}, ${pct(high)}]`}>
      <span class="band" style={{ left: x(low), width: `calc(${x(high)} - ${x(low)})` }} />
      {mark !== undefined && <span class="mark" style={{ left: x(mark) }} />}
      <span class="tick" style={{ left: x(value) }} />
    </span>
  );
}

export function Outcome({ passed, infra }: { passed: boolean; infra: boolean }) {
  if (infra) return <span class="dot infra" title="infra: not counted">i</span>;
  return passed ? <span class="dot ok" title="passed">✓</span> : <span class="dot fail" title="failed">✗</span>;
}

export function Loading({ error }: { error?: string | null }) {
  return error ? <p class="error">{error}</p> : <p class="muted">Loading…</p>;
}

export function Section({ title, children, aside }: { title: string; children: ComponentChildren; aside?: ComponentChildren }) {
  return (
    <section>
      <div class="section-head">
        <h2>{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** Load data when deps change. With keep, the previous data stays on screen while the new data loads
 * (loading is true meanwhile), so the page does not blank out and redraw on every click. */
export function useData<T>(
  load: () => Promise<T>,
  deps: unknown[],
  keep = false,
): { data: T | null; error: string | null; loading: boolean } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let live = true;
    if (!keep) setData(null);
    setError(null);
    setLoading(true);
    load()
      .then((d) => live && setData(d))
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, deps);
  return { data, error, loading };
}

export function Pre({ text, max = 4000 }: { text: string; max?: number }) {
  const [open, setOpen] = useState(text.length <= max);
  return (
    <div class="pre-wrap">
      <pre>{open ? text : text.slice(0, max) + "…"}</pre>
      {text.length > max && (
        <button class="link" onClick={() => setOpen(!open)}>
          {open ? "collapse" : `show all (${text.length} chars)`}
        </button>
      )}
    </div>
  );
}
