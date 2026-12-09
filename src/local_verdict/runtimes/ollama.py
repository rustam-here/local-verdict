"""Ollama runtime.

Measured in the spike (ollama 0.40.18) and handled here:
- The OpenAI-compatible endpoint ignores per-request num_ctx; context is set by a derived model.
- GGUF (llama.cpp) models silently truncate prompts above the context; MLX models do not enforce
  num_ctx at all. The manifest records which one applies; the harness checks prompt length itself.
- Inspect's `ollama/` provider drops reasoning_effort="none", so thinking cannot be switched off
  through it. We call Ollama through the generic `openai-api` provider instead.
- One tag is not one artifact: digest, format, quantization and engine go into the manifest.
"""

import contextlib
import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ..config import ConfigError, ModelConfig
from .base import Check, Endpoint, RuntimeError_

Transport = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]

# Families that cannot switch thinking off (minimum effort is low).
ALWAYS_THINKING = {"gpt-oss"}


def default_host(value: str | None = None) -> str:
    """OLLAMA_HOST as Ollama itself reads it: scheme and port are optional (default http, 11434)."""
    host = (value if value is not None else os.environ.get("OLLAMA_HOST", "")).strip() or "127.0.0.1"
    parsed = urlsplit(host if "://" in host else f"http://{host}")
    hostname = parsed.hostname or "127.0.0.1"
    if hostname == "0.0.0.0":  # a bind address, not a destination
        hostname = "127.0.0.1"
    if ":" in hostname:  # IPv6 literal
        hostname = f"[{hostname}]"
    return f"{parsed.scheme or 'http'}://{hostname}:{parsed.port or 11434}"


def http_transport(base: str, timeout: float = 900) -> Transport:
    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            base + path, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError_(f"ollama {method} {path}: HTTP {e.code} {e.read()[:200]!r}") from None
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            raise RuntimeError_(f"ollama not reachable at {base}: {e}") from None
        return json.loads(raw or b"{}")

    return call


def derived_name(model: str, context: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")
    return f"lae-{slug}-ctx{context}"


def effort_for(thinking: str) -> str | None:
    return {"off": "none", "default": None}.get(thinking, thinking)


class OllamaRuntime:
    name = "ollama"

    def __init__(self, host: str | None = None, transport: Transport | None = None):
        self.host = (host or default_host()).rstrip("/")
        self.call = transport or http_transport(self.host)

    # ---------------------------------------------------------------- queries
    def version(self) -> str:
        return self.call("GET", "/api/version", None).get("version", "?")

    def installed(self) -> dict[str, dict[str, Any]]:
        return {m["name"]: m for m in self.call("GET", "/api/tags", None).get("models", [])}

    def show(self, model: str) -> dict[str, Any]:
        return self.call("POST", "/api/show", {"model": model})

    def loaded(self) -> dict[str, dict[str, Any]]:
        return {m["name"]: m for m in self.call("GET", "/api/ps", None).get("models", [])}

    @staticmethod
    def _tag(model: str) -> str:
        return model if ":" in model else f"{model}:latest"

    def describe(self, cfg: ModelConfig) -> dict[str, Any]:
        tags = self.installed()
        tag = self._tag(cfg.model)
        if tag not in tags:
            raise RuntimeError_(f"{cfg.model} is not pulled (run: ollama pull {cfg.model})")
        info = self.show(cfg.model)
        details = info.get("details", {})
        family = details.get("family", "")
        fmt = details.get("format", "")
        engine = details.get("runner") or ("mlx" if fmt == "safetensors" else "llamacpp")
        model_info = info.get("model_info", {}) or {}
        n_ctx_train = next((v for k, v in model_info.items() if k.endswith(".context_length")), None)
        return {
            "runtime": "ollama",
            "ollama_version": self.version(),
            "model": cfg.model,
            "digest": tags[tag].get("digest"),
            "size_bytes": tags[tag].get("size"),
            "family": family,
            "format": fmt,
            "quantization": details.get("quantization_level"),
            "parameter_size": details.get("parameter_size"),
            "engine": engine,
            "capabilities": info.get("capabilities", []),
            "n_ctx_train": n_ctx_train,
            "context_requested": cfg.context,
            "context_enforced": engine != "mlx",
            "thinking": cfg.thinking,
        }

    # ---------------------------------------------------------------- Runtime protocol
    def validate(self, cfg: ModelConfig, desc: dict[str, Any]) -> None:
        if cfg.thinking == "off" and desc["family"] in ALWAYS_THINKING:
            raise ConfigError(f'[models.{cfg.id}] {desc["family"]} cannot switch thinking off; use thinking = "low"')
        if cfg.thinking not in ("off", "default") and "thinking" not in desc["capabilities"]:
            raise ConfigError(f'[models.{cfg.id}] {cfg.model} has no thinking capability; use thinking = "off"')
        if desc["n_ctx_train"] and cfg.context > desc["n_ctx_train"]:
            raise ConfigError(f"[models.{cfg.id}] context {cfg.context} > model limit {desc['n_ctx_train']}")
        if "tools" not in desc["capabilities"]:
            # Not fatal: generate-only packs still work. Agent packs check this themselves.
            desc["warning"] = "model does not declare tool support"

    def checks(self, cfg: ModelConfig) -> list[Check]:
        try:
            desc = self.describe(cfg)
        except RuntimeError_ as e:
            return [Check("fail", cfg.id, str(e))]
        try:
            self.validate(cfg, desc)
        except ConfigError as e:
            return [Check("fail", cfg.id, str(e))]
        out = [
            Check(
                "ok",
                cfg.id,
                f"{desc['format']} {desc['quantization']} on {desc['engine']}, "
                f"{(desc['size_bytes'] or 0) / 1e9:.1f} GB, thinking={cfg.thinking}, context={cfg.context}",
            )
        ]
        if not desc["context_enforced"]:
            out.append(
                Check(
                    "warn",
                    cfg.id,
                    "MLX engine does not enforce context: long prompts are not cut, they use more memory",
                )
            )
        if desc.get("warning"):
            out.append(Check("warn", cfg.id, desc["warning"]))
        return out

    def ensure(self, cfg: ModelConfig) -> Endpoint:
        desc = self.describe(cfg)
        self.validate(cfg, desc)
        derived = derived_name(cfg.model, cfg.context)
        self.call(
            "POST",
            "/api/create",
            {"model": derived, "from": cfg.model, "parameters": {"num_ctx": cfg.context}, "stream": False},
        )
        desc["served_as"] = derived
        generate: dict[str, Any] = {"temperature": 0, "seed": 7}
        effort = effort_for(cfg.thinking)
        if effort:
            generate["reasoning_effort"] = effort
        return Endpoint(
            inspect_model=f"openai-api/ollama/{derived}",
            base_url=f"{self.host}/v1",
            api_key="ollama",
            generate=generate,
            manifest=desc,
        )

    def unload(self, cfg: ModelConfig) -> None:
        for name in (derived_name(cfg.model, cfg.context), cfg.model):
            with contextlib.suppress(RuntimeError_):
                self.call("POST", "/api/generate", {"model": name, "keep_alive": 0})
