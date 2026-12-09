"""`doctor`: everything that would silently spoil a run, checked before it starts."""

import os
import platform
import shutil
from importlib.metadata import version
from pathlib import Path

import psutil

from . import runtimes
from .config import Settings
from .runtimes.base import Check
from .sysinfo import on_ac_power

PINNED_INSPECT = "0.3.292"


def system_checks(data_dir: Path) -> list[Check]:
    out = []
    py = platform.python_version()
    out.append(Check("ok" if py.startswith("3.12.") else "warn", "python", py))
    iv = version("inspect-ai")
    out.append(
        Check(
            "ok" if iv == PINNED_INSPECT else "warn",
            "inspect-ai",
            iv if iv == PINNED_INSPECT else f"{iv}, tested with {PINNED_INSPECT}",
        )
    )
    mem = psutil.virtual_memory().total / 2**30
    out.append(
        Check("ok", "memory", f"{mem:.0f} GB total, {psutil.virtual_memory().available / 2**30:.0f} GB available")
    )
    free = shutil.disk_usage(data_dir).free / 1e9
    out.append(Check("ok" if free > 20 else "warn", "disk", f"{free:.0f} GB free at {data_dir}"))
    ac = on_ac_power()
    if ac is not None:
        out.append(
            Check("ok" if ac else "warn", "power", "AC" if ac else "on battery: long runs will be slower and may sleep")
        )
    return out


def ollama_checks(rt: runtimes.OllamaRuntime) -> list[Check]:
    try:
        v = rt.version()
    except runtimes.RuntimeError_ as e:
        return [Check("fail", "ollama", f"{e} (start it: ollama serve)")]
    out = [Check("ok", "ollama", f"{v} at {rt.host}")]
    ctx = os.environ.get("OLLAMA_CONTEXT_LENGTH")
    if ctx and int(ctx) > 32768:
        out.append(
            Check(
                "warn",
                "ollama env",
                f"OLLAMA_CONTEXT_LENGTH={ctx}: models loaded outside this tool reserve "
                f"that much memory; runs here set context per configuration",
            )
        )
    loaded = rt.loaded()
    if loaded:
        names = ", ".join(f"{n} ({m.get('size_vram', 0) / 1e9:.1f} GB)" for n, m in loaded.items())
        out.append(Check("warn", "ollama loaded", f"already in memory: {names}; runs unload between models"))
    return out


def model_checks(settings: Settings, model_ids: list[str] | None = None) -> list[Check]:
    out: list[Check] = []
    total_gb = psutil.virtual_memory().total / 1e9
    for cfg in (settings.get(m) for m in (model_ids or list(settings.models))):
        rt = runtimes.for_config(cfg)
        checks = rt.checks(cfg)
        out.extend(checks)
        if cfg.runtime == "ollama" and checks and checks[0].status == "ok":
            size = (
                runtimes.OllamaRuntime().installed().get(cfg.model if ":" in cfg.model else f"{cfg.model}:latest") or {}
            ).get("size", 0) / 1e9
            if size > 0.6 * total_gb:
                out.append(
                    Check(
                        "warn",
                        cfg.id,
                        f"{size:.1f} GB weights on a {total_gb:.0f} GB machine: expect swapping with long contexts",
                    )
                )
    return out


def deep_checks(settings: Settings, model_ids: list[str]) -> list[Check]:
    """Load each local Ollama model once and compare the context it really got with the requested one."""
    out = []
    rt = runtimes.OllamaRuntime()
    for cfg in (settings.get(m) for m in model_ids):
        if cfg.runtime != "ollama":
            continue
        try:
            endpoint = rt.ensure(cfg)
            served = endpoint.manifest["served_as"]
            rt.call(
                "POST",
                "/api/generate",
                {"model": served, "prompt": "OK", "stream": False, "options": {"num_predict": 1}},
            )
            got = rt.loaded().get(f"{served}:latest", {})
            ctx, gb = got.get("context_length"), got.get("size_vram", 0) / 1e9
            if not endpoint.manifest["context_enforced"]:
                out.append(
                    Check("warn", cfg.id, f"loaded {gb:.1f} GB; MLX reports context {ctx} but does not enforce it")
                )
            elif ctx == cfg.context:
                out.append(Check("ok", cfg.id, f"loaded {gb:.1f} GB with context {ctx}"))
            else:
                out.append(Check("fail", cfg.id, f"asked for context {cfg.context}, server loaded {ctx}"))
        except (runtimes.RuntimeError_, ValueError) as e:
            out.append(Check("fail", cfg.id, str(e)))
        finally:
            rt.unload(cfg)
    return out
