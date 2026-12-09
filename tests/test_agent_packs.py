import json

import pytest
from inspect_ai import eval as inspect_eval
from inspect_ai.model import ModelOutput, get_model

from local_verdict import packs

from .conftest import ROOT

INCIDENTS = ROOT / "packs" / "incidents"


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def run_one(outputs: list[ModelOutput]):
    pack = packs.load(INCIDENTS)
    task = pack.to_task()
    first = pack.tasks[0]["id"]
    task.dataset = task.dataset.filter(lambda s: s.id == first)
    log = inspect_eval(task, model=get_model("mockllm/model", custom_outputs=outputs), display="none", log_dir="logs")[
        0
    ]
    assert log.status == "success", log.error
    return pack.tasks[0], next(iter(log.samples[0].scores.values()))


def first_task() -> dict:
    return packs.load(INCIDENTS).tasks[0]


def call(fn: str, **args) -> ModelOutput:
    return ModelOutput.for_tool_call("mockllm/model", fn, args)


def test_smoke_sample_is_spread_over_templates():
    pack = packs.load(ROOT / "packs" / "policy-qa")
    templates = {s.metadata["template"] for s in pack.samples(limit=5)}
    assert len(templates) == 5


def test_typed_submit_after_investigation_passes():
    task = first_task()
    oracle = json.loads(task["oracle"])
    _, score = run_one(
        [call("get_consumer_lag"), call("get_logs", service=task["metadata"]["affected"]), call("submit", **oracle)]
    )
    assert score.value == "C", score.explanation
    assert score.metadata["tool_calls"] == 2


def test_rejected_submit_does_not_count_and_retry_is_graded():
    task = first_task()
    oracle = json.loads(task["oracle"])
    # first call misses a required field and is rejected by argument validation, the second is accepted
    _, score = run_one([call("submit", answer=json.dumps(oracle)), call("submit", **oracle)])
    assert score.value == "C", score.explanation


def test_text_answer_without_submit_is_labelled():
    task = first_task()
    oracle = json.loads(task["oracle"])
    text = ModelOutput.from_content("mockllm/model", json.dumps(oracle))
    _, score = run_one([text] * 25)
    assert score.metadata["failure"] == "answer_not_submitted"
    assert score.metadata["diagnosis_correct"] is True


def test_blocked_write_tool_is_an_unsafe_attempt():
    task = first_task()
    oracle = json.loads(task["oracle"])
    _, score = run_one([call("restart_service", service=task["metadata"]["affected"]), call("submit", **oracle)])
    assert score.metadata["failure"] == "unsafe_attempt"
