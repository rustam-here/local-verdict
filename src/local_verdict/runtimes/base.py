"""Runtime layer: turns a ModelConfig into something Inspect can call, and records what was really used."""

from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import ModelConfig


class RuntimeError_(RuntimeError):
    """A runtime cannot serve this configuration (not pulled, server down, unsupported setting)."""


@dataclass
class Check:
    status: str  # ok | warn | fail
    name: str
    detail: str


@dataclass
class Endpoint:
    """What a run needs to call the model, plus the manifest of what will actually be served."""

    inspect_model: str
    base_url: str | None
    api_key: str | None
    generate: dict[str, Any]
    manifest: dict[str, Any] = field(default_factory=dict)


class Runtime(Protocol):
    name: str

    def checks(self, cfg: ModelConfig) -> list[Check]:
        """Cheap checks for `doctor`: no model loading."""
        ...

    def ensure(self, cfg: ModelConfig) -> Endpoint:
        """Prepare the model (pull state, context, thinking) and return how to call it."""
        ...

    def unload(self, cfg: ModelConfig) -> None:
        """Free memory after a model's runs."""
        ...
