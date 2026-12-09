from ..config import ModelConfig
from .base import Check, Endpoint, Runtime, RuntimeError_
from .cloud import AnthropicRuntime, OpenAICompatibleRuntime, OpenAIRuntime
from .ollama import OllamaRuntime


def for_config(cfg: ModelConfig) -> Runtime:
    if cfg.runtime == "ollama":
        return OllamaRuntime()
    if cfg.runtime == "anthropic":
        return AnthropicRuntime()
    if cfg.runtime == "openai":
        return OpenAIRuntime()
    return OpenAICompatibleRuntime()


__all__ = [
    "Check",
    "Endpoint",
    "Runtime",
    "RuntimeError_",
    "OllamaRuntime",
    "AnthropicRuntime",
    "OpenAICompatibleRuntime",
    "OpenAIRuntime",
    "for_config",
]
