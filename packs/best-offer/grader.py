"""Grader for `best-offer`: the chosen offer must be the cheapest eligible one, and the total must match.

Failure labels: picked_trap (took the offer with the tempting headline number), wrong_choice, wrong_total,
missed_none (picked an offer although none meets the requirements), false_none, invalid_json.
"""

import json
import re

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

from local_verdict.graders import parse_json, pre_check


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    text = re.sub(r"[^\d,.\-]", "", str(value))
    if text.count(",") == 1 and text.count(".") == 0:
        text = text.replace(",", ".")
    text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _choice(value) -> str:
    text = str(value or "").strip().strip("()").strip()
    m = re.fullmatch(r"(?:offer\s+)?([A-G])\)?", text, flags=re.I)
    if m:
        return m.group(1).upper()
    return "none" if text.lower() in ("none", "no offer", "null", "") else text


@scorer(metrics=[accuracy(), stderr()])
def best_offer_grader() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        want = json.loads(target.text)

        def result(failure: str | None, explanation: str) -> Score:
            return Score(
                value="C" if failure is None else "I",
                explanation=explanation[:300],
                metadata={"failure": failure, "infra": False, "expected": want["choice"]},
            )

        if early := pre_check(state):
            return early
        got = parse_json(state.output.completion)
        if got is None or "choice" not in got:
            return result("invalid_json", state.output.completion or "")
        choice = _choice(got.get("choice"))
        if want["choice"] == "none":
            return result(None if choice == "none" else "missed_none", json.dumps(got))
        if choice == "none":
            return result("false_none", json.dumps(got))
        if choice != want["choice"]:
            return result("picked_trap" if choice == want["trap"] else "wrong_choice", json.dumps(got))
        total = _number(got.get("total"))
        if total is None or abs(total - want["total"]) > max(want.get("tolerance", 1.0), want["total"] * 0.005):
            return result("wrong_total", f"{json.dumps(got)} expected total {want['total']}")
        return result(None, json.dumps(got))

    return score


def grader() -> Scorer:
    return best_offer_grader()
