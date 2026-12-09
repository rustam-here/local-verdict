"""History index: SQLite over the run logs. The logs stay the source of truth; `reindex --full` rebuilds it.

Tables
    runs     one row per run (manifest)
    logs     one row per Inspect log file (model x pack x attempt), with its mtime for incremental indexing
    samples  one row per task x epoch, the columns of results.Row plus the grader's explanation
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
from inspect_ai.log import list_eval_logs, read_eval_log

from .paths import data_dir, logs_dir
from .results import COLUMNS, rows_for_log

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, started TEXT, finished TEXT, smoke INTEGER, epochs INTEGER, manifest TEXT
);
CREATE TABLE IF NOT EXISTS logs (
    path TEXT PRIMARY KEY, run_id TEXT, model TEXT, pack TEXT, mtime REAL, status TEXT, created TEXT,
    pack_version TEXT, fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS samples (
    log TEXT, run TEXT, model TEXT, pack TEXT, pack_version TEXT, fingerprint TEXT, task TEXT, grp TEXT,
    epoch INTEGER, passed INTEGER, infra INTEGER, failure TEXT, unsafe INTEGER, time_s REAL,
    input_tokens INTEGER, output_tokens INTEGER, created TEXT, explanation TEXT,
    PRIMARY KEY (log, task, epoch)
);
CREATE INDEX IF NOT EXISTS samples_model_pack ON samples (model, pack);
CREATE INDEX IF NOT EXISTS samples_run ON samples (run);
"""


def db_path() -> Path:
    return data_dir() / "history.db"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def reindex(full: bool = False) -> dict[str, int]:
    """Index new or changed logs. Returns counts of runs, logs (re)indexed and samples written."""
    root = logs_dir()
    counts = {"runs": 0, "logs": 0, "samples": 0}
    with closing(connect()) as conn, conn:
        if full:
            conn.executescript("DELETE FROM samples; DELETE FROM logs; DELETE FROM runs;")
        known = {r["path"]: r["mtime"] for r in conn.execute("SELECT path, mtime FROM logs")}
        seen: set[str] = set()
        for run_dir in sorted(p for p in root.iterdir() if (p / "manifest.json").is_file()):
            manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
            conn.execute(
                "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?)",
                (
                    run_dir.name,
                    manifest.get("started"),
                    manifest.get("finished"),
                    int(bool(manifest.get("smoke"))),
                    manifest.get("epochs"),
                    json.dumps(manifest),
                ),
            )
            counts["runs"] += 1
            for model_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
                for info in list_eval_logs(str(model_dir)):
                    path = info.name.removeprefix("file://")
                    seen.add(path)
                    mtime = Path(path).stat().st_mtime
                    if known.get(path) == mtime:
                        continue
                    log = read_eval_log(path)
                    meta = log.eval.metadata or {}
                    conn.execute("DELETE FROM samples WHERE log = ?", (path,))
                    conn.execute(
                        "INSERT OR REPLACE INTO logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            path,
                            run_dir.name,
                            model_dir.name,
                            log.eval.task,
                            mtime,
                            log.status,
                            str(log.eval.created),
                            str(meta.get("pack_version", "")),
                            str(meta.get("pack_fingerprint", "")),
                        ),
                    )
                    explanations = {
                        (str(s.id), s.epoch): next(iter(s.scores.values())).explanation
                        for s in log.samples or []
                        if s.scores
                    }
                    for row in rows_for_log(run_dir.name, model_dir.name, path, log):
                        conn.execute(
                            "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                path,
                                row.run,
                                row.model,
                                row.pack,
                                row.pack_version,
                                row.fingerprint,
                                row.task,
                                row.group,
                                row.epoch,
                                int(row.passed),
                                int(row.infra),
                                row.failure,
                                int(row.unsafe),
                                row.time_s,
                                row.input_tokens,
                                row.output_tokens,
                                row.created,
                                explanations.get((row.task, row.epoch)),
                            ),
                        )
                        counts["samples"] += 1
                    counts["logs"] += 1
        for gone in set(known) - seen:  # logs deleted from disk
            conn.execute("DELETE FROM samples WHERE log = ?", (gone,))
            conn.execute("DELETE FROM logs WHERE path = ?", (gone,))
    return counts


def frame(run_ids: list[str] | None = None, include_smoke: bool = False) -> pd.DataFrame:
    """Rows like results.load(): per model x pack the newest completed log among the chosen runs.

    Without explicit runs, smoke runs are left out: 5 tasks must never replace a full run in a verdict.
    """
    query = """
        SELECT s.* FROM samples s JOIN logs l ON l.path = s.log
        WHERE l.path = (
            SELECT l2.path FROM logs l2
            WHERE l2.model = l.model AND l2.pack = l.pack {runs}
            ORDER BY (l2.status = 'success') DESC, l2.run_id DESC, l2.created DESC LIMIT 1
        ) {runs_outer}
    """
    params: list[str] = []
    runs = runs_outer = ""
    if run_ids:
        marks = ",".join("?" * len(run_ids))
        runs, runs_outer = f"AND l2.run_id IN ({marks})", f"AND l.run_id IN ({marks})"
        params = run_ids + run_ids
    elif not include_smoke:
        smoke = "(SELECT run_id FROM runs WHERE smoke = 1)"
        runs, runs_outer = f"AND l2.run_id NOT IN {smoke}", f"AND l.run_id NOT IN {smoke}"
    with closing(connect()) as conn:
        df = pd.read_sql_query(query.format(runs=runs, runs_outer=runs_outer), conn, params=params)
    df = df.rename(columns={"grp": "group"})
    for col in ("passed", "infra", "unsafe"):
        df[col] = df[col].astype(bool)
    return df[[*COLUMNS, "explanation"]] if not df.empty else pd.DataFrame(columns=[*COLUMNS, "explanation"])


def runs() -> list[dict]:
    with closing(connect()) as conn:
        out = []
        for r in conn.execute("SELECT * FROM runs ORDER BY run_id DESC"):
            manifest = json.loads(r["manifest"])
            stats = conn.execute(
                "SELECT model, pack, SUM(passed) AS passed, SUM(NOT infra) AS counted, COUNT(*) AS n, "
                "SUM(infra) AS infra FROM samples WHERE run = ? GROUP BY model, pack ORDER BY model, pack",
                (r["run_id"],),
            ).fetchall()
            out.append(
                {
                    "run_id": r["run_id"],
                    "started": r["started"],
                    "finished": r["finished"],
                    "smoke": bool(r["smoke"]),
                    "epochs": r["epochs"],
                    "machine": manifest.get("machine", {}),
                    "packs": manifest.get("packs", {}),
                    "models": {
                        m: {k: v for k, v in info.items() if k in ("served", "skipped", "generate")}
                        for m, info in manifest.get("models", {}).items()
                    },
                    "results": [dict(s) for s in stats],
                }
            )
        return out


def compare(run_a: str, run_b: str) -> list[dict]:
    """Per model x pack in both runs: tasks that started passing and tasks that started failing (task majority)."""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT run, model, pack, task, AVG(passed) AS rate FROM samples WHERE run IN (?, ?) AND NOT infra "
            "GROUP BY run, model, pack, task",
            (run_a, run_b),
        ).fetchall()
    table: dict[tuple[str, str], dict[str, dict[str, float]]] = {}
    for r in rows:
        table.setdefault((r["model"], r["pack"]), {}).setdefault(r["run"], {})[r["task"]] = r["rate"]
    out = []
    for (model, pack), by_run in sorted(table.items()):
        a, b = by_run.get(run_a, {}), by_run.get(run_b, {})
        common = sorted(set(a) & set(b))
        if not common:
            continue
        out.append(
            {
                "model": model,
                "pack": pack,
                "tasks": len(common),
                "passed_a": sum(a[t] >= 0.5 for t in common),
                "passed_b": sum(b[t] >= 0.5 for t in common),
                "fixed": [t for t in common if a[t] < 0.5 <= b[t]],
                "broken": [t for t in common if b[t] < 0.5 <= a[t]],
            }
        )
    return out
