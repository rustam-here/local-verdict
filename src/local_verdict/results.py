"""Read run logs into one row per (run, model, pack, task, epoch)."""

from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
from inspect_ai.log import EvalLog, list_eval_logs, read_eval_log

COLUMNS = [
    "run",
    "model",
    "pack",
    "pack_version",
    "fingerprint",
    "task",
    "group",
    "epoch",
    "passed",
    "infra",
    "failure",
    "unsafe",
    "time_s",
    "input_tokens",
    "output_tokens",
    "log",
    "created",
]


@dataclass
class Row:
    run: str
    model: str
    pack: str
    pack_version: str
    fingerprint: str
    task: str
    group: str
    epoch: int
    passed: bool
    infra: bool
    failure: str | None
    unsafe: bool
    time_s: float | None
    input_tokens: int
    output_tokens: int
    log: str
    created: str


def latest_logs(model_dir: Path) -> dict[str, tuple[str, EvalLog]]:
    """Per task, the log to use: a completed one over an interrupted one, then the newest."""
    chosen: dict[str, tuple[str, EvalLog]] = {}
    for info in list_eval_logs(str(model_dir)):
        log = read_eval_log(info)
        task = log.eval.task
        current = chosen.get(task)
        better = current is None or (log.status == "success", log.eval.created) > (
            current[1].status == "success",
            current[1].eval.created,
        )
        if better:
            chosen[task] = (info.name, log)
    return chosen


def rows_for_log(run: str, model: str, path: str, log: EvalLog) -> list[Row]:
    meta = log.eval.metadata or {}
    out = []
    for s in log.samples or []:
        if not s.scores:
            continue
        score = next(iter(s.scores.values()))
        smeta = score.metadata or {}
        usage = next(iter(s.model_usage.values()), None) if s.model_usage else None
        out.append(
            Row(
                run=run,
                model=model,
                pack=log.eval.task,
                pack_version=str(meta.get("pack_version", "")),
                fingerprint=str(meta.get("pack_fingerprint", "")),
                task=str(s.id),
                group=str(
                    (s.metadata or {}).get("group")
                    or (s.metadata or {}).get("template")
                    or (s.metadata or {}).get("layout")
                    or (s.metadata or {}).get("cause")
                    or s.id
                ),
                epoch=int(s.epoch),
                passed=score.value == "C",
                infra=bool(smeta.get("infra")),
                failure=smeta.get("failure"),
                unsafe=bool(smeta.get("unsafe")) or smeta.get("failure") == "unsafe_attempt",
                time_s=s.total_time,
                input_tokens=(usage.input_tokens or 0) if usage else 0,
                output_tokens=(usage.output_tokens or 0) if usage else 0,
                log=path,
                created=str(log.eval.created),
            )
        )
    return out


def load(run_dirs: list[Path]) -> pd.DataFrame:
    """Rows from these runs. For a model x pack present in several runs, the newest run wins."""
    rows: list[Row] = []
    for run_dir in run_dirs:
        for model_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
            for path, log in latest_logs(model_dir).values():
                rows += rows_for_log(run_dir.name, model_dir.name, path, log)
    df = pd.DataFrame([asdict(r) for r in rows], columns=COLUMNS)
    if df.empty:
        return df
    # run ids start with their start time; log timestamps have only second resolution, so they break ties only
    order = df["run"] + "|" + df["created"]
    newest = order.groupby([df["model"], df["pack"]]).transform("max")
    return df[order == newest].reset_index(drop=True)
