"""Grader for `evidence-check`: the contradicted statement, and a record that really shows the contradiction.

Failure labels: wrong_statement, missed_contradiction (said none), false_contradiction (there is none),
wrong_evidence (right statement, but the record named does not show it), invalid_json.
"""

import json
import re

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

from local_verdict.graders import parse_json, pre_check


def _ids(value, prefix: str) -> list[str]:
    text = json.dumps(value) if isinstance(value, list) else str(value or "")
    return [f"{prefix}{n}" for n in re.findall(rf"\b{prefix}\s*(\d+)\b", text, flags=re.I)]


@scorer(metrics=[accuracy(), stderr()])
def evidence_grader() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        want = json.loads(target.text)

        def result(failure: str | None, explanation: str) -> Score:
            return Score(
                value="C" if failure is None else "I",
                explanation=explanation[:300],
                metadata={"failure": failure, "infra": False, "expected": want["contradicted"]},
            )

        if early := pre_check(state):
            return early
        got = parse_json(state.output.completion)
        if got is None or "contradicted" not in got:
            return result("invalid_json", state.output.completion or "")
        raw = str(got.get("contradicted") or "").strip()
        stmts = _ids(raw, "S")
        said_none = not stmts and raw.lower() in ("none", "", "null", "no")
        if want["contradicted"] == "none":
            return result(None if said_none else "false_contradiction", json.dumps(got))
        if said_none:
            return result("missed_contradiction", json.dumps(got))
        if stmts != [want["contradicted"]]:
            return result("wrong_statement", json.dumps(got))
        if not set(_ids(got.get("evidence"), "E")) & set(want["evidence"]):
            return result("wrong_evidence", f"{json.dumps(got)}; records that show it: {want['evidence']}")
        return result(None, json.dumps(got))

    return score


def grader() -> Scorer:
    return evidence_grader()
