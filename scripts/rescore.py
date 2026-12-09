"""Re-grade recorded answers after a grader fix, without calling any model again.

Runs the current code of a deterministic grader over the logs of the given packs and records every changed grade
with Inspect's score edit: the original score stays in the log's history, with the author and the reason.
Paid (read-only) logs are made writable for the edit and locked again.

    uv run python scripts/rescore.py --pack fabrication-guarded --pack fabrication-unguarded --version 0.5.0 \\
        --reason "grader fix: refusal phrases" --dry-run
"""

import argparse
import importlib
import importlib.util
import json
from collections import Counter
from contextlib import closing
from pathlib import Path

from inspect_ai.log import read_eval_log, write_eval_log
from inspect_ai.log._edit import ProvenanceData
from inspect_ai.log._score import edit_score
from inspect_ai.scorer._metric import ScoreEdit

from local_verdict import history

# the graders package exports the scorer under the module's name, so import the module itself
fabrication = importlib.import_module("local_verdict.graders.fabrication")


def _summarize():
    spec = importlib.util.spec_from_file_location("summarize_grader", Path("packs/summarize/grader.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def summarize_failure(sample, want) -> str | None:
    """Same order of checks as packs/summarize/grader.py; the word count comes from the shared code."""
    g = _summarize()
    summary = g.THINK.sub("", sample.output.completion or "").strip()
    text = sample.input if isinstance(sample.input, str) else "\n".join(getattr(m, "text", "") for m in sample.input)
    source = text.split("Text:\n", 1)[-1]
    if g.missing_points(summary, want["points"]):
        return "missed_point"
    if g.invented_numbers(summary, source):
        return "invented_number"
    if len(g.words(summary)) > want["max_words"]:
        return "too_long"
    return None if summary else "no_answer"


# pack scorer name -> function(sample, target) returning a failure label or None
GRADERS = {
    "fabrication": lambda sample, want: fabrication.judge(
        sample.output.completion or "", want["kind"], want.get("claims", []), want.get("allowed")
    ),
    "summary_grader": summarize_failure,
}


def rescore_log(path: str, reason: str, dry_run: bool) -> Counter:
    log = read_eval_log(path)
    changed = Counter()
    edits = []
    for s in log.samples or []:
        for name, score in (s.scores or {}).items():
            grade = GRADERS.get(name)
            if grade is None or (score.metadata or {}).get("infra"):
                continue
            want = json.loads(s.target if isinstance(s.target, str) else s.target[0])
            failure = grade(s, want)
            value = "C" if failure is None else "I"
            if value != score.value:
                changed[f"{score.value}->{value}"] += 1
                metadata = {**(score.metadata or {}), "failure": failure}
                edits.append((s.id, s.epoch, name, value, metadata))
    if edits and not dry_run:
        for sample_id, epoch, name, value, metadata in edits:
            edit = ScoreEdit(
                value=value,
                metadata=metadata,
                provenance=ProvenanceData(author="rescore.py", reason=reason),
            )
            edit_score(log, sample_id, name, edit, epoch=epoch)
        file = Path(path)
        mode = file.stat().st_mode
        file.chmod(0o644)
        try:
            write_eval_log(log, path)
        finally:
            file.chmod(mode)
    return changed


def main(a):
    with closing(history.connect()) as c:
        marks = ",".join("?" * len(a.pack))
        logs = [
            r[0]
            for r in c.execute(
                f"select path from logs where pack in ({marks}) and pack_version = ?", [*a.pack, a.version]
            )
        ]
    total = Counter()
    for path in logs:
        changed = rescore_log(path, a.reason, a.dry_run)
        if changed:
            print(f"{Path(path).parent.parent.name}/{Path(path).parent.name}/{Path(path).name}: {dict(changed)}")
        total += changed
    print(f"{len(logs)} logs, changed grades: {dict(total)}{' (dry run)' if a.dry_run else ''}")
    if not a.dry_run:
        history.reindex()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", action="append", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--reason", required=True)
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args())
