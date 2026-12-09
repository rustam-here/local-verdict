"""Results snapshot: the numbers a page or a README shows, written once as files so nobody types them in by hand.

`local-verdict export` writes `results/<date>/`:

- `meta.json`: date, tool version, verdict policy, machine, counts, cloud spend per model, hidden results;
- `models.json`: every model as it ran (runtime, model id sent and served, thinking, quantization, local or cloud);
- `packs.json`: every current pack (version, fingerprint, category, tags, tasks, description) and the categories;
- `verdicts.json`: pack x model against the absolute threshold (passed, attempts, success with interval, verdict,
  p95 answer time, failure counts);
- `presets.json`: what each preset of `packs/presets.toml` picks today, local only and with cloud models;
- `counts.md`: the passed / attempts table by category, for a README.

Only current pack versions and full runs count (the same rules as the UI). Raw logs, answers and local paths are not
exported. `results/index.json` lists the snapshots, newest first.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inspect_ai.log import read_eval_log

from . import __version__, config, history, packs, verdict
from .recommend import recommend

# model facts that are safe and useful outside this machine
_SERVED_KEYS = ("format", "family", "parameter_size", "quantization_level", "digest", "engine", "version")
_CURRENT_KEYS = (
    "runtime", "model", "thinking", "context", "context_window", "max_output", "price_in", "price_out", "about",
)  # fmt: skip


def _model_entry(model: str, kind: str, info: dict[str, Any]) -> dict[str, Any]:
    served = info.get("served") or {}
    current = info.get("current") or {}
    return {
        "id": model,
        "kind": kind,
        "api_model": info.get("api_model") or current.get("model"),
        "last_run": (info.get("run_started") or "")[:10] or None,
        "served": {k: served[k] for k in _SERVED_KEYS if served.get(k) is not None},
        **{k: current.get(k) for k in _CURRENT_KEYS},
    }


def _spent(df, kinds: dict[str, str]) -> dict[str, float]:
    """USD per cloud model for the logs behind the exported numbers."""
    from .run import spent

    try:
        settings = config.load()
    except config.ConfigError:
        return {}
    out: dict[str, float] = {}
    for model, logs in df.groupby("model")["log"]:
        cfg = settings.models.get(model)
        if kinds.get(model) != "cloud" or cfg is None:
            continue
        headers = [read_eval_log(p, header_only=True) for p in sorted(set(logs))]
        out[model] = round(spent(cfg, headers), 2)
    return out


def _counts_md(rows: list[dict[str, Any]], layout: list[dict[str, Any]], models: list[str]) -> str:
    cell = {(v["pack"], v["model"]): f"{v['passed']}/{v['attempts']}" for v in rows}
    lines = ["| pack | " + " | ".join(models) + " |", "|---|" + "---|" * len(models)]
    for cat in layout:
        lines.append(f"| **{cat['title']}** |" + " |" * len(models))
        for p in cat["packs"]:
            lines.append(f"| {p} | " + " | ".join(cell.get((p, m), "–") for m in models) + " |")
    return "\n".join(lines) + "\n"


def build(date: str | None = None) -> dict[str, Any]:
    """The snapshot as a dict of file name -> content (JSON-ready dicts, and the Markdown table)."""
    from .server import _all_packs, current_fingerprints, local_first, local_machines, model_info, pack_layout

    history.reindex()
    df, hidden = verdict.current_only(history.frame(None), current_fingerprints())
    if df.empty:
        raise ValueError("no results for the current packs")
    policy = verdict.load_policy()
    rows = verdict.to_json(verdict.verdicts(df.drop(columns=["explanation"]), policy, None), policy)["verdicts"]
    models, kinds = local_first(sorted(set(df["model"])))
    info = model_info(models)
    names = sorted(set(df["pack"]))
    layout, _ = pack_layout(names)
    current = {p.name: p for p in _all_packs() if p.name in names}

    machine = next((i.get("machine") for m, i in info.items() if kinds[m] == "local" and i.get("machine")), {}) or {}
    snapshot_date = date or datetime.now(UTC).date().isoformat()
    meta = {
        "date": snapshot_date,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "tool_version": __version__,
        # the policy file's location is a local path: only its name goes out
        "policy": {
            **{k: v for k, v in verdict.to_json([], policy)["policy"].items() if k != "source"},
            "file": Path(policy.source).name if getattr(policy, "source", None) else None,
        },
        "machine": {k: machine.get(k) for k in ("chip", "cpu_cores", "gpu_cores", "memory_gb", "os") if machine.get(k)},
        "machine_label": local_machines(info, kinds),
        "counts": {
            "packs": len(names),
            "tasks": sum(len(current[n].tasks) for n in names if n in current),
            "models_local": sum(k == "local" for k in kinds.values()),
            "models_cloud": sum(k == "cloud" for k in kinds.values()),
        },
        "spent_usd": _spent(df, kinds),
        "hidden": hidden,
    }
    pack_list = [
        {
            "name": n,
            "version": current[n].version if n in current else None,
            "fingerprint": current[n].fingerprint() if n in current else None,
            "category": current[n].category if n in current else "",
            "tags": current[n].tags if n in current else [],
            "kind": current[n].kind if n in current else None,
            "tasks": len(current[n].tasks) if n in current else None,
            "templates": len({current[n].group_of(t) for t in current[n].tasks}) if n in current else None,
            "description": current[n].description if n in current else "",
        }
        for n in names
    ]
    known = set(names)
    preset_rows = []
    for p in packs.presets():
        chosen = [n for n in p["packs"] if n in known]
        picks = {
            scope: recommend(rows, chosen, kinds, scope=scope, tolerance_pp=0, threshold=policy.absolute_threshold)
            for scope in ("local", "all")
        }
        preset_rows.append({**p, "packs": chosen, "local": picks["local"], "with_cloud": picks["all"]})
    keep = (
        "pack", "model", "verdict", "reasons", "tasks", "attempts", "passed", "success", "success_low",
        "success_high", "unsafe", "infra", "p95_s", "failures", "more_tasks", "groups", "pack_version",
    )  # fmt: skip
    return {
        "meta.json": meta,
        "models.json": {"models": [_model_entry(m, kinds[m], info.get(m, {})) for m in models]},
        "packs.json": {"packs": pack_list, "categories": layout},
        "verdicts.json": {"verdicts": [{k: v[k] for k in keep if k in v} for v in rows]},
        "presets.json": {"presets": preset_rows},
        "counts.md": _counts_md(rows, layout, models),
    }


def write(out_root: Path, date: str | None = None) -> Path:
    """Write the snapshot to out_root/<date>/ and update out_root/index.json; returns the snapshot folder."""
    files = build(date)
    folder = out_root / files["meta.json"]["date"]
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        text = content if isinstance(content, str) else json.dumps(content, indent=2, ensure_ascii=False) + "\n"
        (folder / name).write_text(text, encoding="utf-8")
    dates = sorted((p.name for p in out_root.iterdir() if (p / "meta.json").is_file()), reverse=True)
    (out_root / "index.json").write_text(
        json.dumps({"latest": dates[0], "snapshots": dates}, indent=2) + "\n", encoding="utf-8"
    )
    return folder
