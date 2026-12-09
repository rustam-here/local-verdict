"""History index and the UI API on logs produced offline with a mock model."""

import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from inspect_ai import eval as inspect_eval
from inspect_ai.model import ModelOutput, get_model

from local_verdict import history, packs, server
from local_verdict.paths import logs_dir

from .conftest import EXAMPLE_PACK


def fake_run(run_id: str, model: str, outputs: list[str]) -> None:
    run_dir = logs_dir() / run_id
    (run_dir / model).mkdir(parents=True)
    (run_dir / "manifest.json").write_text(json.dumps({"run_id": run_id, "started": run_id, "epochs": 1}))
    pack = packs.load(EXAMPLE_PACK)
    mock = get_model("mockllm/model", custom_outputs=[ModelOutput.from_content("mockllm/model", o) for o in outputs])
    inspect_eval(pack.to_task(), model=mock, log_dir=str(run_dir / model), display="none", max_samples=1)


@pytest.fixture
def data():
    pack = packs.load(EXAMPLE_PACK)
    right = [t["target"] for t in pack.tasks]
    fake_run("20261201-100000-aaaa", "good", right)
    fake_run("20261201-100000-aaaa", "bad", ["{}"] * len(right))
    fake_run("20261201-110000-bbbb", "bad", right[:1] + ["{}"] * (len(right) - 1))
    return pack


def test_reindex_is_incremental_and_frame_takes_newest(data):
    first = history.reindex()
    assert first["logs"] == 3 and first["samples"] == 9
    assert history.reindex()["logs"] == 0  # nothing changed
    df = history.frame()
    assert set(df["model"]) == {"good", "bad"}
    assert df[df["model"] == "bad"]["passed"].sum() == 1  # newest run of "bad" is the second one
    assert history.frame(["20261201-100000-aaaa"]).query("model == 'bad'")["passed"].sum() == 0


def test_compare_lists_fixed_tasks(data):
    history.reindex()
    rows = history.compare("20261201-100000-aaaa", "20261201-110000-bbbb")
    assert rows == [
        {
            "model": "bad",
            "pack": "contacts-mini",
            "tasks": 3,
            "passed_a": 0,
            "passed_b": 1,
            "fixed": [data.tasks[0]["id"]],
            "broken": [],
        }
    ]


def test_api_functions(data):
    history.reindex()
    results = server.api_results({"model": ["good"], "pack": ["contacts-mini"]})
    assert len(results["tasks"]) == 3 and all(t["epochs"][0]["passed"] for t in results["tasks"])
    t = results["tasks"][0]
    sample = server.api_sample({"log": [t["log"]], "task": [t["task"]], "epoch": ["1"]})
    assert sample["score"]["value"] == "C" and sample["messages"][0]["role"] == "system"
    with pytest.raises(server.ApiError):
        server.api_sample({"log": ["/etc/passwd"], "task": ["x"], "epoch": ["1"]})
    verdicts = server.api_verdicts({"reference": ["good"]})
    assert {v["model"]: v["verdict"] for v in verdicts["verdicts"]}["good"] == "REFERENCE"


def test_http_refuses_foreign_host_and_returns_valid_json(data):
    history.reindex()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        body = json.loads(urllib.request.urlopen(f"{base}/api/results?model=bad&pack=contacts-mini").read())
        assert body["tasks"][1]["epochs"][0]["failure"] in ("invalid_json", "wrong_field")
        request = urllib.request.Request(f"{base}/api/runs", headers={"Host": "evil.example"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(request)
        assert e.value.code == 403
    finally:
        httpd.shutdown()


def test_smoke_runs_do_not_replace_full_runs(data):
    run_dir = logs_dir() / "20261201-120000-cccc"
    fake_run("20261201-120000-cccc", "good", ["{}"] * 3)  # newer, all wrong
    manifest = json.loads((run_dir / "manifest.json").read_text())
    (run_dir / "manifest.json").write_text(json.dumps({**manifest, "smoke": True}))
    history.reindex()
    assert history.frame().query("model == 'good'")["passed"].sum() == 3  # the full run
    assert history.frame(include_smoke=True).query("model == 'good'")["passed"].sum() == 0
    assert history.frame(["20261201-120000-cccc"]).query("model == 'good'")["passed"].sum() == 0


def test_later_runs_of_other_models_keep_earlier_results(data):
    fake_run("20261201-130000-dddd", "cloud", ['{"vendor": "x", "total": 1}'] * 3)
    fake_run("20261201-140000-eeee", "local-new", ["{}"] * 3)  # a later local run of another model
    fake_run("20261201-150000-ffff", "good", ["{}"] * 3)  # a rerun of a local model replaces only that model
    history.reindex()
    df = history.frame()
    assert set(df["model"]) >= {"cloud", "local-new", "good"}
    assert len(df[df["model"] == "cloud"]) == 3


def test_paid_logs_are_locked(tmp_path):
    from local_verdict.run import lock_paid_logs

    (tmp_path / "a.eval").write_text("x")
    lock_paid_logs(tmp_path)
    assert not os.access(tmp_path / "a.eval", os.W_OK)


def test_export_writes_a_snapshot_without_local_paths(data, tmp_path):
    from local_verdict import export

    folder = export.write(tmp_path / "results", "2026-12-09")
    names = {p.name for p in folder.iterdir()}
    assert names == {"meta.json", "models.json", "packs.json", "verdicts.json", "presets.json", "counts.md"}
    index = json.loads((tmp_path / "results" / "index.json").read_text())
    assert index == {"latest": "2026-12-09", "snapshots": ["2026-12-09"]}
    verdicts = json.loads((folder / "verdicts.json").read_text())["verdicts"]
    good = next(v for v in verdicts if v["model"] == "good")
    assert good["passed"] == good["attempts"] == 3 and good["pack"] == "contacts-mini"
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["counts"]["packs"] == 1 and "source" not in meta["policy"]
    text = "".join(p.read_text() for p in folder.iterdir())
    assert str(tmp_path) not in text and "/Users/" not in text and "explanation" not in text
