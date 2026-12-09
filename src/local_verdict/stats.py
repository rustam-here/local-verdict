"""Statistics for verdicts: intervals that respect how the tasks were made.

Tasks from one template are alike, so they are not independent. Intervals resample templates first and
tasks within templates second (hierarchical bootstrap), or use a t interval over template means.
Epochs are averaged per task first: repeats reduce noise inside a task, they do not add tasks.
"""

import math
from dataclasses import dataclass

import numpy as np


def wilson(passed: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = passed / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def binom_upper(events: int, n: int, confidence: float = 0.95) -> float:
    """One-sided exact (Clopper-Pearson) upper bound for a rate: 0 of 60 -> 0.049."""
    if n == 0:
        return 1.0
    if events >= n:
        return 1.0
    alpha = 1 - confidence

    def cdf(p: float) -> float:
        return sum(math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(events + 1))

    lo, hi = events / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if cdf(mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


@dataclass(frozen=True)
class Interval:
    mean: float
    low: float  # one-sided lower bound at the given confidence
    high: float  # one-sided upper bound
    method: str


def _layout(groups: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Padded matrix of task indices per group (-1 = padding) and group sizes."""
    labels = list(dict.fromkeys(groups.tolist()))
    members = [np.flatnonzero(groups == g) for g in labels]
    size = np.array([len(m) for m in members])
    padded = np.full((len(members), size.max()), -1)
    for i, m in enumerate(members):
        padded[i, : len(m)] = m
    return padded, size


def hierarchical_bootstrap(
    values: np.ndarray, groups: np.ndarray, *, confidence: float = 0.95, n_boot: int = 4000, seed: int = 7
) -> Interval:
    """values: one number per task (a success rate, or a paired difference). groups: template of each task."""
    values = np.asarray(values, dtype=float)
    padded, size = _layout(np.asarray(groups))
    k, s_max = padded.shape
    rng = np.random.default_rng(seed)
    chosen = rng.integers(0, k, size=(n_boot, k))
    sizes = size[chosen]
    within = np.floor(rng.random((n_boot, k, s_max)) * sizes[..., None]).astype(int)
    task = padded[chosen[..., None], within]
    mask = np.arange(s_max)[None, None, :] < sizes[..., None]
    sums = np.where(mask, values[np.clip(task, 0, None)], 0.0).sum(axis=(1, 2))
    means = sums / mask.sum(axis=(1, 2))
    alpha = 1 - confidence
    return Interval(
        float(values.mean()),
        float(np.quantile(means, alpha)),
        float(np.quantile(means, 1 - alpha)),
        "hierarchical bootstrap",
    )


# one-sided t quantiles, 95%, by degrees of freedom (no scipy dependency)
_T95 = {
    1: 6.314,
    2: 2.920,
    3: 2.353,
    4: 2.132,
    5: 2.015,
    6: 1.943,
    7: 1.895,
    8: 1.860,
    9: 1.833,
    10: 1.812,
    11: 1.796,
    12: 1.782,
    13: 1.771,
    14: 1.761,
    15: 1.753,
    20: 1.725,
    25: 1.708,
    30: 1.697,
    40: 1.684,
    60: 1.671,
    120: 1.658,
}


def t95(df: int) -> float:
    if df in _T95:
        return _T95[df]
    keys = sorted(_T95)
    return next((_T95[k] for k in keys if k >= df), 1.645)


def cluster_t(values: np.ndarray, groups: np.ndarray) -> Interval:
    """t interval over group means (one-sided 95%): the cluster-robust, conservative choice with few groups."""
    values, groups = np.asarray(values, dtype=float), np.asarray(groups)
    labels = list(dict.fromkeys(groups.tolist()))
    means = np.array([values[groups == g].mean() for g in labels])
    weights = np.array([(groups == g).sum() for g in labels], dtype=float)
    mean = float(np.average(means, weights=weights))
    if len(means) < 2:
        return Interval(mean, -math.inf, math.inf, "cluster t")
    se = float(np.sqrt(np.average((means - mean) ** 2, weights=weights) / (len(means) - 1)))
    q = t95(len(means) - 1)
    return Interval(mean, mean - q * se, mean + q * se, "cluster t")


def interval(values, groups, method: str = "cluster_t", **kw) -> Interval:
    if method == "bootstrap":
        return hierarchical_bootstrap(np.asarray(values), np.asarray(groups), **kw)
    return cluster_t(np.asarray(values), np.asarray(groups))


def tasks_needed(
    sd: float, mean_diff: float, delta: float, z_alpha: float = 1.645, z_beta: float = 0.842
) -> int | None:
    """Tasks for the lower bound to clear -delta with 80% power, if the observed difference is the truth."""
    margin = mean_diff + delta
    if margin <= 0:
        return None  # at or below the margin: more tasks will not make it admissible
    if sd == 0:
        return 0
    return math.ceil(((z_alpha + z_beta) * sd / margin) ** 2)


def paired_noninferiority_n(delta: float, discordant: float, z_alpha: float = 1.645, z_beta: float = 0.842) -> int:
    """Planning formula: tasks for a paired non-inferiority test when the true difference is 0."""
    return math.ceil((z_alpha + z_beta) ** 2 * discordant / delta**2)
