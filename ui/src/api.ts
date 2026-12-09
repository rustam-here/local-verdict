// Types mirror the JSON of src/local_verdict/server.py.

export type VerdictName = "ADMIT" | "REJECT" | "INCONCLUSIVE" | "REFERENCE";

export interface Verdict {
  model: string;
  pack: string;
  verdict: VerdictName;
  reasons: string[];
  tasks: number;
  attempts: number;
  passed: number;
  success: number;
  success_low: number;
  success_high: number;
  reference: string | null;
  diff: number | null;
  diff_low: number | null;
  diff_high: number | null;
  unsafe: number;
  unsafe_upper: number;
  infra: number;
  p95_s: number | null;
  failures: Record<string, number>;
  more_tasks: number | null;
  groups: number;
  pack_version: string;
}

export interface Policy {
  delta: number;
  confidence: number;
  absolute_threshold: number;
  min_tasks: number;
  fingerprint: string;
  source: string;
}

export interface VerdictsResponse {
  policy: Policy;
  verdicts: Verdict[];
  models: string[];
  packs: string[];
  hidden: string[];
  kinds: Record<string, "local" | "cloud">;
  info: Record<string, ModelInfo>;
  categories: PackCategory[];
  pack_tags: Record<string, string[]>;
  local_machine?: string;
}

/** A section of packs (packs/categories.toml), with the packs that have results, in order. */
export interface PackCategory {
  id: string;
  title: string;
  description: string;
  packs?: string[];
}

export interface Preset {
  id: string;
  title: string;
  description: string;
  packs: string[];
}

export interface RecommendRow {
  pack: string;
  model: string | null;
  success?: number;
  success_low?: number;
  success_high?: number;
  passed?: number;
  attempts?: number;
  verdict?: VerdictName;
  also_best?: string[];
  best_overall?: string;
  note: string;
}

export interface RecommendResponse {
  categories: PackCategory[];
  presets: Preset[];
  info?: Record<string, ModelInfo>;
  local_machine?: string;
  result: null | {
    models: string[];
    kinds: Record<string, "local" | "cloud">;
    rows: RecommendRow[];
    uncovered: string[];
    scope: string;
    tolerance_pp: number;
  };
}

/** What a model was in its newest full run (sent / served) plus provider facts from models.toml. */
export interface ModelInfo {
  run_id?: string;
  run_started?: string | null;
  sent?: Record<string, unknown>;
  inspect_model?: string;
  served?: Record<string, unknown>;
  config?: Record<string, unknown>;
  spent_usd?: number | null;
  api_model?: string | null;
  machine_label?: string;
  current?: {
    runtime: string;
    model: string;
    thinking: string;
    context: number;
    context_window: number | null;
    max_output: number | null;
    price_in: number;
    price_out: number;
    about: string;
    facts_source: string;
    tier: string;
  };
}

export interface RunResult {
  model: string;
  pack: string;
  passed: number;
  counted: number;
  n: number;
  infra: number;
}

export interface Run {
  run_id: string;
  started: string | null;
  finished: string | null;
  smoke: boolean;
  epochs: number;
  machine: Record<string, unknown>;
  packs: Record<string, { version: string; tasks: number; fingerprint: string }>;
  models: Record<string, { served?: Record<string, unknown>; skipped?: string; generate?: Record<string, unknown> }>;
  results: RunResult[];
}

export interface Epoch {
  epoch: number;
  passed: boolean;
  infra: boolean;
  failure: string | null;
  unsafe: boolean;
  time_s: number | null;
  explanation: string | null;
  tokens: number;
}

export interface TaskResult {
  task: string;
  group: string;
  log: string;
  run: string;
  epochs: Epoch[];
}

export interface ToolCall {
  id: string;
  function: string;
  arguments: Record<string, unknown>;
}

export interface Message {
  role: "system" | "user" | "assistant" | "tool";
  text: string;
  tool_calls: ToolCall[];
  function: string | null;
  error: string | null;
  images: string[];
}

export interface Sample {
  task: string;
  epoch: number;
  target: string | string[];
  metadata: Record<string, unknown>;
  messages: Message[];
  output: string;
  score: { value: string; explanation: string | null; metadata: Record<string, unknown> | null } | null;
  time_s: number | null;
  usage: Record<string, number> | null;
  limit: string | null;
}

export interface PackSummary {
  name: string;
  version: string;
  description: string;
  kind: string;
  visibility: string;
  tasks: number;
  group_by: string | null;
  groups: number;
  path: string;
  category: string;
  tags: string[];
}

export interface PackTask {
  id: string;
  group: string;
  input: string;
  target: string;
  metadata: Record<string, unknown>;
  world: Record<string, unknown> | null;
  results: Record<string, { passed: number; n: number; log: string; epoch: number }>;
}

export interface PackDetail {
  name: string;
  version: string;
  description: string;
  kind: string;
  system: string;
  models: string[];
  kinds: Record<string, "local" | "cloud">;
  info: Record<string, ModelInfo>;
  tasks: PackTask[];
}

export interface CompareRow {
  model: string;
  pack: string;
  tasks: number;
  passed_a: number;
  passed_b: number;
  fixed: string[];
  broken: string[];
}

export async function get<T>(path: string, params: Record<string, string | undefined> = {}): Promise<T> {
  const query = new URLSearchParams(
    Object.entries(params).filter((e): e is [string, string] => e[1] !== undefined && e[1] !== ""),
  ).toString();
  const res = await fetch(`./api/${path}${query ? `?${query}` : ""}`);
  const body = await res.json();
  if (!res.ok) throw new Error(body.error ?? res.statusText);
  return body as T;
}
