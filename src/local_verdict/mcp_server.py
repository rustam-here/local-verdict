"""MCP server: lets an agent ask which model to trust for which kind of work, from measured verdicts.

`local-verdict mcp` speaks MCP over stdio, so a client (Claude Code, Claude Desktop, VS Code, Cursor...) starts it on
the same machine; nothing listens on the network. Read-only: it never starts runs.

Data comes from the local run history (the same rules as the UI: full runs, current pack versions). Without local
results it falls back to the newest published snapshot in `results/` (written by `local-verdict export`); then
verdicts are against the absolute threshold only, and failure examples are not available.

The tools return Markdown so any client can show them. A typical agent flow: `list_packs` to map a kind of work to
packs, then `recommend_model` (one kind of work) or `best_set` (a mix), then `show_failures` to see the evidence.
"""

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from . import __version__, history, verdict
from .recommend import recommend

MODEL_FIELDS = ("runtime", "model", "thinking", "quantization", "last_run")
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """local-verdict measures whether a class of tasks can go to a local model on this machine, with task
packs graded by code. Verdicts: ADMIT = good enough with confidence; REJECT = clearly not; INCONCLUSIVE = the data
cannot tell yet (common with 40-60 tasks); REFERENCE = the model others are compared with.

How to choose models for a job:
1. list_packs: find the packs that match the kinds of work (each pack is one class of tasks).
2. recommend_model for one kind of work, or best_set for a mix of work (the smallest set of models that covers it).
   local_only=true keeps everything on this machine (needed for private data).
3. show_failures for the chosen model and pack, to see how it fails before relying on it.
Only ADMIT is a measured yes. Quote verdicts with their counts and intervals; differences of a few points are noise."""


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{round(x * 100)}%"


def _table(header: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows]
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------------------------
# data sources


class LiveSource:
    """The run history on this machine, through the same functions as the UI."""

    name = "local run history"

    def __init__(self) -> None:
        from . import server

        self.server = server
        history.reindex()

    def has_results(self) -> bool:
        df, _ = verdict.current_only(history.frame(None), self.server.current_fingerprints())
        return not df.empty

    def packs(self) -> list[dict[str, Any]]:
        return self.server.api_packs({})["packs"]

    def models(self) -> tuple[list[dict[str, Any]], str]:
        out = self.server.api_verdicts({})
        info, kinds = out.get("info", {}), out.get("kinds", {})
        rows = []
        for m in out.get("models", []):
            i = info.get(m, {})
            cur = i.get("current") or {}
            served = i.get("served") or {}
            rows.append(
                {
                    "id": m,
                    "kind": kinds.get(m, "local"),
                    "runtime": cur.get("runtime"),
                    "model": cur.get("model") or i.get("api_model"),
                    "thinking": cur.get("thinking"),
                    "quantization": served.get("quantization_level") or served.get("format"),
                    "last_run": (i.get("run_started") or "")[:10],
                }
            )
        machine = out.get("local_machine", "")
        return rows, machine

    def verdicts(self, reference: str | None = None) -> list[dict[str, Any]]:
        q = {"reference": [reference]} if reference else {}
        return self.server.api_verdicts(q)["verdicts"]

    def threshold_verdicts(self) -> tuple[list[dict[str, Any]], dict[str, str], float]:
        out = self.server.api_verdicts({})
        return out["verdicts"], out.get("kinds", {}), out["policy"]["absolute_threshold"]

    def presets(self) -> list[dict[str, Any]]:
        return self.server.api_recommend({})["presets"]

    def failures(self, model: str, pack: str, k: int) -> str:
        from inspect_ai.log import read_eval_log_sample

        info = next((p for p in self.packs() if p["name"] == pack), None)
        if info is None:
            return f"Unknown pack '{pack}'."
        df, _ = verdict.current_only(history.frame(None), self.server.current_fingerprints())
        df = df[(df["model"] == model) & (df["pack"] == pack)]
        if df.empty:
            return f"No current results for {model} on {pack}."
        failed = df[~df["passed"].astype(bool) & ~df["infra"].astype(bool)].drop_duplicates("task")
        total = df.drop_duplicates(["task", "epoch"])
        head = f"{model} on {pack}: {len(failed)} failed tasks of {df['task'].nunique()} ({len(total)} attempts)."
        if failed.empty:
            return head + " Nothing to show."
        counts = failed["failure"].fillna("unknown").value_counts()
        lines = [head, "Failure types: " + ", ".join(f"{f} {n}" for f, n in counts.items()), ""]
        private = info.get("visibility") == "private"
        for r in failed.head(max(1, min(k, 10))).itertuples():
            lines.append(f"### {r.task} ({r.failure or 'failed'})")
            lines.append(f"Grader: {(r.explanation or '').strip()[:300]}")
            if private:
                lines.append("(private pack: task content is not shown)")
                continue
            try:
                s = read_eval_log_sample(r.log, id=r.task, epoch=r.epoch)
                text = s.input if isinstance(s.input, str) else "\n".join(getattr(m, "text", "") for m in s.input)
                lines.append(f"Task: {text.strip()[:400]}")
                lines.append(f"Answer: {(s.output.completion or '').strip()[:400]}")
            except Exception as e:  # noqa: BLE001 - one unreadable log must not break the answer
                lines.append(f"(log not readable: {e.__class__.__name__})")
            lines.append("")
        return "\n".join(lines)


class SnapshotSource:
    """A results snapshot written by `local-verdict export` (no logs: no failure examples, no reference mode)."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.name = f"published snapshot {folder.name}"
        load = lambda n: json.loads((folder / n).read_text(encoding="utf-8"))  # noqa: E731
        self.meta, self._models = load("meta.json"), load("models.json")["models"]
        self._packs, self._verdicts = load("packs.json")["packs"], load("verdicts.json")["verdicts"]
        self._presets = load("presets.json")["presets"]

    @staticmethod
    def latest(root: Path) -> "SnapshotSource | None":
        index = root / "index.json"
        if not index.is_file():
            return None
        return SnapshotSource(root / json.loads(index.read_text(encoding="utf-8"))["latest"])

    def has_results(self) -> bool:
        return bool(self._verdicts)

    def packs(self) -> list[dict[str, Any]]:
        return [{**p, "visibility": "public"} for p in self._packs]

    def models(self) -> tuple[list[dict[str, Any]], str]:
        rows = [
            {
                "id": m["id"],
                "kind": m["kind"],
                "runtime": m.get("runtime"),
                "model": m.get("model") or m.get("api_model"),
                "thinking": m.get("thinking"),
                "quantization": (m.get("served") or {}).get("quantization_level")
                or (m.get("served") or {}).get("format"),
                "last_run": m.get("last_run"),
            }
            for m in self._models
        ]
        return rows, self.meta.get("machine_label", "")

    def verdicts(self, reference: str | None = None) -> list[dict[str, Any]]:
        if reference:
            raise ValueError("a published snapshot has verdicts against the absolute threshold only")
        return self._verdicts

    def threshold_verdicts(self) -> tuple[list[dict[str, Any]], dict[str, str], float]:
        kinds = {m["id"]: m["kind"] for m in self._models}
        return self._verdicts, kinds, self.meta["policy"]["absolute_threshold"]

    def presets(self) -> list[dict[str, Any]]:
        return [{k: p[k] for k in ("id", "title", "description", "packs")} for p in self._presets]

    def failures(self, model: str, pack: str, k: int) -> str:
        return (
            "Failure examples need the run logs on this machine; this server reads a published snapshot. "
            "Run the pack locally (local-verdict run) to see them."
        )


def pick_source(snapshot: Path | None = None) -> LiveSource | SnapshotSource:
    """An explicit snapshot folder, else the local history if it has results, else the newest snapshot in results/."""
    if snapshot is not None:
        folder = snapshot if (snapshot / "meta.json").is_file() else None
        src = SnapshotSource(folder) if folder else SnapshotSource.latest(snapshot)
        if src is None:
            raise FileNotFoundError(f"no results snapshot in {snapshot}")
        return src
    live = LiveSource()
    if live.has_results():
        return live
    repo_results = Path(__file__).resolve().parents[2] / "results"
    return SnapshotSource.latest(repo_results) or live


# ---------------------------------------------------------------------------------------------------------------
# server


def build(source: LiveSource | SnapshotSource) -> MCPServer:
    server = MCPServer(
        name="local-verdict",
        title="local-verdict: which model can take this work",
        instructions=INSTRUCTIONS,
        version=__version__,
    )

    def known_packs() -> dict[str, dict[str, Any]]:
        return {p["name"]: p for p in source.packs()}

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def list_packs() -> str:
        """The task packs (classes of work) with results: category, tags, number of tasks and what each measures.
        Use it to map a kind of work to pack names before asking for verdicts or recommendations."""
        rows = [
            [
                p["name"],
                p.get("category") or "-",
                ", ".join(p.get("tags") or []) or "-",
                p.get("tasks", "-"),
                (p.get("description") or "").replace("\n", " ")[:220],
            ]
            for p in sorted(source.packs(), key=lambda p: (p.get("category") or "", p["name"]))
        ]
        return f"Source: {source.name}.\n\n" + _table(["pack", "category", "tags", "tasks", "what it measures"], rows)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def list_models() -> str:
        """The models with results: local or cloud, runtime, model id, reasoning mode, quantization, last full run."""
        rows, machine = source.models()
        table = _table(
            ["model", "kind", "runtime", "model id", "thinking", "quantization", "last run"],
            [
                [m["id"], m["kind"]] + [m[k] or "-" for k in MODEL_FIELDS]
                for m in rows
            ],
        )  # fmt: skip
        return f"Source: {source.name}. Local models ran on: {machine or 'unknown machine'}.\n\n{table}"

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def list_presets() -> str:
        """Ready-made mixes of work (presets) and the packs each covers; pass a preset id to best_set."""
        rows = [[p["id"], p["title"], p.get("description", ""), ", ".join(p["packs"])] for p in source.presets()]
        return _table(["preset", "title", "for", "packs"], rows)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def get_verdicts(pack: str | None = None, model: str | None = None, reference: str | None = None) -> str:
        """Verdicts per pack and model: ADMIT / REJECT / INCONCLUSIVE, passed / attempts, success rate with its
        interval, 95th-percentile answer time and the main failure types. Filter by pack and/or model. With
        reference (a model id), each model is compared task by task with that model instead of the 85% bar."""
        try:
            rows = source.verdicts(reference)
        except ValueError as e:
            return str(e)
        rows = [v for v in rows if (not pack or v["pack"] == pack) and (not model or v["model"] == model)]
        if not rows:
            return "No verdicts for that filter. Use list_packs and list_models for valid names."
        out = []
        for v in sorted(rows, key=lambda v: (v["pack"], -v["success"])):
            fails = ", ".join(f"{k} {n}" for k, n in sorted((v.get("failures") or {}).items(), key=lambda x: -x[1])[:3])
            diff = (
                f"{v['diff']:+.0%} [{v['diff_low']:+.0%}, {v['diff_high']:+.0%}]" if v.get("diff") is not None else "-"
            )
            out.append(
                [
                    v["pack"],
                    v["model"],
                    v["verdict"],
                    f"{v['passed']}/{v['attempts']}",
                    f"{_pct(v['success'])} [{_pct(v['success_low'])}, {_pct(v['success_high'])}]",
                    diff,
                    f"{v['p95_s']:.0f}s" if v.get("p95_s") else "-",
                    fails or "-",
                ]
            )
        mode = f"vs {reference}" if reference else "against the 85% bar"
        header = ["pack", "model", "verdict", "passed", "success [interval]", "vs reference", "p95", "main failures"]
        return f"Source: {source.name}; verdicts {mode}.\n\n" + _table(header, out)

    def _recommend(chosen: list[str], local_only: bool, tolerance_pp: int) -> dict[str, Any]:
        rows, kinds, threshold = source.threshold_verdicts()
        return recommend(
            rows,
            chosen,
            kinds,
            scope="local" if local_only else "all",
            tolerance_pp=max(0, min(tolerance_pp, 20)),
            threshold=threshold,
        )

    def _explain(result: dict[str, Any]) -> str:
        lines = []
        for r in result["rows"]:
            if not r.get("model"):
                lines.append([r["pack"], "-", "-", "-", "-", r.get("note", "")])
                continue
            lines.append(
                [
                    r["pack"],
                    r["model"],
                    r["verdict"],
                    f"{r['passed']}/{r['attempts']}",
                    f"{_pct(r['success'])} [{_pct(r['success_low'])}, {_pct(r['success_high'])}]",
                    "; ".join(x for x in (r.get("note"), f"equally good: {', '.join(r['also_best'])}"
                                          if r.get("also_best") else "") if x) or "-",
                ]
            )  # fmt: skip
        return _table(["pack", "model", "verdict", "passed", "success [interval]", "notes"], lines)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def recommend_model(pack: str, local_only: bool = True) -> str:
        """The model to use for one class of work (one pack): the best measured result, its verdict and interval.
        local_only=true (default) chooses among local models only, so data stays on this machine."""
        if pack not in known_packs():
            return f"Unknown pack '{pack}'. Use list_packs."
        result = _recommend([pack], local_only, 0)
        r = result["rows"][0]
        if not r.get("model"):
            return f"No {'local ' if local_only else ''}model has results for {pack}."
        verdict_note = (
            "Measured yes: ADMIT."
            if r["verdict"] == "ADMIT"
            else f"Not proven: {r['verdict']}. Treat it as the best available, not as good enough; check show_failures"
            + (", or allow cloud models (local_only=false)." if local_only else ".")
        )
        return f"Source: {source.name}.\n\n{_explain(result)}\n\n{verdict_note}"

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def best_set(
        packs: list[str] | None = None,
        preset: str | None = None,
        local_only: bool = True,
        tolerance_pp: int = 0,
    ) -> str:
        """The smallest set of models that covers a mix of work with the best results: give pack names (packs) or a
        preset id (see list_presets). local_only=true keeps everything on this machine. tolerance_pp (0-20) counts
        results within that many percentage points as equally good, which often makes the set smaller."""
        known = known_packs()
        chosen = list(packs or [])
        if preset:
            match = next((p for p in source.presets() if p["id"] == preset or p["title"] == preset), None)
            if match is None:
                return f"Unknown preset '{preset}'. Use list_presets."
            chosen += [p for p in match["packs"] if p not in chosen]
        unknown = [p for p in chosen if p not in known]
        if unknown or not chosen:
            return f"Unknown or missing packs: {unknown or 'none given'}. Use list_packs or list_presets."
        result = _recommend(chosen, local_only, tolerance_pp)
        kinds = ", ".join(f"{m} ({result['kinds'][m]})" for m in result["models"])
        weak = [r["pack"] for r in result["rows"] if r.get("model") and r["verdict"] != "ADMIT"]
        hint = " Consider cloud models there (local_only=false)." if local_only else " No model is proven there yet."
        tail = f"\n\nNot proven (no ADMIT) for: {', '.join(weak)}.{hint}" if weak else "\n\nEvery pick is ADMIT."
        return (
            f"Source: {source.name}. Smallest set ({len(result['models'])}): {kinds or 'none'}.\n\n"
            + _explain(result)
            + tail
        )

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def compare_models(model_a: str, model_b: str, pack: str | None = None) -> str:
        """Two models side by side on every pack (or one): success with intervals and verdicts. Overlapping intervals
        mean the data cannot tell the two apart."""
        rows, _, _ = source.threshold_verdicts()
        by = {(v["pack"], v["model"]): v for v in rows}
        names = sorted({v["pack"] for v in rows if not pack or v["pack"] == pack})
        out = []
        for p in names:
            a, b = by.get((p, model_a)), by.get((p, model_b))
            if not a and not b:
                continue

            def cell(v: dict[str, Any] | None) -> str:
                if not v:
                    return "no results"
                return f"{v['verdict']} {_pct(v['success'])} [{_pct(v['success_low'])}, {_pct(v['success_high'])}]"

            if a and b:
                apart = a["success_low"] > b["success_high"] or b["success_low"] > a["success_high"]
                lead = (model_a if a["success"] > b["success"] else model_b) if apart else "cannot tell"
            else:
                lead = "-"
            out.append([p, cell(a), cell(b), lead])
        if not out:
            return "No results for these models. Use list_models."
        return f"Source: {source.name}.\n\n" + _table(["pack", model_a, model_b, "clearly better"], out)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def show_failures(model: str, pack: str, k: int = 3) -> str:
        """Up to k (max 10) failed tasks of a model on a pack: failure type, the grader's explanation, the task and the
        model's answer (shortened). Evidence before trusting a verdict. Private packs show no task content."""
        return source.failures(model, pack, k)

    return server


def serve(snapshot: Path | None = None) -> None:
    build(pick_source(snapshot)).run("stdio")
