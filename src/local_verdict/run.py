"""Run packs against model configurations.

Layout: <logs>/<run_id>/manifest.json and <logs>/<run_id>/<model_id>/*.eval (one Inspect eval set per
model, so a model is loaded once and an interrupted run resumes with `--resume <run_id>`).
"""

import json
import re
import secrets
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from inspect_ai import eval_set
from inspect_ai.log import EvalLog, list_eval_logs, read_eval_log
from inspect_ai.model import GenerateConfig, get_model

from . import runtimes
from .config import ModelConfig, Settings
from .packs import Pack
from .sysinfo import snapshot

SMOKE_TASKS = 5
RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")


class RunError(RuntimeError):
    pass


@dataclass
class ModelOutcome:
    model_id: str
    status: str  # done | skipped | failed
    detail: str = ""
    logs: list[EvalLog] = field(default_factory=list)


# rough output per sample: thinking models write more; agent tasks resend the conversation every turn
OUT_TOKENS = 1500
AGENT_TURN_FACTOR = 6


def estimate_cost(cfg: ModelConfig, packs: list[Pack], smoke: bool, epochs: int, tasks: int | None = None) -> float:
    """A rough upper estimate in USD, from prompt lengths (about 3.5 characters per token)."""
    if not (cfg.price_in or cfg.price_out):
        return 0.0
    total_in = total_out = 0.0
    for p in packs:
        chosen = p.tasks[: SMOKE_TASKS if smoke else (tasks or len(p.tasks))]
        for t in chosen:
            chars = len(t["input"]) + len(p.system) + sum((p.path / f).stat().st_size for f in t.get("files", []))
            factor = AGENT_TURN_FACTOR if p.kind == "agent" else 1
            total_in += chars / 3.5 * factor * epochs
            total_out += OUT_TOKENS * (factor / 2 if factor > 1 else 1) * epochs
    return (total_in * cfg.price_in + total_out * cfg.price_out) / 1e6


def spent(cfg: ModelConfig, logs: list[EvalLog]) -> float:
    """USD spent by these logs, from the token usage Inspect recorded (cache reads at 10%, writes at 125%)."""
    total = 0.0
    for log in logs:
        for u in (log.stats.model_usage if log.stats else {}).values():
            cache = 1.25 * (u.input_tokens_cache_write or 0) + 0.1 * (u.input_tokens_cache_read or 0)
            tokens_in = u.input_tokens + cache
            total += (tokens_in * cfg.price_in + u.output_tokens * cfg.price_out) / 1e6
    return total


def lock_paid_logs(model_dir: Path) -> None:
    """Paid results cost money to redo: once a cloud run is complete its logs become read-only.

    Nothing in this tool deletes logs; every run writes into its own folder. This guards against
    accidents outside the tool (an editor, a script, `rm` without -f asks first).
    """
    for f in model_dir.rglob("*"):
        if f.is_file():
            f.chmod(0o444)


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def guard_private(packs: list[Pack], cfg: ModelConfig, allow_cloud_private: bool) -> None:
    private = [p.name for p in packs if p.private]
    if private and not cfg.is_local and not allow_cloud_private:
        raise RunError(
            f"{cfg.id} is a cloud model; private packs {private} never leave this machine "
            f"(override: --allow-cloud-private)"
        )


def write_manifest(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def run(
    settings: Settings,
    model_ids: list[str],
    packs: list[Pack],
    logs_root: Path,
    *,
    smoke: bool = False,
    epochs: int | None = None,
    run_id: str | None = None,
    allow_cloud_private: bool = False,
    display: str = "plain",
    tasks_per_pack: int | None = None,
    budget: float | None = None,
) -> tuple[str, list[ModelOutcome]]:
    """budget: USD per cloud model, checked after each pack; the run stops before the next pack once it is spent."""
    cfgs = [settings.get(m) for m in model_ids]
    for cfg in cfgs:
        guard_private(packs, cfg, allow_cloud_private)

    if run_id is not None:
        if not RUN_ID.match(run_id):
            raise RunError(f"not a run id: '{run_id}' (expected like 20261201-220901-7a47)")
        if not (logs_root / run_id / "manifest.json").is_file():
            raise RunError(f"no run '{run_id}' in {logs_root}")
    run_id = run_id or new_run_id()
    run_dir = logs_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = run_dir / "manifest.json"
    manifest: dict[str, Any] = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {"run_id": run_id, "started": datetime.now(UTC).isoformat(), "models": {}}
    )
    epochs = 1 if smoke else (epochs or int(settings.defaults.get("epochs", 3)))
    manifest.update(
        {
            "argv": sys.argv,
            "smoke": smoke,
            "epochs": epochs,
            "tasks_per_pack": SMOKE_TASKS if smoke else tasks_per_pack,
            "budget_usd": budget,
            "machine": snapshot(logs_root),
            "packs": {
                p.name: {
                    "version": p.version,
                    "fingerprint": p.fingerprint(),
                    "tasks": len(p.tasks),
                    "visibility": p.visibility,
                }
                for p in packs
            },
            "config_file": str(settings.path),
        }
    )
    write_manifest(manifest_path, manifest)

    outcomes: list[ModelOutcome] = []
    for cfg in cfgs:
        rt = runtimes.for_config(cfg)
        try:
            endpoint = rt.ensure(cfg)
        except (runtimes.RuntimeError_, ValueError) as e:
            outcomes.append(ModelOutcome(cfg.id, "skipped", str(e)))
            manifest["models"][cfg.id] = {"skipped": str(e)}
            write_manifest(manifest_path, manifest)
            continue
        manifest["models"][cfg.id] = {
            "config": cfg.__dict__,
            "served": endpoint.manifest,
            "inspect_model": endpoint.inspect_model,
            "generate": endpoint.generate,
        }
        write_manifest(manifest_path, manifest)

        capabilities = set(endpoint.manifest.get("capabilities", []))

        def needs(p: Pack) -> set[str]:  # agent packs call tools, so they need tool support too
            return set(p.requires) | ({"tools"} if p.kind == "agent" else set())

        runnable = [p for p in packs if needs(p) <= capabilities]
        for p in packs:
            if p not in runnable:
                manifest["models"][cfg.id].setdefault("skipped_packs", {})[p.name] = (
                    f"needs {sorted(needs(p) - capabilities)}"
                )
        write_manifest(manifest_path, manifest)
        if not runnable:
            outcomes.append(ModelOutcome(cfg.id, "skipped", "no pack matches the model's capabilities"))
            continue
        model = get_model(
            endpoint.inspect_model,
            base_url=endpoint.base_url,
            api_key=endpoint.api_key,
            config=GenerateConfig(**endpoint.generate),
        )
        limit = SMOKE_TASKS if smoke else tasks_per_pack
        tasks = [p.to_task(limit=limit) for p in runnable]
        # a paid model runs pack by pack so the budget can be checked in between; local models in one go
        batches = [[t] for t in tasks] if (budget and not cfg.is_local) else [tasks]
        try:
            ok, logs, cost = True, [], 0.0
            for batch in batches:
                if budget and cost >= budget:
                    ok = False
                    manifest["models"][cfg.id]["stopped"] = f"budget ${budget:.2f} spent (${cost:.2f})"
                    write_manifest(manifest_path, manifest)
                    break
                batch_ok, batch_logs = eval_set(
                    batch,
                    model=model,
                    log_dir=str(run_dir / cfg.id),
                    epochs=epochs,
                    max_tasks=1,
                    max_samples=1 if cfg.is_local else 4,
                    display=display,
                    retry_attempts=3,
                    # flush every sample: an overnight run killed hard keeps what it finished
                    log_buffer=1,
                    log_dir_allow_dirty=True,
                )
                ok, logs = ok and batch_ok, logs + batch_logs
                if not cfg.is_local:
                    cost = spent(cfg, logs)
                    manifest["models"][cfg.id]["spent_usd"] = round(cost, 4)
                    write_manifest(manifest_path, manifest)
            if ok and not cfg.is_local:
                lock_paid_logs(run_dir / cfg.id)
            detail = manifest["models"][cfg.id].get("stopped") or ("" if ok else "some tasks failed")
            outcomes.append(ModelOutcome(cfg.id, "done" if ok else "failed", detail, logs))
        except Exception as e:  # noqa: BLE001 - one model must not stop the others
            outcomes.append(ModelOutcome(cfg.id, "failed", f"{type(e).__name__}: {e}"))
        finally:
            rt.unload(cfg)

    manifest["finished"] = datetime.now(UTC).isoformat()
    write_manifest(manifest_path, manifest)
    return run_id, outcomes


def summarize(run_dir: Path) -> list[dict[str, Any]]:
    """Raw counts per model x pack from the latest complete log of each task. Infra results are excluded."""
    rows = []
    for model_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
        latest: dict[str, EvalLog] = {}
        for info in list_eval_logs(str(model_dir)):
            log = read_eval_log(info)
            task = log.eval.task
            # an interrupted run leaves a `started` log next to the resumed one: prefer success, then newest
            if task not in latest or (log.status == "success" and latest[task].status != "success"):
                latest[task] = log
        for task, log in sorted(latest.items()):
            samples = log.samples or []
            scores = [next(iter(s.scores.values())) for s in samples if s.scores]
            infra = [s for s in scores if (s.metadata or {}).get("infra")]
            counted = [s for s in scores if not (s.metadata or {}).get("infra")]
            failures: dict[str, int] = {}
            for s in counted:
                if s.value != "C":
                    key = (s.metadata or {}).get("failure") or "unknown"
                    failures[key] = failures.get(key, 0) + 1
            times = sorted(s.total_time for s in samples if s.total_time)
            rows.append(
                {
                    "model": model_dir.name,
                    "pack": task,
                    "status": log.status,
                    "passed": sum(1 for s in counted if s.value == "C"),
                    "counted": len(counted),
                    "infra": len(infra),
                    "failures": failures,
                    "median_s": round(times[len(times) // 2], 1) if times else None,
                }
            )
    return rows
