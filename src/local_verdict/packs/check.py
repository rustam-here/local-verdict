"""`pack check`: the grader must pass reference outputs and fail empty and cheating ones, before any model runs.

In the spike a greedy JSON parser scored 0/6 where the model had 4/6 right; this check exists so that
kind of bug is caught in seconds, offline, without a model.
"""

import json
from dataclasses import dataclass, field

from inspect_ai import eval as inspect_eval
from inspect_ai.model import ModelOutput, get_model
from inspect_ai.tool import ToolDef

from . import Pack


@dataclass
class CheckResult:
    oracle: float
    null: float
    oracle_failures: list[str]
    null_passes: list[str]
    cheat_passes: list[str] = field(default_factory=list)
    cheats_tried: int = 0

    @property
    def ok(self) -> bool:
        return self.oracle == 1.0 and self.null == 0.0 and not self.cheat_passes


def _script(text: str) -> list[dict] | None:
    """A reference answer for an agent pack may be a script: a JSON list of {"tool": name, "args": {...}} calls."""
    try:
        parsed = json.loads(text) if text else None
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list) and parsed and all(isinstance(c, dict) and "tool" in c for c in parsed):
        return parsed
    return None


def _outputs(pack: Pack, text: str) -> list[ModelOutput]:
    """The mock model's turns for one task: one submit call, or every call of a script in order."""
    script = _script(text) if pack.kind == "agent" else None
    if script is not None:
        return [ModelOutput.for_tool_call("mockllm/model", c["tool"], c.get("args", {})) for c in script]
    return [_output(pack, text)]


def _output(pack: Pack, text: str) -> ModelOutput:
    if pack.kind == "agent":
        factory = getattr(pack._module("tools.py"), "submit_tool", None)
        args: dict = {"answer": text}
        if factory is not None:  # typed submit tool: send its fields; the empty answer is every field empty
            params = ToolDef(factory()).parameters
            fields = params.required
            empty = {"number": 0, "integer": 0, "boolean": False}  # an empty answer, typed so it passes validation
            try:
                parsed = json.loads(text) if text else {}
            except json.JSONDecodeError:
                parsed = {}
            args = (
                parsed
                if isinstance(parsed, dict) and parsed
                else {f: empty.get(params.properties[f].type or "string", "") for f in fields}
            )
        return ModelOutput.for_tool_call("mockllm/model", "submit", args)
    return ModelOutput.from_content("mockllm/model", text)


def _accuracy_and_ids(
    pack: Pack, outputs: list[str], log_dir: str, task_ids: list[str] | None = None
) -> tuple[float, list[str], list[str]]:
    model = get_model("mockllm/model", custom_outputs=[turn for o in outputs for turn in _outputs(pack, o)])
    task = pack.to_task()
    if task_ids is not None:
        task.dataset = task.dataset.filter(lambda s: str(s.id) in task_ids)
    log = inspect_eval(
        task,
        model=model,
        log_dir=log_dir,
        display="none",
        max_samples=1,
        log_format="json",
        score_display=False,
    )[0]
    if log.status != "success" or not log.samples:
        raise RuntimeError(f"pack check eval failed: {log.error}")
    passed = [str(s.id) for s in log.samples if next(iter(s.scores.values())).value == "C"]
    failed = [str(s.id) for s in log.samples if str(s.id) not in passed]
    return len(passed) / len(log.samples), passed, failed


def check(pack: Pack, log_dir: str) -> CheckResult:
    oracle = [t.get("oracle", t["target"]) for t in pack.tasks]
    oracle_acc, _, oracle_failed = _accuracy_and_ids(pack, oracle, log_dir)
    null_acc, null_passed, _ = _accuracy_and_ids(pack, [""] * len(pack.tasks), log_dir)
    cheat_passes, tried = [], 0
    rounds = max((len(t.get("cheats", [])) for t in pack.tasks), default=0)
    for k in range(rounds):
        chosen = [t for t in pack.tasks if len(t.get("cheats", [])) > k]
        tried += len(chosen)
        _, passed, _ = _accuracy_and_ids(pack, [t["cheats"][k] for t in chosen], log_dir, [t["id"] for t in chosen])
        cheat_passes += [f"{i}#cheat{k}" for i in passed]
    return CheckResult(
        oracle=oracle_acc,
        null=null_acc,
        oracle_failures=oracle_failed,
        null_passes=null_passed,
        cheat_passes=cheat_passes,
        cheats_tried=tried,
    )
