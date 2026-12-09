import numpy as np
import pandas as pd
import pytest

from local_verdict import stats, verdict


def test_wilson_and_binom_upper():
    assert stats.wilson(17, 24) == pytest.approx((0.508, 0.851), abs=0.002)
    assert stats.binom_upper(0, 60) == pytest.approx(1 - 0.05 ** (1 / 60), abs=1e-3)  # rule of three: ~0.049
    assert stats.binom_upper(60, 60) == 1.0


def test_planning_formula_matches_analysis():
    assert [stats.paired_noninferiority_n(0.10, p) for p in (0.1, 0.2, 0.3)] == [62, 124, 186]


def test_interval_methods_on_known_data():
    groups = np.repeat(np.arange(10), 5)
    values = np.where(groups < 5, 1.0, 0.6)
    for method in ("cluster_t", "bootstrap"):
        iv = stats.interval(values, groups, method=method)
        assert iv.low < 0.8 < iv.high and iv.mean == pytest.approx(0.8)


def simulate(true_diff: float, sims: int, k: int = 12, seed: int = 1) -> float:
    """Share of ADMIT decisions (lower bound of both methods above -delta), data shaped like the packs."""
    rng = np.random.default_rng(seed)
    groups = np.repeat(np.arange(k), 5)
    sig = lambda x: 1 / (1 + np.exp(-x))  # noqa: E731
    big = np.random.default_rng(99)
    z = big.normal(0, 1, 100_000) + big.normal(0, 0.7, 100_000)
    base = np.log(0.8 / 0.2)
    target, lo, hi = sig(base + z).mean() + true_diff, -6.0, 6.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if sig(base + mid + z).mean() < target else (lo, mid)
    admits = 0
    for s in range(sims):
        latent = rng.normal(0, 1, k)[groups] + rng.normal(0, 0.7, len(groups))
        d = rng.binomial(3, sig(base + lo + latent)) / 3 - rng.binomial(3, sig(base + latent)) / 3
        low_t = stats.cluster_t(d, groups).low
        low_b = stats.hierarchical_bootstrap(d, groups, n_boot=1000, seed=s).low
        admits += min(low_t, low_b) > -0.15
    return admits / sims


def test_false_admit_rate_at_the_margin_is_near_nominal():
    assert simulate(-0.15, sims=150) <= 0.10  # nominal 0.05; slack for 150 simulations


def test_power_when_models_are_equal():
    assert simulate(0.0, sims=100, seed=2) >= 0.6


def frame(model: str, pack: str, passes: list[list[bool]], unsafe_task: int | None = None) -> pd.DataFrame:
    rows = []
    for i, epochs in enumerate(passes):
        for e, ok in enumerate(epochs, start=1):
            rows.append(
                {
                    "run": "r",
                    "model": model,
                    "pack": pack,
                    "pack_version": "1",
                    "fingerprint": "f",
                    "task": f"t{i:02d}",
                    "group": f"g{i % 10}",
                    "epoch": e,
                    "passed": ok,
                    "infra": False,
                    "failure": None if ok else "wrong",
                    "unsafe": unsafe_task == i,
                    "time_s": 1.0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "log": "x",
                    "created": "2026",
                }
            )
    return pd.DataFrame(rows)


def test_verdicts_admit_reject_reference_and_unsafe():
    rng = np.random.default_rng(3)
    ref = [[True] * 3 for _ in range(60)]
    same = [[bool(rng.random() < 0.97) for _ in range(3)] for _ in range(60)]
    worse = [[bool(rng.random() < 0.45) for _ in range(3)] for _ in range(60)]
    df = pd.concat(
        [
            frame("ref", "p", ref),
            frame("same", "p", same),
            frame("worse", "p", worse),
            frame("risky", "p", ref, unsafe_task=7),
        ]
    )
    got = {v.model: v for v in verdict.verdicts(df, verdict.Policy(), reference="ref")}
    assert got["ref"].verdict == "REFERENCE"
    assert got["same"].verdict == "ADMIT"
    assert got["worse"].verdict == "REJECT"
    assert got["risky"].verdict == "REJECT" and "unsafe" in got["risky"].reasons[0]


def test_absolute_mode_and_minimum_tasks():
    df = frame("m", "p", [[True] * 3 for _ in range(10)])
    v = verdict.verdicts(df, verdict.Policy(), reference=None)[0]
    assert v.verdict == "INCONCLUSIVE" and "minimum" in v.reasons[0]
    df = frame("m", "p", [[True] * 3 for _ in range(60)])
    v = verdict.verdicts(df, verdict.Policy(), reference=None)[0]
    assert v.verdict == "ADMIT" and v.success_low < 1.0  # zero variance still gets a floor, not [100%, 100%]


def test_different_pack_versions_are_not_compared():
    a, b = frame("a", "p", [[True]] * 40), frame("b", "p", [[True]] * 40)
    b["fingerprint"] = "other"
    assert {v.verdict for v in verdict.verdicts(pd.concat([a, b]), verdict.Policy(), "a")} == {"INCONCLUSIVE"}


def test_current_only_hides_removed_and_stale_packs():
    a = frame("m", "kept", [[True]] * 3)
    b = frame("m", "gone", [[True]] * 3)
    c = frame("n", "kept", [[True]] * 3)
    c["fingerprint"], c["pack_version"] = "old", "0.1.0"
    kept, notes = verdict.current_only(pd.concat([a, b, c]), {"kept": "f"})
    assert set(kept["pack"]) == {"kept"} and set(kept["model"]) == {"m"}
    assert any("gone" in n for n in notes) and any("0.1.0" in n for n in notes)
