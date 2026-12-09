"""Model configurations from models.toml.

One entry = one configuration under test. Thinking on and off are different configurations,
so they get different ids.
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import find_config

RUNTIMES = {"ollama", "openai-compatible", "anthropic", "openai"}
CLOUD = {"anthropic", "openai"}
THINKING = {"off", "low", "medium", "high", "default"}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ModelConfig:
    id: str
    runtime: str
    model: str
    context: int = 16384
    thinking: str = "off"
    base_url: str | None = None
    tier: str = "local"  # local | cloud-cheap | cloud-reference
    params: dict[str, Any] = field(default_factory=dict)
    price_in: float = 0.0  # USD per 1M input tokens (cloud), for the cost estimate before a run
    price_out: float = 0.0
    # provider facts for the record and the UI (cloud models); not used to run anything
    context_window: int | None = None
    max_output: int | None = None
    about: str = ""
    facts_source: str = ""

    @property
    def is_local(self) -> bool:
        return self.runtime not in CLOUD


@dataclass(frozen=True)
class Settings:
    path: Path
    models: dict[str, ModelConfig]
    defaults: dict[str, Any]

    def get(self, model_id: str) -> ModelConfig:
        try:
            return self.models[model_id]
        except KeyError:
            known = ", ".join(sorted(self.models)) or "none"
            raise ConfigError(f"unknown model id '{model_id}' (known: {known})") from None


def _model(model_id: str, raw: dict[str, Any], defaults: dict[str, Any]) -> ModelConfig:
    known = {
        "runtime",
        "model",
        "context",
        "thinking",
        "base_url",
        "tier",
        "params",
        "price_in",
        "price_out",
        "context_window",
        "max_output",
        "about",
        "facts_source",
    }
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"[models.{model_id}] unknown keys: {', '.join(sorted(unknown))}")
    for key in ("runtime", "model"):
        if key not in raw:
            raise ConfigError(f"[models.{model_id}] missing '{key}'")
    runtime = raw["runtime"]
    if runtime not in RUNTIMES:
        raise ConfigError(f"[models.{model_id}] runtime must be one of {sorted(RUNTIMES)}, got '{runtime}'")
    thinking = raw.get("thinking", defaults.get("thinking", "off"))
    if thinking not in THINKING:
        raise ConfigError(f"[models.{model_id}] thinking must be one of {sorted(THINKING)}, got '{thinking}'")
    context = int(raw.get("context", defaults.get("context", 16384)))
    if context < 2048:
        raise ConfigError(f"[models.{model_id}] context {context} is too small")
    if runtime == "openai-compatible" and not raw.get("base_url"):
        raise ConfigError(f"[models.{model_id}] openai-compatible runtime needs base_url")
    return ModelConfig(
        id=model_id,
        runtime=runtime,
        model=raw["model"],
        context=context,
        thinking=thinking,
        base_url=raw.get("base_url"),
        tier=raw.get("tier", "local" if runtime not in CLOUD else "cloud-reference"),
        params=dict(raw.get("params", {})),
        price_in=float(raw.get("price_in", 0.0)),
        price_out=float(raw.get("price_out", 0.0)),
        context_window=raw.get("context_window"),
        max_output=raw.get("max_output"),
        about=raw.get("about", ""),
        facts_source=raw.get("facts_source", ""),
    )


def parse(text: str, path: Path = Path("<string>")) -> Settings:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None
    defaults = dict(data.get("defaults", {}))
    models = {mid: _model(mid, raw, defaults) for mid, raw in data.get("models", {}).items()}
    return Settings(path=path, models=models, defaults=defaults)


def load(explicit: str | None = None) -> Settings:
    path = find_config("models.toml", explicit)
    return parse(path.read_text(encoding="utf-8"), path)
