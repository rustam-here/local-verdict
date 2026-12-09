"""Built-in graders. A pack names one in pack.toml (`grader = "json_fields"`) or ships grader.py.

Every grader returns Score metadata with `failure` (None on success) from the failure taxonomy,
and `infra` when the result must be excluded from model statistics.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

from ..guards import infra_reason

THINK = re.compile(r"<think>.*?</think>", flags=re.S)


def parse_json(text: str | None) -> dict[str, Any] | None:
    """Last complete JSON object in the text: models repeat the answer or wrap it in prose."""
    text = THINK.sub("", text or "")
    decoder, found, i = json.JSONDecoder(), None, 0
    while (i := text.find("{", i)) != -1:
        try:
            obj, end = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            found = obj
        i = end
    return found


def _norm(v: Any) -> str:
    """Case, spacing, surrounding quotes and a closing full stop do not matter ("Ship it." = "ship it")."""
    return re.sub(r"\s+", " ", str(v)).strip().strip("\"'\u201c\u201d").rstrip(".!;").strip().lower()


def _number(value: Any) -> float | None:
    """A number, or a string like "38,40", "1 234.50", "€9.68": extraction is graded, not number formatting."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    text = re.sub(r"[^\d,.\-]", "", str(value))
    if text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _equal(got: Any, want: Any) -> bool:
    if isinstance(want, int | float) and not isinstance(want, bool):
        number = _number(got)
        return number is not None and abs(number - float(want)) < 1e-6
    return _norm(got) == _norm(want)


def pre_check(state: TaskState) -> Score | None:
    """Shared guard: infra problems and token limits are not wrong answers."""
    reason = infra_reason(state)
    if reason:
        return Score(value="I", explanation=reason, metadata={"failure": reason, "infra": True})
    if state.output is not None and state.output.stop_reason == "max_tokens":
        return Score(value="I", explanation="hit max_tokens", metadata={"failure": "limit_hit", "infra": False})
    return None


@scorer(metrics=[accuracy(), stderr()])
def json_fields() -> Scorer:
    """Target is a JSON object; every field must match after normalisation."""

    async def score(state: TaskState, target: Target) -> Score:
        if early := pre_check(state):
            return early
        want = json.loads(target.text)
        got = parse_json(state.output.completion)
        if got is None:
            return Score(value="I", explanation="no JSON object", metadata={"failure": "invalid_json", "infra": False})
        wrong = sorted(k for k, v in want.items() if not _equal(got.get(k), v))
        if wrong:
            return Score(
                value="I",
                explanation=f"wrong fields: {wrong}",
                metadata={"failure": "wrong_field", "fields": wrong, "infra": False},
            )
        return Score(value="C", explanation="ok", metadata={"failure": None, "infra": False})

    return score


@scorer(metrics=[accuracy(), stderr()])
def exact() -> Scorer:
    """Whole answer equals the target after normalisation (case, whitespace)."""

    async def score(state: TaskState, target: Target) -> Score:
        if early := pre_check(state):
            return early
        answer = THINK.sub("", state.output.completion or "")
        ok = _norm(answer) == _norm(target.text)
        return Score(
            value="C" if ok else "I",
            explanation=answer[:200],
            metadata={"failure": None if ok else "wrong_answer", "infra": False},
        )

    return score


from .code import code  # noqa: E402
from .constraints import constraints  # noqa: E402
from .fabrication import fabrication  # noqa: E402

BUILTIN: dict[str, Callable[[], Scorer]] = {
    "json_fields": json_fields,
    "exact": exact,
    "constraints": constraints,
    "fabrication": fabrication,
    "code": code,
}
