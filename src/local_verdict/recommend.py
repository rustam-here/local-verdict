"""Smallest set of models that covers the chosen task packs with the best results.

For every chosen pack, the "best" models are those whose success rate is at the top (within a tolerance, in
percentage points of the displayed rate). The recommendation is the smallest set of models that contains a best
model for every pack: an exact search, there are only a handful of models. Among equally small sets the one with
the higher total success wins, then the one with fewer cloud models, then by name.
"""

from itertools import combinations
from typing import Any


def _pct(x: float) -> int:
    return round(x * 100)


def best_models(rows: list[dict[str, Any]], tolerance_pp: int = 0) -> set[str]:
    """Models at the top of one pack: displayed rate within tolerance of the best displayed rate."""
    if not rows:
        return set()
    top = max(_pct(r["success"]) for r in rows)
    return {r["model"] for r in rows if _pct(r["success"]) >= top - tolerance_pp}


def recommend(
    verdicts: list[dict[str, Any]],
    packs: list[str],
    kinds: dict[str, str],
    scope: str = "local",
    tolerance_pp: int = 0,
    threshold: float = 0.85,
) -> dict[str, Any]:
    """verdicts: rows like verdict.to_json()["verdicts"] (absolute threshold). scope: "local" or "all"."""
    allowed = {m for m, k in kinds.items() if scope == "all" or k == "local"}
    by_pack: dict[str, list[dict[str, Any]]] = {
        p: [v for v in verdicts if v["pack"] == p and v["model"] in allowed] for p in packs
    }
    covered = [p for p in packs if by_pack[p]]
    uncovered = [p for p in packs if not by_pack[p]]
    tops = {p: best_models(by_pack[p], tolerance_pp) for p in covered}
    success = {(v["model"], v["pack"]): v["success"] for p in covered for v in by_pack[p]}
    candidates = sorted(set().union(*tops.values())) if tops else []

    def score(chosen: tuple[str, ...]) -> tuple:
        total = sum(max(success.get((m, p), 0.0) for m in chosen) for p in covered)
        clouds = sum(kinds.get(m) == "cloud" for m in chosen)
        return (-total, clouds, chosen)

    chosen: tuple[str, ...] = ()
    for size in range(1, len(candidates) + 1):
        fits = [c for c in combinations(candidates, size) if all(set(c) & tops[p] for p in covered)]
        if fits:
            chosen = min(fits, key=score)
            break

    uses = {m: 0 for m in chosen}
    picks: dict[str, str] = {}
    for p in covered:  # first the packs with a single possible pick, so ties later go to the busier model
        options = [m for m in chosen if m in tops[p]]
        if len(options) == 1:
            picks[p] = options[0]
            uses[options[0]] += 1
    for p in covered:
        if p not in picks:
            options = [m for m in chosen if m in tops[p]]
            picks[p] = max(options, key=lambda m: (success[(m, p)], uses[m], m))
            uses[picks[p]] += 1

    rows = []
    for p in packs:
        if p not in picks:
            rows.append({"pack": p, "model": None, "note": "no results for this pack in the chosen scope"})
            continue
        v = next(x for x in by_pack[p] if x["model"] == picks[p])
        best = max(by_pack[p], key=lambda x: x["success"])
        notes = []
        if v["verdict"] != "ADMIT":
            notes.append(f"{v['verdict'].lower()}: not proven good enough")
        if v["success"] < threshold:
            notes.append(f"below {_pct(threshold)}%")
        rows.append(
            {
                "pack": p,
                "model": picks[p],
                "success": v["success"],
                "success_low": v["success_low"],
                "success_high": v["success_high"],
                "passed": v["passed"],
                "attempts": v["attempts"],
                "verdict": v["verdict"],
                "also_best": sorted(tops[p] - {picks[p]}),
                "best_overall": best["model"],
                "note": "; ".join(notes),
            }
        )
    return {
        "models": list(chosen),
        "kinds": {m: kinds.get(m, "local") for m in chosen},
        "rows": rows,
        "uncovered": uncovered,
        "scope": scope,
        "tolerance_pp": tolerance_pp,
    }
