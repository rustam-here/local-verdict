"""Cloud and generic OpenAI-compatible runtimes."""

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Any

from ..config import ModelConfig
from .base import Check, Endpoint, RuntimeError_


def env_has(name: str) -> bool:
    """True if the variable is set in the environment or in ./.env. Never returns the value."""
    if os.environ.get(name):
        return True
    env = Path.cwd() / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and value.strip():
                return True
    return False


class AnthropicRuntime:
    """Claude. Current models reject temperature/top_p, so no sampling params are sent."""

    name = "anthropic"

    def checks(self, cfg: ModelConfig) -> list[Check]:
        if env_has("ANTHROPIC_API_KEY"):
            return [Check("ok", cfg.id, f"{cfg.model}, key present")]
        return [Check("warn", cfg.id, "ANTHROPIC_API_KEY not set: this configuration will be skipped")]

    def ensure(self, cfg: ModelConfig) -> Endpoint:
        if not env_has("ANTHROPIC_API_KEY"):
            raise RuntimeError_(f"{cfg.id}: ANTHROPIC_API_KEY not set")
        generate: dict[str, Any] = {}
        if cfg.thinking not in ("off", "default"):
            generate["reasoning_effort"] = cfg.thinking
        return Endpoint(
            inspect_model=f"anthropic/{cfg.model}",
            base_url=None,
            api_key=None,
            generate=generate,
            manifest={
                "runtime": "anthropic",
                "model": cfg.model,
                "thinking": cfg.thinking,
                "tier": cfg.tier,
                "capabilities": ["completion", "tools", "vision"],
            },
        )

    def unload(self, cfg: ModelConfig) -> None:
        return None


class OpenAIRuntime:
    """OpenAI API. Current models are reasoning models: `thinking` maps to reasoning effort (some reject "none")."""

    name = "openai"

    def checks(self, cfg: ModelConfig) -> list[Check]:
        if env_has("OPENAI_API_KEY"):
            return [Check("ok", cfg.id, f"{cfg.model}, key present")]
        return [Check("warn", cfg.id, "OPENAI_API_KEY not set: this configuration will be skipped")]

    def ensure(self, cfg: ModelConfig) -> Endpoint:
        if not env_has("OPENAI_API_KEY"):
            raise RuntimeError_(f"{cfg.id}: OPENAI_API_KEY not set")
        generate: dict[str, Any] = {}
        if cfg.thinking != "default":
            generate["reasoning_effort"] = "none" if cfg.thinking == "off" else cfg.thinking
        return Endpoint(
            inspect_model=f"openai/{cfg.model}",
            base_url=None,
            api_key=None,
            generate=generate,
            manifest={
                "runtime": "openai",
                "model": cfg.model,
                "thinking": cfg.thinking,
                "tier": cfg.tier,
                "capabilities": ["completion", "tools", "vision"],
            },
        )

    def unload(self, cfg: ModelConfig) -> None:
        return None


class OpenAICompatibleRuntime:
    """llama-server, mlx-lm server, LM Studio: anything with /v1/chat/completions."""

    name = "openai-compatible"

    def _models(self, cfg: ModelConfig) -> list[str]:
        url = cfg.base_url.rstrip("/") + "/models"
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                return [m.get("id") for m in json.loads(resp.read()).get("data", [])]
        except Exception as e:  # noqa: BLE001 - any failure means "not reachable"
            raise RuntimeError_(f"{cfg.id}: {url} not reachable: {e}") from None

    def checks(self, cfg: ModelConfig) -> list[Check]:
        try:
            served = self._models(cfg)
        except RuntimeError_ as e:
            return [Check("fail", cfg.id, str(e))]
        if cfg.model not in served:
            return [Check("warn", cfg.id, f"server lists {served}, not {cfg.model}")]
        return [Check("ok", cfg.id, f"{cfg.model} at {cfg.base_url}; context is set when the server starts")]

    def ensure(self, cfg: ModelConfig) -> Endpoint:
        served = self._models(cfg)
        slug = re.sub(r"[^a-z0-9]+", "-", cfg.id.lower())
        return Endpoint(
            inspect_model=f"openai-api/{slug}/{cfg.model}",
            base_url=cfg.base_url,
            api_key=os.environ.get("LOCAL_VERDICT_OPENAI_COMPAT_KEY", "none"),
            generate={"temperature": 0, "seed": 7},
            manifest={
                "runtime": "openai-compatible",
                "model": cfg.model,
                "base_url": cfg.base_url,
                "served_models": served,
                "context_requested": cfg.context,
                "context_enforced": None,
                "thinking": cfg.thinking,
            },
        )

    def unload(self, cfg: ModelConfig) -> None:
        return None
