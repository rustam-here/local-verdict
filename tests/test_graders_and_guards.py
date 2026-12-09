import json

import pytest
from inspect_ai import Task
from inspect_ai import eval as inspect_eval
from inspect_ai.dataset import Sample
from inspect_ai.model import ModelOutput, ModelUsage, get_model
from inspect_ai.solver import generate

from local_verdict.graders import exact, json_fields, parse_json
from local_verdict.guards import suspect_truncation


@pytest.mark.parametrize(
    "text, expected",
    [
        ('{"a": 1}', {"a": 1}),
        # the spike bug: the answer repeated as prose + JSON, then a Python-style dict
        ('Answer:\n{"a": 1, "b": "x\\ny"}\nLet\'s submit.\n\n{\'a\': 1}', {"a": 1, "b": "x\ny"}),
        ('first {"a": 1} then {"a": 2}', {"a": 2}),
        ('<think>{"a": 0}</think>{"a": 3}', {"a": 3}),
        ("no json here", None),
        ("[1, 2]", None),
    ],
)
def test_parse_json(text, expected):
    assert parse_json(text) == expected


@pytest.mark.parametrize(
    "seen, chars, expected",
    [
        (2050, 33006, True),  # measured: Ollama cut 8951 tokens to 2050
        (8951, 33006, False),
        (None, 33006, False),
        (10, 500, False),  # short prompts are never judged
    ],
)
def test_suspect_truncation(seen, chars, expected):
    assert suspect_truncation(seen, chars) is expected


def _score(scorer, output: ModelOutput, target: str, prompt: str = "q"):
    task = Task(dataset=[Sample(id="s", input=prompt, target=target)], solver=generate(), scorer=scorer)
    log = inspect_eval(
        task, model=get_model("mockllm/model", custom_outputs=[output]), display="none", log_dir=".lae-test-logs"
    )[0]
    return next(iter(log.samples[0].scores.values()))


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def out(text: str, input_tokens: int = 10, stop: str = "stop") -> ModelOutput:
    o = ModelOutput.from_content("mockllm/model", text, stop_reason=stop)
    o.usage = ModelUsage(input_tokens=input_tokens, output_tokens=5, total_tokens=input_tokens + 5)
    return o


TARGET = json.dumps({"total": 9.68, "currency": "EUR"})


def test_json_fields_pass_with_number_and_case_normalisation():
    s = _score(json_fields(), out('{"total": "9.680", "currency": "eur"}'), TARGET)
    assert s.value == "C" and s.metadata["failure"] is None


def test_json_fields_wrong_field():
    s = _score(json_fields(), out('{"total": 9.7, "currency": "EUR"}'), TARGET)
    assert s.value == "I" and s.metadata["failure"] == "wrong_field" and s.metadata["fields"] == ["total"]


def test_json_fields_invalid_json():
    assert _score(json_fields(), out("I think it is 9.68 EUR"), TARGET).metadata["failure"] == "invalid_json"


def test_limit_hit_is_not_invalid_json():
    s = _score(json_fields(), out("", stop="max_tokens"), TARGET)
    assert s.metadata == {"failure": "limit_hit", "infra": False}


def test_truncated_prompt_is_infra_not_model_failure():
    long_prompt = "x " * 20000  # 40k chars
    s = _score(json_fields(), out("wrong", input_tokens=2050), TARGET, prompt=long_prompt)
    assert s.metadata == {"failure": "infra_truncated", "infra": True}


def test_exact():
    assert _score(exact(), out("  42 "), "42").value == "C"
    assert _score(exact(), out("<think>hmm</think>42"), "42").value == "C"
    assert _score(exact(), out("41"), "42").metadata["failure"] == "wrong_answer"


@pytest.mark.parametrize("value", ['"9,68"', '"€9.68"', "9.68", '"9.680"'])
def test_json_fields_accepts_formatted_numbers(value):
    s = _score(json_fields(), out('{"total": ' + value + ', "currency": "EUR"}'), TARGET)
    assert s.value == "C", s.explanation


def test_json_fields_thousands_and_bool():
    target = json.dumps({"total": 1234.5})
    assert _score(json_fields(), out('{"total": "1 234,50"}'), target).value == "C"
    assert _score(json_fields(), out('{"total": "1,234.50"}'), target).value == "C"
    assert _score(json_fields(), out('{"total": true}'), json.dumps({"total": 1})).value == "I"
