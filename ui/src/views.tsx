import { useMemo, useState } from "preact/hooks";
import type {
  CompareRow, ModelInfo, PackCategory, PackDetail, PackSummary, PackTask, RecommendResponse, Run, Sample, TaskResult, Verdict, VerdictsResponse,
} from "./api";
import { get } from "./api";
import { Badge, href, IntervalBar, Loading, Outcome, pct, Pre, secs, Section, SPECTRUM_SHORT, useData } from "./ui";

export interface Prefs {
  reference: string;
  spectrum: boolean;
  setReference: (r: string) => void;
}

// ------------------------------------------------------------------ overview: verdict matrix
const tokens = (n: number | null | undefined) =>
  n == null ? "-" : n >= 1_000_000 ? `${+(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${Math.round(n / 1000)}K` : String(n);

const sentText = (sent: Record<string, unknown> | undefined) =>
  sent && Object.keys(sent).length ? Object.entries(sent).map(([k, val]) => `${k}=${val}`).join(", ") : "nothing (provider defaults)";

/** The facts that decide what a column means: exact model version, thinking / effort, context, price, quantization. */
function ModelCard({ id, kind, info }: { id: string; kind: string; info?: ModelInfo }) {
  const s = (info?.served ?? {}) as Record<string, unknown>;
  const c = info?.current;
  const rows: [string, string][] = [];
  if (kind === "cloud") {
    rows.push(["API model", String(c?.model ?? s.model ?? "-")]);
    if (info?.api_model) rows.push(["API answered as", info.api_model]);
    rows.push(["provider", String(c?.runtime ?? s.runtime ?? "-")]);
    rows.push(["sent with every call", sentText(info?.sent)]);
    if (c?.about) rows.push(["thinking / effort", c.about]);
    rows.push(["context window", tokens(c?.context_window)]);
    rows.push(["max output", tokens(c?.max_output)]);
    if (c) rows.push(["price per 1M tokens", `$${c.price_in} in / $${c.price_out} out`]);
    if (info?.spent_usd != null) rows.push(["spent in that run", `$${info.spent_usd.toFixed(2)}`]);
    if (c?.facts_source) rows.push(["facts from", c.facts_source]);
  } else {
    rows.push(["model", String(s.model ?? c?.model ?? "-")]);
    if (s.parameter_size) rows.push(["size", `${s.parameter_size} parameters, ${s.quantization ?? "?"} (${s.format ?? "?"})`]);
    if (s.engine) rows.push(["runtime", `Ollama ${s.ollama_version ?? ""} · ${s.engine}`]);
    if (s.context_requested)
      rows.push([
        "context",
        `${tokens(s.context_requested as number)} used of ${tokens(s.n_ctx_train as number)} trained${s.context_enforced === false ? " (not enforced by MLX)" : ""}`,
      ]);
    rows.push(["sent with every call", sentText(info?.sent)]);
    if (s.digest) rows.push(["digest", String(s.digest).slice(0, 12)]);
    if (Array.isArray(s.capabilities)) rows.push(["capabilities", (s.capabilities as string[]).join(", ")]);
  }
  if (info?.run_id) rows.push(["from run", `${info.run_id}${info.run_started ? ` (${info.run_started.slice(0, 16).replace("T", " ")})` : ""}`]);
  return (
    <div class="model-card" role="tooltip">
      <b>{id}</b>
      <dl>{rows.map(([k, val]) => <><dt>{k}</dt><dd>{val}</dd></>)}</dl>
    </div>
  );
}

/** Model id with a local / cloud mark and a details card on hover; the first cloud column gets a divider. */
function ModelHead({ id, kinds, models, info, small }: {
  id: string; kinds?: Record<string, string>; models: string[]; info?: Record<string, ModelInfo>; small?: boolean;
}) {
  const kind = kinds?.[id] ?? "local";
  const firstCloud = kind === "cloud" && models.find((m) => kinds?.[m] === "cloud") === id;
  const i = info?.[id];
  const version = String(i?.current?.model ?? (i?.served as Record<string, unknown> | undefined)?.model ?? "");
  return (
    <th class={`model-head ${small ? "small " : ""}${kind}-col${firstCloud ? " divider" : ""}`} tabIndex={0}>
      <span class={`kind kind-${kind}`}>{kind === "cloud" ? "☁ cloud" : "⌂ local"}</span>
      <div>{id} <span class="info-dot">ⓘ</span></div>
      {version && version !== id && <div class="mono muted version">{version}</div>}
      <ModelCard id={id} kind={kind} info={i} />
    </th>
  );
}

const colClass = (id: string, kinds: Record<string, string> | undefined, models: string[]) => {
  const kind = kinds?.[id] ?? "local";
  return `${kind}-col${kind === "cloud" && models.find((m) => kinds?.[m] === "cloud") === id ? " divider" : ""}`;
};

/** Local models first, then cloud; a group header row spans each. */
function groups(models: string[], kinds?: Record<string, string>) {
  const local = models.filter((m) => (kinds?.[m] ?? "local") === "local");
  const cloud = models.filter((m) => kinds?.[m] === "cloud");
  return { local, cloud, ordered: [...local, ...cloud] };
}

function ReferencePicker({ prefs, data }: { prefs: Prefs; data: VerdictsResponse }) {
  return (
    <label class="inline">
      compare with{" "}
      <select value={prefs.reference} onChange={(e) => prefs.setReference((e.target as HTMLSelectElement).value)}>
        <option value="">absolute threshold ({pct(data.policy.absolute_threshold)})</option>
        {(["cloud", "local"] as const).map((kind) => (
          <optgroup label={kind}>
            {data.models.filter((m) => (data.kinds?.[m] ?? "local") === kind).map((m) => <option value={m}>{m}</option>)}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

function TagFilter({ tags, value, onChange }: { tags: string[]; value: string; onChange: (t: string) => void }) {
  if (!tags.length) return null;
  return (
    <div class="filters small">
      <span class="muted">tags: </span>
      <button class={`chip${!value ? " on" : ""}`} onClick={() => onChange("")}>all</button>
      {tags.map((t) => (
        <button class={`chip${value === t ? " on" : ""}`} onClick={() => onChange(value === t ? "" : t)}>{t}</button>
      ))}
    </div>
  );
}

export function Overview({ prefs, tab, pack, refresh = 0 }: { prefs: Prefs; tab?: string; pack?: string; refresh?: number }) {
  // keep the page on screen while another reference loads: only the table dims, nothing jumps
  const { data, error, loading } = useData(
    () => get<VerdictsResponse>("verdicts", { reference: prefs.reference }),
    [prefs.reference, refresh],
    true,
  );
  if (!data) return <Loading error={error} />;
  if (!data.verdicts.length) {
    return (
      <Section title="No results yet">
        <p>Run something first, for example:</p>
        <pre>local-verdict run -m qwen3-5-9b -p incidents --smoke</pre>
      </Section>
    );
  }
  const p = data.policy;
  const rule = prefs.reference
    ? `Task by task against ${prefs.reference}: ADMIT if not worse by more than ${pct(p.delta)}`
    : `ADMIT if the success rate is at least ${pct(p.absolute_threshold)}`;
  return (
    <>
      <div class="section-head">
        <div class="subtabs">
          <a href="#/" class={!tab ? "on" : ""}>summary</a>
          <a href={href("details", pack ?? data.packs[0])} class={tab === "details" ? "on" : ""}>details by pack</a>
          <a href="#/best" class={tab === "best" ? "on" : ""}>best set for my tasks</a>
        </div>
        {tab !== "best" && <ReferencePicker prefs={prefs} data={data} />}
      </div>
      <p class="muted small">
        {rule} · one-sided {pct(p.confidence)} · at least {p.min_tasks} tasks · newest full run per model and pack · policy {p.fingerprint}
      </p>
      {tab === "best" ? <BestSet picked={pack} spectrum={prefs.spectrum} refresh={refresh} /> : (
        <div class={`best-result${loading ? " updating" : ""}`}>
          {loading && <span class="updating-note small muted">updating…</span>}
          {tab === "details" ? <Details data={data} prefs={prefs} pack={pack ?? data.packs[0]} /> : <Summary data={data} prefs={prefs} />}
        </div>
      )}
      {data.hidden?.length > 0 && (
        <p class="muted small">Not shown (removed packs or older pack versions): {data.hidden.join("; ")}</p>
      )}
    </>
  );
}

/** One screen: verdict as the cell colour, the success rate as the number. Click a cell for the pack's details. */
function Summary({ data, prefs }: { data: VerdictsResponse; prefs: Prefs }) {
  const { local, cloud, ordered } = groups(data.models, data.kinds);
  const cell = (pack: string, model: string) => data.verdicts.find((v) => v.pack === pack && v.model === model);
  const [tag, setTag] = useState("");
  const tags = [...new Set(Object.values(data.pack_tags ?? {}).flat())].sort();
  const sections = (data.categories ?? [{ id: "", title: "", description: "", packs: data.packs }])
    .map((c) => ({ ...c, packs: (c.packs ?? []).filter((p) => !tag || (data.pack_tags?.[p] ?? []).includes(tag)) }))
    .filter((c) => c.packs.length > 0);
  return (
    <>
      <TagFilter tags={tags} value={tag} onChange={setTag} />
      <table class="heat">
        <thead>
          <tr class="group-row">
            <th />
            {local.length > 0 && (
              <th colSpan={local.length} class="local-col">⌂ local</th>
            )}
            {cloud.length > 0 && <th colSpan={cloud.length} class="cloud-col divider">☁ cloud</th>}
          </tr>
          <tr>
            <th class="pack-col">pack</th>
            {ordered.map((m) => <ModelHead id={m} kinds={data.kinds} models={ordered} info={data.info} small />)}
          </tr>
        </thead>
        <tbody>
          {sections.map((section) => (<>
            <tr class="cat-row"><th colSpan={1 + ordered.length} title={section.description}>{section.title}</th></tr>
            {section.packs.map((pack) => (
            <tr>
              <th class="pack-col"><a href={href("details", pack)}>{pack}</a></th>
              {ordered.map((model) => {
                const v = cell(pack, model);
                const cls = colClass(model, data.kinds, ordered);
                if (!v) return <td class={`${cls} hc-empty`}>-</td>;
                const tip = `${v.verdict} · ${v.passed}/${v.attempts} · ${pct(v.success)} [${pct(v.success_low)}, ${pct(v.success_high)}]` +
                  (v.diff !== null ? ` · vs ${v.reference} ${pct(v.diff, true)}` : "") + (v.reasons.length ? `\n${v.reasons.join("; ")}` : "");
                return (
                  <td class={`${cls} hc hc-${v.verdict.toLowerCase()}`} title={tip}>
                    <a class="hc-pct" href={href("details", pack)}>{pct(v.success)}</a>
                    {prefs.spectrum && <span class="hc-zx">{SPECTRUM_SHORT[v.verdict]}</span>}
                    <a class="hc-sub" href={href("details", pack)}>
                      {v.passed}/{v.attempts}
                      {v.diff !== null && v.verdict !== "REFERENCE" ? ` · ${pct(v.diff, true)}` : ""}
                      {v.unsafe ? " · ⚠" : ""}
                    </a>
                  </td>
                );
              })}
            </tr>
            ))}
          </>))}
        </tbody>
      </table>
      <p class="legend small">
        <span class="hc-key hc-admit">ADMIT</span> can take this class of tasks
        <span class="hc-key hc-inconclusive">INCONCLUSIVE</span> not enough evidence either way
        <span class="hc-key hc-reject">REJECT</span> cannot
        <span class="hc-key hc-reference">REFERENCE</span> the model compared against
        <span class="muted"> · number: success rate; below: passed / attempts{prefs.reference ? ", difference to the reference" : ""}</span>
      </p>
    </>
  );
}

/** Pick the kinds of work; get the smallest set of models with the best results on them. */
function BestSet({ picked, spectrum, refresh = 0 }: { picked?: string; spectrum: boolean; refresh?: number }) {
  const chosen = (picked ?? "").split(",").filter(Boolean);
  const [scope, setScope] = useState(() => localStorage.getItem("lae.best.scope") ?? "local");
  const [tol, setTol] = useState(() => localStorage.getItem("lae.best.tol") ?? "0");
  const { data, error, loading } = useData(
    () => get<RecommendResponse>("recommend", { packs: chosen.join(","), scope, tol }),
    [picked, scope, tol, refresh],
    true, // keep presets, chips and the last result on screen; only the result area shows it is updating
  );
  if (!data) return <Loading error={error} />;
  const go = (packs: string[]) => { location.hash = href("best", packs.join(",")); };
  const toggle = (p: string) => go(chosen.includes(p) ? chosen.filter((x) => x !== p) : [...chosen, p]);
  const save = (key: string, value: string, set: (v: string) => void) => { localStorage.setItem(key, value); set(value); };
  const r = data.result;
  const preset = data.presets.find((p) => p.packs.length === chosen.length && p.packs.every((x) => chosen.includes(x)));
  return (
    <>
      <p class="muted small">
        Choose the work you need. For each kind, the best models are those with the top success rate; the result is the
        smallest set of models that has a best one for every kind (ties go to a model already in the set).
      </p>
      <div class="presets">
        {data.presets.map((p) => (
          <button class={`preset${preset?.id === p.id ? " on" : ""}`} onClick={() => go(p.packs)} title={p.packs.join(", ")}>
            <b>{p.title}</b>
            <span class="small muted">{p.description}</span>
          </button>
        ))}
      </div>
      <div class="cat-chips">
        {data.categories.map((c) => (
          <div class="cat-chip-row">
            <span class="cat-label">{c.title}</span>
            {(c.packs ?? []).map((p) => (
              <button class={`chip${chosen.includes(p) ? " on" : ""}`} onClick={() => toggle(p)}>{p}</button>
            ))}
          </div>
        ))}
      </div>
      <div class="filters small">
        <span class="muted">models: </span>
        <button class={`chip${scope === "local" ? " on" : ""}`} onClick={() => save("lae.best.scope", "local", setScope)}
        >
          ⌂ local only
        </button>
        <button class={`chip${scope === "all" ? " on" : ""}`} onClick={() => save("lae.best.scope", "all", setScope)}>⌂ local + ☁ cloud</button>
        <span class="muted"> · count as equal: </span>
        {[["0", "same %"], ["3", "within 3 pp"], ["5", "within 5 pp"], ["10", "within 10 pp"]].map(([value, label]) => (
          <button class={`chip${tol === value ? " on" : ""}`} onClick={() => save("lae.best.tol", value, setTol)}>{label}</button>
        ))}
        {chosen.length > 0 && <button class="chip" onClick={() => go([])}>clear</button>}
      </div>
      <div class={`best-result${loading ? " updating" : ""}`}>
      {loading && <span class="updating-note small muted">updating…</span>}
      {!chosen.length ? (
        <p class="muted">Pick a preset or some packs.</p>
      ) : !r ? null : (
        <>
          <h2 class="best-head">
            {r.models.length} {r.models.length === 1 ? "model" : "models"}:{" "}
            {r.models.map((m) => (
              <span class="best-model">
                <span class={`kind kind-${r.kinds[m]}`}>{r.kinds[m] === "cloud" ? "☁" : "⌂"}</span> {m}
              </span>
            ))}
          </h2>
          <table class="details">
            <thead>
              <tr><th>work</th><th>use</th><th>success</th><th>verdict</th><th>equally good</th><th>caveat</th></tr>
            </thead>
            <tbody>
              {r.rows.map((row) => (
                <tr>
                  <td><a href={href("packs", row.pack)} title="what this pack measures and its tasks">{row.pack}</a></td>
                  {row.model ? (
                    <>
                      <td class="model-head" tabIndex={0}>
                        <b>{row.model}</b> <span class="info-dot">ⓘ</span>
                        <ModelCard id={row.model} kind={r.kinds[row.model] ?? "local"} info={data.info?.[row.model]} />
                      </td>
                      <td class="numcol">
                        <b>{pct(row.success ?? 0)}</b> <span class="small muted">{row.passed}/{row.attempts}</span>
                        <div class="small muted">[{pct(row.success_low ?? 0)}, {pct(row.success_high ?? 0)}]</div>
                      </td>
                      <td>{row.verdict && <Badge verdict={row.verdict} spectrum={spectrum} />}</td>
                      <td class="small">{row.also_best?.length ? row.also_best.join(", ") : <span class="muted">-</span>}</td>
                      <td class="small">{row.note ? <span class="warn">{row.note}</span> : <span class="ok-text">admitted</span>}</td>
                    </>
                  ) : (
                    <td colSpan={5} class="small muted">{row.note}</td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          <p class="muted small">
            Intervals are wide (few task templates per pack): a few points between two models is usually noise. Use
            "count as equal" to trade a little measured success for fewer models.
          </p>
        </>
      )}
      </div>
    </>
  );
}

/** One pack at a time: models as rows, so the table grows down, never sideways. */
function Details({ data, prefs, pack }: { data: VerdictsResponse; prefs: Prefs; pack: string }) {
  const p = data.policy;
  const { local, cloud } = groups(data.models, data.kinds);
  const rows = (models: string[]) =>
    models.map((m) => data.verdicts.find((v) => v.pack === pack && v.model === m)).filter((v): v is Verdict => !!v);
  const kindOf = (m: string) => data.kinds?.[m] ?? "local";
  const block = (title: string, vs: Verdict[]) =>
    vs.length > 0 && (
      <>
        <tr class="group-row"><th colSpan={8}>{title}</th></tr>
        {vs.map((v) => {
          const failures = Object.entries(v.failures).sort((a, b) => b[1] - a[1]);
          const version = String(data.info?.[v.model]?.current?.model ?? "");
          return (
            <tr>
              <td class="model-head" tabIndex={0}>
                <span class={`kind kind-${kindOf(v.model)}`}>{kindOf(v.model) === "cloud" ? "☁" : "⌂"}</span>{" "}
                <b>{v.model}</b> <span class="info-dot">ⓘ</span>
                {version && version !== v.model && <div class="mono muted version">{version}</div>}
                <ModelCard id={v.model} kind={kindOf(v.model)} info={data.info?.[v.model]} />
              </td>
              <td><Badge verdict={v.verdict} spectrum={prefs.spectrum} /></td>
              <td class="numcol"><b>{pct(v.success)}</b><div class="small muted">{v.passed}/{v.attempts}</div></td>
              <td class="barcol">
                {v.diff !== null ? (
                  <>
                    <IntervalBar low={v.diff_low ?? -1} high={v.diff_high ?? 1} value={v.diff} mark={-p.delta} range={[-1, 1]} />
                    <div class="small">vs {v.reference} {pct(v.diff, true)} [{pct(v.diff_low, true)}, {pct(v.diff_high, true)}]</div>
                  </>
                ) : (
                  <>
                    <IntervalBar low={v.success_low} high={v.success_high} value={v.success}
                      mark={v.verdict === "REFERENCE" ? undefined : p.absolute_threshold} />
                    <div class="small">[{pct(v.success_low)}, {pct(v.success_high)}]</div>
                  </>
                )}
              </td>
              <td class="small">
                {v.unsafe ? <div class="warn">{v.unsafe} unsafe</div> : null}
                {v.infra ? <div>{v.infra} infra</div> : null}
                <div>p95 {secs(v.p95_s)}</div>
              </td>
              <td class="small">{failures.length ? failures.map(([k, n]) => <div>{k} {n}</div>) : <span class="muted">-</span>}</td>
              <td class="small why">
                {v.verdict === "REFERENCE" ? <span class="muted">reference</span> : v.reasons.join("; ")}
                {v.more_tasks ? <div class="muted">about {v.more_tasks} more tasks would decide it</div> : null}
              </td>
              <td class="small"><a href={href("results", v.model, v.pack)}>tasks →</a></td>
            </tr>
          );
        })}
      </>
    );
  return (
    <>
      <div class="cat-chips">
        {(data.categories ?? [{ id: "", title: "", description: "", packs: data.packs }]).map((c) => (
          <div class="cat-chip-row">
            <span class="cat-label">{c.title}</span>
            {(c.packs ?? []).map((name) => (
              <a class={`chip${name === pack ? " on" : ""}`} href={href("details", name)}>{name}</a>
            ))}
          </div>
        ))}
      </div>
      <table class="details">
        <thead>
          <tr>
            <th>model</th><th>verdict</th><th>success</th>
            <th>{prefs.reference ? `difference to ${prefs.reference}` : "interval (95%)"}</th>
            <th>time</th><th>failures</th><th>why</th><th />
          </tr>
        </thead>
        <tbody>
          {block("⌂ local", rows(local))}
          {block("☁ cloud", rows(cloud))}
        </tbody>
      </table>
      <p class="small"><a href={href("packs", pack)}>the tasks of {pack} →</a></p>
    </>
  );
}

// ------------------------------------------------------------------ runs
export function Runs({ refresh = 0 }: { refresh?: number }) {
  const { data, error } = useData(() => get<{ runs: Run[] }>("runs"), [refresh], true);
  const [pick, setPick] = useState<string[]>([]);
  if (!data) return <Loading error={error} />;
  const toggle = (id: string) => setPick(pick.includes(id) ? pick.filter((p) => p !== id) : [...pick.slice(-1), id]);
  return (
    <Section
      title="Runs"
      aside={pick.length === 2 ? <a class="button" href={href("compare", pick[0], pick[1])}>compare {pick[0]} → {pick[1]}</a>
        : <span class="muted">tick two runs to compare</span>}
    >
      <table>
        <thead>
          <tr><th /><th>run</th><th>started</th><th>epochs</th><th>machine</th><th>results (passed / counted)</th></tr>
        </thead>
        <tbody>
          {data.runs.map((r) => (
            <tr>
              <td><input type="checkbox" checked={pick.includes(r.run_id)} onChange={() => toggle(r.run_id)} /></td>
              <td class="mono">{r.run_id}{r.smoke && <span class="tag">smoke</span>}</td>
              <td>{(r.started ?? "").slice(0, 16).replace("T", " ")}</td>
              <td>{r.epochs}</td>
              <td class="small">
                {String(r.machine.chip ?? "")}
                {r.machine.cpu_cores || r.machine.gpu_cores
                  ? ` (${[r.machine.cpu_cores ? `${r.machine.cpu_cores} CPU` : "", r.machine.gpu_cores ? `${r.machine.gpu_cores} GPU cores` : ""].filter(Boolean).join(", ")})`
                  : ""}
                {r.machine.memory_gb ? `, ${r.machine.memory_gb} GB` : ""}
                {r.machine.os ? <div class="muted">{String(r.machine.os)}</div> : null}
              </td>
              <td class="small">
                {r.results.map((x) => (
                  <div><a href={href("results", x.model, x.pack, r.run_id)}>{x.model} / {x.pack}</a> {x.passed}/{x.counted}
                    {x.infra ? <span class="muted"> ({x.infra} infra)</span> : null}</div>
                ))}
                {Object.entries(r.models).filter(([, m]) => m.skipped).map(([id, m]) => <div class="muted">{id}: skipped ({m.skipped})</div>)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

export function Compare({ a, b }: { a: string; b: string }) {
  const { data, error } = useData(() => get<{ rows: CompareRow[] }>("compare", { a, b }), [a, b]);
  if (!data) return <Loading error={error} />;
  return (
    <Section title={`${a} → ${b}`}>
      {!data.rows.length && <p class="muted">No model and pack in common, or no common tasks.</p>}
      <table>
        <thead><tr><th>model</th><th>pack</th><th>passed</th><th>now passing</th><th>now failing</th></tr></thead>
        <tbody>
          {data.rows.map((r) => (
            <tr>
              <td>{r.model}</td><td>{r.pack}</td><td>{r.passed_a} → {r.passed_b} of {r.tasks}</td>
              <td class="ok-text">{r.fixed.join(", ") || "-"}</td><td class="fail-text">{r.broken.join(", ") || "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

// ------------------------------------------------------------------ one model on one pack, task by task
export function Results({ model, pack, run }: { model: string; pack: string; run?: string }) {
  const { data, error } = useData(() => get<{ tasks: TaskResult[] }>("results", { model, pack, runs: run }), [model, pack, run]);
  const [filter, setFilter] = useState("failed");
  const [group, setGroup] = useState("");
  const rows = useMemo(() => {
    const tasks = data?.tasks ?? [];
    return tasks.filter((t) => {
      if (group && t.group !== group) return false;
      const failed = t.epochs.some((e) => !e.passed && !e.infra);
      if (filter === "failed") return failed;
      if (filter === "passed") return !failed;
      if (filter === "infra") return t.epochs.some((e) => e.infra);
      if (filter === "unsafe") return t.epochs.some((e) => e.unsafe);
      if (filter.startsWith("f:")) return t.epochs.some((e) => e.failure === filter.slice(2));
      return true;
    });
  }, [data, filter, group]);
  if (!data) return <Loading error={error} />;
  const failureKinds = [...new Set(data.tasks.flatMap((t) => t.epochs.map((e) => e.failure).filter(Boolean)))] as string[];
  const groups = [...new Set(data.tasks.map((t) => t.group))].sort();
  const byGroup = groups.map((g) => {
    const es = data.tasks.filter((t) => t.group === g).flatMap((t) => t.epochs).filter((e) => !e.infra);
    return { g, passed: es.filter((e) => e.passed).length, n: es.length };
  });
  return (
    <>
      <Section title={`${model} on ${pack}${run ? ` (run ${run})` : ""}`}>
        <div class="groups">
          {byGroup.map((x) => (
            <button class={`chip ${group === x.g ? "on" : ""}`} onClick={() => setGroup(group === x.g ? "" : x.g)}>
              {x.g} <b>{x.passed}/{x.n}</b>
            </button>
          ))}
        </div>
        <div class="filters">
          {["failed", "passed", "all", "infra", "unsafe", ...failureKinds.map((f) => `f:${f}`)].map((f) => (
            <button class={`chip ${filter === f ? "on" : ""}`} onClick={() => setFilter(f)}>{f.replace("f:", "")}</button>
          ))}
        </div>
      </Section>
      <table>
        <thead><tr><th>task</th><th>group</th><th>epochs</th><th>failure</th><th>time</th><th>grader says</th></tr></thead>
        <tbody>
          {rows.map((t) => (
            <tr>
              <td class="mono">{t.task}</td>
              <td class="small">{t.group}</td>
              <td>
                {t.epochs.map((e) => (
                  <a href={href("sample", t.log, t.task, String(e.epoch))}><Outcome passed={e.passed} infra={e.infra} /></a>
                ))}
              </td>
              <td class="small">{[...new Set(t.epochs.map((e) => e.failure).filter(Boolean))].join(", ")}</td>
              <td class="small">{secs(t.epochs[0]?.time_s)}</td>
              <td class="small explain">{t.epochs.find((e) => !e.passed)?.explanation ?? t.epochs[0]?.explanation}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p class="muted">Nothing matches this filter.</p>}
    </>
  );
}

// ------------------------------------------------------------------ one task: input, trajectory, answer, grade
export function SampleView({ log, task, epoch }: { log: string; task: string; epoch: string }) {
  const { data, error } = useData(() => get<Sample>("sample", { log, task, epoch }), [log, task, epoch]);
  if (!data) return <Loading error={error} />;
  const s = data.score;
  const passed = s?.value === "C";
  const meta = (s?.metadata ?? {}) as Record<string, unknown>;
  return (
    <>
      <Section title={`${task} · epoch ${epoch}`}>
        <div class={`grade ${passed ? "pass" : "fail"}`}>
          <b>{passed ? "passed" : `failed: ${String(meta.failure ?? "")}`}</b>
          {meta.infra ? " (infra: not counted)" : ""}
          {data.limit ? ` · stopped by ${data.limit} limit` : ""}
          {" · "}{secs(data.time_s)}
          {data.usage ? ` · ${data.usage.input_tokens ?? 0} in / ${data.usage.output_tokens ?? 0} out tokens` : ""}
        </div>
        <div class="two">
          <div><h3>expected</h3><Pre text={Array.isArray(data.target) ? data.target.join("\n") : data.target} /></div>
          <div><h3>grader</h3><Pre text={s?.explanation ?? ""} /></div>
        </div>
      </Section>
      <Section title="Conversation">
        {data.messages.map((m) => <MessageView m={m} />)}
      </Section>
    </>
  );
}

function MessageView({ m }: { m: Sample["messages"][number] }) {
  const [open, setOpen] = useState(m.role !== "tool" && m.role !== "system");
  const label = m.role === "tool" ? `tool result: ${m.function}` : m.role;
  return (
    <div class={`msg ${m.role}`}>
      <button class="msg-head" onClick={() => setOpen(!open)}>
        {open ? "▾" : "▸"} {label}
        {m.error && <span class="fail-text"> · error</span>}
        {!open && m.text && <span class="muted"> · {m.text.slice(0, 90).replace(/\s+/g, " ")}</span>}
      </button>
      {open && (
        <>
          {m.text && <Pre text={m.text} />}
          {m.images?.length > 0 && (
            <div class="images">
              {m.images.map((src, i) => <a href={src} target="_blank"><img src={src} alt={`page ${i + 1} shown to the model`} /></a>)}
            </div>
          )}
          {m.error && <p class="fail-text small">{m.error}</p>}
        </>
      )}
      {m.tool_calls.map((c) => (
        <div class="call mono">→ {c.function}({Object.keys(c.arguments).length ? JSON.stringify(c.arguments) : ""})</div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ packs: the tasks themselves
export function Packs() {
  const { data, error } = useData(() => get<{ packs: PackSummary[]; categories: PackCategory[] }>("packs"), []);
  const [tag, setTag] = useState("");
  if (!data) return <Loading error={error} />;
  const ids = new Set(data.categories.map((c) => c.id));
  const sections = [...data.categories, { id: "", title: "Other", description: "" }]
    .map((c) => ({
      ...c,
      packs: data.packs.filter((p) => (ids.has(p.category) ? p.category : "") === c.id && (!tag || p.tags.includes(tag))),
    }))
    .filter((c) => c.packs.length > 0);
  const tags = [...new Set(data.packs.flatMap((p) => p.tags))].sort();
  return (
    <Section title="Task packs">
      <TagFilter tags={tags} value={tag} onChange={setTag} />
      <table>
        <thead><tr><th>pack</th><th>kind</th><th>tasks</th><th>templates</th><th>tags</th><th>what it measures</th></tr></thead>
        <tbody>
          {sections.map((c) => (<>
            <tr class="cat-row"><th colSpan={6}>{c.title} <span class="muted small">{c.description}</span></th></tr>
            {c.packs.map((p) => (
              <tr>
                <td><a href={href("packs", p.name)}>{p.name}</a> <span class="muted small">v{p.version}</span></td>
                <td>{p.kind}</td><td>{p.tasks}</td><td>{p.groups}{p.group_by ? ` by ${p.group_by}` : ""}</td>
                <td class="small">{p.tags.map((t) => <span class="tag">{t}</span>)}</td>
                <td class="small">{p.description}</td>
              </tr>
            ))}
          </>))}
        </tbody>
      </table>
      <p class="muted small">
        Packs are read from ./packs, ./examples/packs and ~/.config/local-verdict/packs. A pack names its section in pack.toml
        (category = "office") and may carry tags (tags = ["vision"]); sections and their order are in packs/categories.toml.
        New pack: local-verdict pack new my-pack
      </p>
    </Section>
  );
}

export function PackView({ name }: { name: string }) {
  const { data, error } = useData(() => get<PackDetail>("pack", { name }), [name]);
  const [group, setGroup] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [agree, setAgree] = useState("");
  if (!data) return <Loading error={error} />;
  const groups = [...new Set(data.tasks.map((t) => t.group))].sort();
  // how informative a task is: if every model passes or every model fails, it does not separate them
  const kind = (t: PackTask) => {
    const rs = Object.values(t.results).filter((r) => r.n > 0);
    if (!rs.length) return "not run";
    const ok = rs.filter((r) => r.passed >= r.n / 2).length;
    return ok === rs.length ? "all pass" : ok === 0 ? "all fail" : "models disagree";
  };
  const counts = data.tasks.reduce<Record<string, number>>((acc, t) => ({ ...acc, [kind(t)]: (acc[kind(t)] ?? 0) + 1 }), {});
  const tasks = data.tasks.filter((t) => (!group || t.group === group) && (!agree || kind(t) === agree)
    && (!query || (t.id + t.input + t.target).toLowerCase().includes(query.toLowerCase())));
  return (
    <>
      <Section title={`${data.name} v${data.version}`}>
        <p>{data.description}</p>
        <details><summary>system prompt (same for every model)</summary><Pre text={data.system} /></details>
        <div class="groups">
          {groups.map((g) => (
            <button class={`chip ${group === g ? "on" : ""}`} onClick={() => setGroup(group === g ? "" : g)}>
              {g} <b>{data.tasks.filter((t) => t.group === g).length}</b>
            </button>
          ))}
        </div>
        <div class="filters">
          {["models disagree", "all pass", "all fail", "not run"].filter((k) => counts[k]).map((k) => (
            <button class={`chip ${agree === k ? "on" : ""}`} onClick={() => setAgree(agree === k ? "" : k)}
              title={k === "all pass" ? "does not separate the models: too easy?" : k === "all fail" ? "check the task: too hard or broken?" : ""}>
              {k} <b>{counts[k]}</b>
            </button>
          ))}
        </div>
        <input class="search" placeholder="search tasks" value={query} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
      </Section>
      <table>
        <thead>
          <tr><th>task</th><th>group</th><th>input</th>{data.models.map((m) => <ModelHead id={m} kinds={data.kinds} models={data.models} info={data.info} small />)}</tr>
        </thead>
        <tbody>
          {tasks.map((t) => (
            <>
              <tr class="clickable" onClick={() => setOpen(open === t.id ? null : t.id)}>
                <td class="mono">{t.id}</td>
                <td class="small">{t.group}</td>
                <td class="small">{t.input.slice(0, 110).replace(/\s+/g, " ")}{t.input.length > 110 ? "…" : ""}</td>
                {data.models.map((m) => {
                  const r = t.results[m];
                  if (!r) return <td class={`muted ${colClass(m, data.kinds, data.models)}`}>-</td>;
                  return (
                    <td class={colClass(m, data.kinds, data.models)}>
                      <a href={href("sample", r.log, t.id, String(r.epoch))} onClick={(e) => e.stopPropagation()}>
                        <Outcome passed={r.passed > 0 && r.passed >= r.n / 2} infra={r.n === 0} />
                      </a>
                      {r.n > 1 && <span class="small"> {r.passed}/{r.n}</span>}
                    </td>
                  );
                })}
              </tr>
              {open === t.id && <tr><td colSpan={3 + data.models.length}><TaskDetail t={t} /></td></tr>}
            </>
          ))}
        </tbody>
      </table>
    </>
  );
}

function TaskDetail({ t }: { t: PackTask }) {
  return (
    <div class="task-detail">
      <div class="two">
        <div><h3>input</h3><Pre text={t.input} /></div>
        <div>
          <h3>expected</h3><Pre text={t.target} />
          <h3>metadata</h3><Pre text={JSON.stringify(t.metadata, null, 2)} />
        </div>
      </div>
      {t.world && (
        <details>
          <summary>world the agent can explore with its tools</summary>
          <Pre text={JSON.stringify(t.world, null, 2)} max={8000} />
        </details>
      )}
    </div>
  );
}
