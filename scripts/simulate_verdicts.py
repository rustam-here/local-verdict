"""Reproduce docs/statistics.md: how often a model is admitted when it is exactly delta worse (should be <= 5%),
and how often when it is as good as the reference (power). Data shaped like the bundled packs.

    uv run python scripts/simulate_verdicts.py [--sims 400]
"""

import argparse

import numpy as np

from local_verdict.stats import cluster_t, hierarchical_bootstrap

DELTA = 0.15


def sig(x):
    return 1 / (1 + np.exp(-x))


def shift_for(true_diff, tmpl_sd, own_sd, task_sd=0.7, base=0.8):
    big = np.random.default_rng(99)
    n = 200_000
    z = big.normal(0, tmpl_sd, n) + big.normal(0, task_sd, n)
    w = big.normal(0, own_sd, n) + big.normal(0, 0.5, n)
    b0 = np.log(base / (1 - base))
    target, lo, hi = sig(b0 + z).mean() + true_diff, -8.0, 8.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if sig(b0 + mid + z + w).mean() < target else (lo, mid)
    return b0, (lo + hi) / 2


def admit_rates(k, true_diff, tmpl_sd, own_sd, sims, seed=1, epochs=3, task_sd=0.7):
    """k templates x 5 tasks; template difficulty spread tmpl_sd; the candidate's own template weakness own_sd."""
    rng = np.random.default_rng(seed)
    groups = np.repeat(np.arange(k), 5)
    n = len(groups)
    b0, shift = shift_for(true_diff, tmpl_sd, own_sd, task_sd)
    out = {"cluster t": 0, "bootstrap": 0, "both (used)": 0}
    for s in range(sims):
        latent = rng.normal(0, tmpl_sd, k)[groups] + rng.normal(0, task_sd, n)
        own = rng.normal(0, own_sd, k)[groups] + rng.normal(0, 0.5, n)
        d = rng.binomial(epochs, sig(b0 + shift + latent + own)) / epochs - rng.binomial(epochs, sig(b0 + latent)) / epochs
        t = cluster_t(d, groups).low > -DELTA
        b = hierarchical_bootstrap(d, groups, n_boot=2000, seed=s).low > -DELTA
        out["cluster t"] += t
        out["bootstrap"] += b
        out["both (used)"] += t and b
    return {key: round(v / sims, 3) for key, v in out.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sims", type=int, default=400)
    a = ap.parse_args()
    print("| templates | template spread | candidate weak on whole templates | true diff | cluster t | bootstrap | both (used) |")
    print("|---|---|---|---|---|---|---|")
    for k in (8, 12):
        for tsd, osd in ((0.3, 0.0), (2.0, 0.0), (1.0, 1.0), (1.0, 2.0)):
            for diff, seed in ((-DELTA, 1), (0.0, 5)):
                r = admit_rates(k, diff, tsd, osd, a.sims, seed)
                print(f"| {k} | {tsd} | {osd} | {diff:+.2f} | {r['cluster t']} | {r['bootstrap']} | {r['both (used)']} |")


if __name__ == "__main__":
    main()
