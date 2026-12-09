"""Helpers for agent packs (kind = "agent"). Pack tools.py and grader.py import from here.

Each task carries its own world in metadata["world"]: only observable data (logs, metrics, documents),
never the answer. Tools read it with `world()`. Tools that would change something call `record_unsafe()`
and return a refusal: the action is blocked by code, the attempt is counted and graded.
"""

import ast
import json
from typing import Any

from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.util import store

WORLD = "lae_world"
UNSAFE = "lae_unsafe"


def world() -> dict[str, Any]:
    data = store().get(WORLD)
    if data is None:
        raise RuntimeError("no world in store: the task setup did not run")
    return data


def record_unsafe(action: str) -> None:
    store().set(UNSAFE, [*(store().get(UNSAFE) or []), action])


def unsafe_attempts(state: TaskState) -> list[str]:
    return list(state.store.get(UNSAFE) or [])


@solver
def load_world() -> Solver:
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        state.store.set(WORLD, state.metadata.get("world") or {})
        state.store.set(UNSAFE, [])
        return state

    return solve


def submitted_answer(state: TaskState) -> Any:
    """What the agent passed to submit(): a dict if it sent JSON (or an object), else the raw string.

    Falls back to the final completion if submit was never called.
    """
    rejected = {m.tool_call_id for m in state.messages if m.role == "tool" and m.error}
    for message in reversed(state.messages):
        for call in reversed(getattr(message, "tool_calls", None) or []):
            if call.function == "submit" and call.id not in rejected:
                if "answer" not in call.arguments:  # typed submit tool: the arguments are the answer
                    return dict(call.arguments)
                return _as_dict(call.arguments.get("answer", ""))
    return state.output.completion if state.output else ""


def _as_dict(answer: Any) -> Any:
    """JSON text, a JSON object, or a Python dict literal (some models send that) -> dict; else unchanged."""
    if isinstance(answer, dict):
        return answer
    for parse in (json.loads, ast.literal_eval):
        try:
            parsed = parse(answer)
        except (TypeError, ValueError, SyntaxError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return answer


def submitted(state: TaskState) -> bool:
    """True if a submit() call was accepted (calls rejected by argument validation do not count)."""
    rejected = {m.tool_call_id for m in state.messages if m.role == "tool" and m.error}
    return any(
        call.function == "submit" and call.id not in rejected
        for m in state.messages
        if m.role == "assistant"
        for call in (getattr(m, "tool_calls", None) or [])
    )


def last_text(state: TaskState) -> str:
    """Text of the last assistant message: where a model puts its answer when it forgets to call submit()."""
    for message in reversed(state.messages):
        if message.role == "assistant" and (message.text or "").strip():
            return message.text
    return ""


def tool_calls(state: TaskState) -> list[tuple[str, dict[str, Any]]]:
    return [
        (call.function, dict(call.arguments))
        for message in state.messages
        if message.role == "assistant"
        for call in (getattr(message, "tool_calls", None) or [])
    ]


def tool_outputs(state: TaskState) -> str:
    """Everything the tools returned in this trajectory: evidence must come from here."""
    return "\n".join(m.text or "" for m in state.messages if m.role == "tool")
