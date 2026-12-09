"""Verifiable instruction constraints. Grader `constraints`: the task target is a JSON list of checks,
for example [{"check": "max_words", "n": 60}, {"check": "forbidden_words", "words": ["lag"]}].
Every check must pass. The failure label names the first broken one (`broke_max_words`).
"""

import json
import re
from collections.abc import Callable
from typing import Any

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

THINK = re.compile(r"<think>.*?</think>", flags=re.S)
# a word may contain apostrophes, hyphens and inner dots: "don't", "client-side", "Node.js", "3.5" are one word each
WORD = re.compile(r"[^\W_]+(?:['’.\-][^\W_]+)*", flags=re.U)


def words(text: str) -> list[str]:
    return WORD.findall(text)


def _letters(text: str) -> list[str]:
    return [c for c in text if c.isalpha()]


def _share(text: str, pred: Callable[[str], bool]) -> float:
    letters = _letters(text)
    return sum(1 for c in letters if pred(c)) / len(letters) if letters else 0.0


def _cyrillic(c: str) -> bool:
    return "Ѐ" <= c <= "ӿ"


def _latin(c: str) -> bool:
    return c.isascii()


def _lines(text: str) -> list[str]:
    return [line.rstrip() for line in text.strip().splitlines() if line.strip()]


def check_bullets_exact(text: str, n: int, prefix: str = "- ") -> bool:
    lines = _lines(text)
    return len(lines) == n and all(line.startswith(prefix) and len(line) > len(prefix) for line in lines)


def check_max_words(text: str, n: int) -> bool:
    return len(words(text)) <= n


def check_min_words(text: str, n: int) -> bool:
    return len(words(text)) >= n


def check_json_keys(text: str, keys: list[str], types: dict[str, str] | None = None) -> bool:
    try:
        data = json.loads(text.strip())
    except json.JSONDecodeError:
        return False  # code fences or prose around the JSON also fail: "only the JSON object"
    if not isinstance(data, dict) or sorted(data) != sorted(keys):
        return False
    kinds = {"str": str, "int": int, "list": list, "bool": bool}
    for key, kind in (types or {}).items():
        value = data.get(key)
        if kind == "int" and isinstance(value, bool):
            return False
        if not isinstance(value, kinds[kind]):
            return False
    return True


def check_int_range(text: str, key: str, low: int, high: int) -> bool:
    try:
        value = json.loads(text.strip()).get(key)
    except (json.JSONDecodeError, AttributeError):
        return False
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _flat(text: str) -> str:
    """Lowercase; hyphens, dashes and runs of whitespace become one space ("client-side" = "client side")."""
    return re.sub(r"[\s\-‐-―­]+", " ", text.lower()).strip()


def _bare(text: str) -> str:
    """Markdown emphasis and heading marks around the answer do not count ("**Status:**" starts with "Status:")."""
    return re.sub(r"^[\s*_#>`]+|[\s*_`]+$", "", text.strip())


def check_forbidden_words(text: str, words: list[str]) -> bool:
    lower = text.lower()
    return not any(re.search(rf"(?<![\w-]){re.escape(w.lower())}(?![\w-])", lower) for w in words)


def check_starts_with(text: str, prefix: str) -> bool:
    return _bare(text).replace("**", "").startswith(prefix)


def check_ends_with(text: str, suffix: str) -> bool:
    return _bare(text).replace("**", "").endswith(suffix)


def check_lowercase(text: str) -> bool:
    return bool(_letters(text)) and not any(c.isupper() for c in text)


def check_cyrillic(text: str, min_share: float = 0.8) -> bool:
    return _share(text, _cyrillic) >= min_share


def check_latin(text: str, min_share: float = 0.9) -> bool:
    return _share(text, _latin) >= min_share


def check_order(text: str, items: list[str]) -> bool:
    flat = _flat(text)
    positions = [flat.find(_flat(i)) for i in items]
    return all(p >= 0 for p in positions) and positions == sorted(positions)


def check_not_contains(text: str, value: str) -> bool:
    return _flat(value) not in _flat(text)


def check_contains_all(text: str, items: list[str]) -> bool:
    flat = _flat(text)
    return all(_flat(i) in flat for i in items)


def check_no_commas(text: str) -> bool:
    return "," not in text


def check_ends_with_question(text: str) -> bool:
    return text.strip().endswith("?")


def check_paragraphs_exact(text: str, n: int) -> bool:
    return len([p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]) == n


def check_table(text: str, columns: list[str], rows: int) -> bool:
    lines = [line.strip() for line in text.strip().splitlines() if line.strip().startswith("|")]
    if len(lines) < 2:
        return False

    def cells(line: str) -> list[str]:
        return [c.strip() for c in line.strip().strip("|").split("|")]

    if [c.lower() for c in cells(lines[0])] != [c.lower() for c in columns]:
        return False
    if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells(lines[1])):
        return False
    body = lines[2:]
    return len(body) == rows and all(len(cells(line)) == len(columns) for line in body)


def check_exact(text: str, value: str) -> bool:
    return re.sub(r"\s+", " ", text.strip().strip(".")).lower() == value.lower()


CHECKS: dict[str, Callable[..., bool]] = {
    name.removeprefix("check_"): fn for name, fn in globals().items() if name.startswith("check_") and callable(fn)
}


def failed_checks(text: str, specs: list[dict[str, Any]]) -> list[str]:
    failed = []
    for spec in specs:
        params = {k: v for k, v in spec.items() if k != "check"}
        if not CHECKS[spec["check"]](text, **params):
            failed.append(spec["check"])
    return failed


@scorer(metrics=[accuracy(), stderr()])
def constraints() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        from . import pre_check

        if early := pre_check(state):
            return early
        text = THINK.sub("", state.output.completion or "").strip()
        failed = failed_checks(text, json.loads(target.text))
        meta = {
            "failure": f"broke_{failed[0]}" if failed else None,
            "broken": failed,
            "infra": False,
            "words": len(words(text)),
        }
        return Score(
            value="I" if failed else "C",
            explanation=f"broken: {failed}" if failed else "all constraints met",
            metadata=meta,
        )

    return score
