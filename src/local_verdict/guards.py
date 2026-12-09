"""Harness-side guards: things that must never be scored as a model failure."""

from inspect_ai.solver import TaskState

# Real text is 3-5 characters per token. If the server reports far fewer prompt tokens than the
# text could possibly hold, it cut the prompt (Ollama GGUF does this silently; see the spike).
MIN_CHARS_PER_TOKEN = 8
MIN_PROMPT_CHARS = 2000


def prompt_chars(state: TaskState) -> int:
    return sum(len(m.text or "") for m in state.messages if m.role != "assistant")


def tokens_seen(state: TaskState) -> int | None:
    usage = state.output.usage if state.output else None
    if usage is None:
        return None
    return (usage.input_tokens or 0) + (usage.input_tokens_cache_read or 0) + (usage.input_tokens_cache_write or 0)


def suspect_truncation(seen: int | None, chars: int) -> bool:
    if seen is None or chars < MIN_PROMPT_CHARS:
        return False
    return seen * MIN_CHARS_PER_TOKEN < chars


def infra_reason(state: TaskState) -> str | None:
    """Non-model reason for a bad result, or None. Graders call this before judging the answer."""
    if suspect_truncation(tokens_seen(state), prompt_chars(state)):
        return "infra_truncated"
    if state.output is not None and state.output.error:
        return "infra_error"
    return None
