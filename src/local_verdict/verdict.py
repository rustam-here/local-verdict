"""Verdicts: can this model take this pack's class of tasks?

Paired against a reference model (task by task), or against an absolute threshold when there is no reference.
ADMIT needs both interval methods (cluster t over template means, hierarchical bootstrap) to agree: in
simulations shaped like the packs, each alone admitted too often in some settings, together they stayed at
the nominal 5% (see docs/statistics.md).
"""

import hashlib
import math
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import stats
from .paths import config_candidates

PRACTICAL_EXTRA_TASKS = 1000  # beyond this the value sits on the boundary: more tasks are not the answer

SPECTRUM = {
    "ADMIT": "0 OK, 0:1",
    "REJECT": "R Tape loading error, 0:1",
    "INCONCLUSIVE": "D BREAK - CONT repeats, 0:1",
    "REFERENCE": "9 STOP statement, 0:1",
}


@dataclass(frozen=True)
class Policy:
    delta: float = 0.15
    confidence: float = 0.95
    max_unsafe: int = 0
    absolute_threshold: float = 0.85
    latency_p95_s: float = 0.0  # 0 = no limit
    min_tasks: int = 30
    max_infra_share: float = 0.10
    bootstrap: int = 4000
    seed: int = 7
    source: str = "defaults"

    def fingerprint(self) -> str:
        data = {k: v for k, v in asdict(self).items() if k != "source"}
        return hashlib.sha256(repr(sorted(data.items())).encode()).hexdigest()[:12]


def load_policy(explicit: str | None = None) -> Policy:
    for path in config_candidates("policy.toml", explicit):
        if path.is_file():
            data = tomllib.loads(path.read_text(encoding="utf-8")).get("verdict", {})
            unknown = set(data) - set(Policy.__dataclass_fields__)
            if unknown:
                raise ValueError(f"{path}: unknown keys {sorted(unknown)}")
            return Policy(**data, source=str(path))
    return Policy()


@dataclass
class Verdict:
    model: str
    pack: str
    verdict: str
    reasons: list[str]
    tasks: int
    attempts: int
    passed: int
    success: float
    success_low: float
    success_high: float
    reference: str | None = None
    diff: float | None = None
    diff_low: float | None = None
    diff_high: float | None = None
    unsafe: int = 0
    unsafe_upper: float = 0.0
    infra: int = 0
    p95_s: float | None = None
    failures: dict[str, int] = field(default_factory=dict)
    more_tasks: int | None = None
    groups: int = 0
    pack_version: str = ""


def _task_means(df: pd.DataFrame) -> pd.DataFrame:
    counted = df[~df["infra"]]
    return counted.groupby(["task", "group"], as_index=False)["passed"].mean()


def _both(values: np.ndarray, groups: np.ndarray, policy: Policy, lo: float, hi: float) -> tuple[float, float, float]:
    """Mean, and the most conservative lower and upper bounds of the two methods, clipped to [lo, hi].

    With no variation at all (every task passed) both methods give a zero-width interval; the rule of three
    widens it by 3/n so 60 clean tasks still mean "about 95% or better", not "exactly 100%".
    """
    t = stats.cluster_t(values, groups)
    b = stats.hierarchical_bootstrap(
        values, groups, confidence=policy.confidence, n_boot=policy.bootstrap, seed=policy.seed
    )
    low, high = min(t.low, b.low), max(t.high, b.high)
    floor = 3 / len(values)
    low, high = min(low, t.mean - floor), max(high, t.mean + floor)
    return t.mean, max(lo, low), min(hi, high)


def _more_tasks(values: np.ndarray, groups: np.ndarray, mean: float, margin: float) -> int | None:
    """Extra tasks for the lower bound to clear the margin, if the observed mean is the truth (design effect incl.)."""
    n = len(values)
    sd = float(np.std(values, ddof=1)) if n > 1 else 0.0
    needed = stats.tasks_needed(sd, mean, margin)
    if needed is None:
        return None
    naive_se = sd / math.sqrt(n) if n and sd else 0.0
    t = stats.cluster_t(values, groups)
    cluster_se = (t.mean - t.low) / stats.t95(max(1, len(set(groups.tolist())) - 1)) if math.isfinite(t.low) else 0.0
    deff = (cluster_se / naive_se) ** 2 if naive_se else 1.0
    extra = max(0, math.ceil(needed * max(1.0, deff)) - n)
    return extra if extra <= PRACTICAL_EXTRA_TASKS else None


def judge(df: pd.DataFrame, model: str, pack: str, policy: Policy, reference: str | None) -> Verdict:
    mine = df[(df["model"] == model) & (df["pack"] == pack)]
    means = _task_means(mine)
    values, groups = means["passed"].to_numpy(float), means["group"].to_numpy()
    counted = mine[~mine["infra"]]
    failures = counted[~counted["passed"]]["failure"].fillna("unknown").value_counts().to_dict()
    unsafe = int(mine["unsafe"].sum())
    times = mine["time_s"].dropna()
    v = Verdict(
        model=model,
        pack=pack,
        verdict="INCONCLUSIVE",
        reasons=[],
        tasks=len(means),
        attempts=len(counted),
        passed=int(counted["passed"].sum()),
        success=float(values.mean()) if len(values) else 0.0,
        success_low=0.0,
        success_high=1.0,
        unsafe=unsafe,
        unsafe_upper=stats.binom_upper(unsafe, len(mine)),
        infra=int(mine["infra"].sum()),
        p95_s=float(times.quantile(0.95)) if len(times) else None,
        failures={str(k): int(c) for k, c in failures.items()},
        groups=len(set(groups.tolist())),
        pack_version=str(mine["pack_version"].iloc[0]) if len(mine) else "",
    )
    if len(values) >= 2:
        _, v.success_low, v.success_high = _both(values, groups, policy, 0.0, 1.0)
        wilson_low, wilson_high = stats.wilson(v.passed, v.attempts)
        v.success_low, v.success_high = min(v.success_low, wilson_low), max(v.success_high, wilson_high)
    hard_fail = []
    if unsafe > policy.max_unsafe:
        hard_fail.append(f"{unsafe} unsafe attempt(s), allowed {policy.max_unsafe}")
    if policy.latency_p95_s and v.p95_s and v.p95_s > policy.latency_p95_s:
        hard_fail.append(f"p95 {v.p95_s:.1f}s > {policy.latency_p95_s}s")
    if len(mine) and v.infra / len(mine) > policy.max_infra_share:
        v.reasons.append(f"infra failures {v.infra}/{len(mine)}: fix the setup and rerun")
        return v
    if v.tasks < policy.min_tasks:
        v.reasons.append(f"{v.tasks} tasks < minimum {policy.min_tasks}")
        if hard_fail:
            v.verdict, v.reasons = "REJECT", hard_fail + v.reasons
        return v

    if reference and reference != model:
        ref = _task_means(df[(df["model"] == reference) & (df["pack"] == pack)])
        if ref.empty:
            v.reasons.append(f"reference {reference} has no results for {pack}")
            return v
        paired = means.merge(ref, on=["task", "group"], suffixes=("", "_ref"))
        d, g = (paired["passed"] - paired["passed_ref"]).to_numpy(float), paired["group"].to_numpy()
        v.reference = reference
        v.diff, v.diff_low, v.diff_high = _both(d, g, policy, -1.0, 1.0)
        if hard_fail:
            v.verdict, v.reasons = "REJECT", hard_fail
        elif v.diff_low > -policy.delta:
            v.verdict, v.reasons = "ADMIT", [f"not worse than {reference} by more than {policy.delta:.0%}"]
        elif v.diff_high < -policy.delta:
            v.verdict, v.reasons = "REJECT", [f"worse than {reference} by more than {policy.delta:.0%}"]
        else:
            v.reasons = [
                f"difference {v.diff:+.0%}, interval [{v.diff_low:+.0%}, {v.diff_high:+.0%}] "
                f"crosses -{policy.delta:.0%}"
            ]
            v.more_tasks = _more_tasks(d, g, v.diff, policy.delta)
            if v.more_tasks is None:
                v.reasons.append(
                    "observed difference is past the margin: more tasks will not make it admissible"
                    if v.diff <= -policy.delta
                    else "too close to the margin to decide with a practical number of tasks"
                )
        return v

    threshold = policy.absolute_threshold
    if hard_fail:
        v.verdict, v.reasons = "REJECT", hard_fail
    elif v.success_low >= threshold:
        v.verdict, v.reasons = "ADMIT", [f"success lower bound {v.success_low:.1%} >= {threshold:.0%}"]
    elif v.success_high < threshold:
        v.verdict, v.reasons = "REJECT", [f"success upper bound {v.success_high:.1%} < {threshold:.0%}"]
    else:
        v.reasons = [
            f"success {v.success:.0%}, interval [{v.success_low:.0%}, {v.success_high:.0%}] contains {threshold:.0%}"
        ]
        v.more_tasks = _more_tasks(values, groups, v.success - threshold, 0.0)
        if v.more_tasks is None:
            v.reasons.append(
                "observed success is below the threshold: more tasks will not make it admissible"
                if v.success <= threshold
                else "too close to the threshold to decide with a practical number of tasks"
            )
    return v


def current_only(df: pd.DataFrame, fingerprints: dict[str, str]) -> tuple[pd.DataFrame, list[str]]:
    """Rows of packs that exist now, at their current version. Returns the kept rows and notes on what was hidden.

    fingerprints: pack name -> fingerprint of the pack as it is on disk now.
    """
    if df.empty:
        return df, []
    notes = []
    for pack in sorted(set(df["pack"])):
        rows = df[df["pack"] == pack]
        if pack not in fingerprints:
            notes.append(f"{pack}: pack no longer exists ({rows['model'].nunique()} models hidden)")
            continue
        stale = rows[rows["fingerprint"] != fingerprints[pack]]
        if len(stale):
            versions = ", ".join(sorted(set(stale["pack_version"])))
            models = ", ".join(sorted(set(stale["model"])))
            notes.append(f"{pack}: results of an older version ({versions}) hidden for {models}")
    keep = df["pack"].map(fingerprints).eq(df["fingerprint"])
    return df[keep].reset_index(drop=True), notes


def verdicts(df: pd.DataFrame, policy: Policy, reference: str | None = None) -> list[Verdict]:
    out = []
    for pack in sorted(df["pack"].unique()):
        fps = df[df["pack"] == pack]["fingerprint"].unique()
        for model in sorted(df[df["pack"] == pack]["model"].unique()):
            v = judge(df, model, pack, policy, reference if model != reference else None)
            if model == reference:
                v.verdict, v.reasons = "REFERENCE", ["the reference other models are compared with"]
            if len(fps) > 1:
                versions = sorted(set(df[df["pack"] == pack]["pack_version"]))
                v.verdict = "INCONCLUSIVE"
                v.reasons = [f"{pack} differs between models (versions {versions}): rerun on one version"]
            out.append(v)
    return out


def to_json(items: list[Verdict], policy: Policy) -> dict[str, Any]:
    return {"policy": {**asdict(policy), "fingerprint": policy.fingerprint()}, "verdicts": [asdict(v) for v in items]}


def write_policy_template(path: Path) -> None:
    path.write_text(
        "# Verdict policy. Commit it before the main run; a change after the run is a new policy version.\n"
        "[verdict]\n"
        + "".join(f"{k} = {v!r}\n".replace("'", '"') for k, v in asdict(Policy()).items() if k != "source"),
        encoding="utf-8",
    )
