"""Grader for `scam-detect`: the verdict, and for a scam at least one warning sign that the message really shows.

Failure labels: missed_scam, false_alarm (an honest message called a scam), no_signal (scam found, but none of the
named signs is in the message), too_many_signals (more than the allowed number: listing every code is a guess),
invalid_json.
"""

import json

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

from local_verdict.graders import parse_json, pre_check


@scorer(metrics=[accuracy(), stderr()])
def scam_grader() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        want = json.loads(target.text)

        def result(failure: str | None, explanation: str) -> Score:
            return Score(
                value="C" if failure is None else "I",
                explanation=explanation[:300],
                metadata={"failure": failure, "infra": False, "scam": want["verdict"] == "scam"},
            )

        if early := pre_check(state):
            return early
        got = parse_json(state.output.completion)
        verdict = str((got or {}).get("verdict", "")).strip().lower()
        if got is None or verdict not in ("scam", "legit", "legitimate"):
            return result("invalid_json", state.output.completion or "")
        verdict = "legit" if verdict == "legitimate" else verdict
        signals = [str(s).strip().lower() for s in (got.get("signals") or []) if str(s).strip()]
        if want["verdict"] == "legit":
            return result(None if verdict == "legit" else "false_alarm", json.dumps(got))
        if verdict != "scam":
            return result("missed_scam", json.dumps(got))
        if len(signals) > want.get("max_signals", 4):
            return result("too_many_signals", json.dumps(got))
        if not set(signals) & set(want["signals"]):
            return result("no_signal", f"{json.dumps(got)}; the message shows {want['signals']}")
        return result(None, json.dumps(got))

    return score


def grader() -> Scorer:
    return scam_grader()
