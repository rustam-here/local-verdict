from local_verdict.recommend import recommend


def v(model, pack, success, verdict="ADMIT"):
    return {
        "model": model,
        "pack": pack,
        "success": success,
        "success_low": success - 0.1,
        "success_high": min(1.0, success + 0.1),
        "passed": round(success * 40),
        "attempts": 40,
        "verdict": verdict,
    }


KINDS = {"a": "local", "b": "local", "c": "local", "cloud": "cloud"}


def test_one_model_when_it_ties_for_best_everywhere():
    rows = [v("a", "p1", 0.9), v("b", "p1", 0.9), v("b", "p2", 0.8), v("a", "p2", 0.7)]
    out = recommend(rows, ["p1", "p2"], KINDS)
    assert out["models"] == ["b"]  # b is best on p2 and tied on p1: one model instead of two
    assert {r["pack"]: r["model"] for r in out["rows"]} == {"p1": "b", "p2": "b"}
    assert out["rows"][0]["also_best"] == ["a"]


def test_two_models_when_each_wins_one_pack():
    rows = [v("a", "p1", 0.95), v("b", "p1", 0.6), v("a", "p2", 0.5), v("b", "p2", 0.9)]
    out = recommend(rows, ["p1", "p2"], KINDS)
    assert sorted(out["models"]) == ["a", "b"]


def test_tolerance_merges_close_results():
    rows = [v("a", "p1", 0.92), v("b", "p1", 0.90), v("b", "p2", 0.8), v("a", "p2", 0.6)]
    assert sorted(recommend(rows, ["p1", "p2"], KINDS)["models"]) == ["a", "b"]
    assert recommend(rows, ["p1", "p2"], KINDS, tolerance_pp=3)["models"] == ["b"]


def test_scope_local_ignores_cloud_and_flags_weak_picks():
    rows = [v("cloud", "p1", 1.0), v("c", "p1", 0.5, "REJECT")]
    out = recommend(rows, ["p1"], KINDS, scope="local")
    assert out["models"] == ["c"]
    assert "reject" in out["rows"][0]["note"] and "below 85%" in out["rows"][0]["note"]
    assert recommend(rows, ["p1"], KINDS, scope="all")["models"] == ["cloud"]


def test_pack_without_results_is_reported():
    out = recommend([v("a", "p1", 0.9)], ["p1", "vision"], KINDS)
    assert out["uncovered"] == ["vision"]
    assert out["rows"][1]["model"] is None
