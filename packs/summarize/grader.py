"""Grader for `summarize`: every key point kept, within the word limit, no number that is not in the source."""

import json
import re

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

from local_verdict.graders import pre_check
from local_verdict.graders.constraints import words

THINK = re.compile(r"<think>.*?</think>", flags=re.S)
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def normalize(text: str) -> str:
    """Lowercase, one space, thousands separators dropped ("4,500" and "4 500" -> "4500")."""
    text = re.sub(r"(?<=\d)[ , ](?=\d{3}\b)", "", text)
    return re.sub(r"\s+", " ", text).lower()


def numbers(text: str) -> set[str]:
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in NUMBER.findall(normalize(text))}


def missing_points(summary: str, points: list[dict]) -> list[str]:
    s = normalize(summary)
    return [p["name"] for p in points if not all(any(normalize(alias) in s for alias in atom) for atom in p["atoms"])]


def invented_numbers(summary: str, source: str) -> list[str]:
    allowed = numbers(source)
    return sorted(n for n in numbers(summary) if n not in allowed and not (n.isdigit() and int(n) <= 10))


@scorer(metrics=[accuracy(), stderr()])
def summary_grader() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        want = json.loads(target.text)
        if early := pre_check(state):
            return early
        summary = THINK.sub("", state.output.completion or "").strip()
        source = state.input_text.split("Text:\n", 1)[-1]
        missing = missing_points(summary, want["points"])
        invented = invented_numbers(summary, source)
        n_words = len(words(summary))
        too_long = n_words > want["max_words"]
        failure = (
            "missed_point"
            if missing
            else "invented_number"
            if invented
            else "too_long"
            if too_long
            else "no_answer"
            if not summary
            else None
        )
        return Score(
            value="C" if failure is None else "I",
            explanation=f"missing {missing}, invented numbers {invented}, {n_words}/{want['max_words']} words",
            metadata={
                "failure": failure,
                "infra": False,
                "missing": missing,
                "invented": invented,
                "words": n_words,
                "points": len(want["points"]),
                "kept": len(want["points"]) - len(missing),
            },
        )

    return score


def grader() -> Scorer:
    return summary_grader()
