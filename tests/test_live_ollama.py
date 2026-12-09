"""Needs a running Ollama with qwen2.5:7b. Run with: pytest -m ollama"""

import json

import pytest

from local_verdict import packs
from local_verdict.config import parse
from local_verdict.paths import logs_dir
from local_verdict.run import run, summarize

pytestmark = pytest.mark.ollama

FILLER = (
    "The secret code is ZEBRA-4471. Remember it.\n"
    + "".join(f"Log line {i}: service heartbeat ok, nothing to report.\n" for i in range(600))
    + "\nWhat is the secret code from the first line? Answer with the code only."
)


def test_truncated_prompt_lands_in_infra_not_in_failures(tmp_path):
    root = tmp_path / "long-prompt"
    root.mkdir()
    (root / "pack.toml").write_text('name = "long-prompt"\nversion = "1"\ngrader = "exact"\n', encoding="utf-8")
    (root / "tasks.jsonl").write_text(
        json.dumps({"id": "z", "input": FILLER, "target": "ZEBRA-4471"}) + "\n", encoding="utf-8"
    )
    settings = parse(
        '[models.small]\nruntime = "ollama"\nmodel = "qwen2.5:7b"\ncontext = 4096\n'
        '[models.big]\nruntime = "ollama"\nmodel = "qwen2.5:7b"\ncontext = 16384\n'
    )
    run_id, outcomes = run(settings, ["small", "big"], [packs.load(root)], logs_dir(), epochs=1, display="none")
    assert [o.status for o in outcomes] == ["done", "done"]
    rows = {r["model"]: r for r in summarize(logs_dir() / run_id)}
    assert rows["small"]["infra"] == 1 and rows["small"]["counted"] == 0
    assert rows["big"]["passed"] == 1 and rows["big"]["infra"] == 0
