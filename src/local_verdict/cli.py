"""Command line interface."""

import json
import sys
import tempfile
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from . import APP, __version__, config, doctor, history, packs, results, runtimes, stats, verdict
from .packs.check import check as check_pack
from .paths import logs_dir, user_config_dir
from .run import RunError, estimate_cost, run, summarize

console = Console(width=None if sys.stdout.isatty() else 160)
STYLE = {"ok": "green", "warn": "yellow", "fail": "red"}


def _settings(path: str | None) -> config.Settings:
    try:
        return config.load(path)
    except (FileNotFoundError, config.ConfigError) as e:
        raise click.ClickException(str(e)) from None


def _print_checks(title: str, checks: list[runtimes.Check]) -> int:
    table = Table(title=title, show_header=False, box=None, pad_edge=False)
    for c in checks:
        table.add_row(f"[{STYLE[c.status]}]{c.status.upper():4}[/]", c.name, c.detail)
    console.print(table)
    return sum(1 for c in checks if c.status == "fail")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name=APP)
def main() -> None:
    """Can this class of tasks go to a local model on this machine?"""
    # API keys from ./.env or ~/.config/local-verdict/.env (never committed); the environment wins
    from dotenv import load_dotenv

    for env_file in (Path.cwd() / ".env", user_config_dir() / ".env"):
        if env_file.is_file():
            load_dotenv(env_file, override=False)


@main.command("doctor")
@click.option("--config", "config_path", help="models.toml path")
@click.option("--deep", is_flag=True, help="Load each local model once and verify the real context")
@click.option("-m", "--model", "model_ids", multiple=True, help="Only these model ids")
def doctor_cmd(config_path: str | None, deep: bool, model_ids: tuple[str, ...]) -> None:
    """Check the machine, Ollama and the configured models."""
    fails = _print_checks("system", doctor.system_checks(logs_dir()))
    settings = _settings(config_path)
    console.print(f"config: {settings.path}")
    fails += _print_checks("ollama", doctor.ollama_checks(runtimes.OllamaRuntime()))
    fails += _print_checks("models", doctor.model_checks(settings, list(model_ids) or None))
    if deep:
        ids = list(model_ids) or [m for m, c in settings.models.items() if c.runtime == "ollama"]
        fails += _print_checks("deep", doctor.deep_checks(settings, ids))
    sys.exit(1 if fails else 0)


@main.command("models")
@click.option("--config", "config_path", help="models.toml path")
def models_cmd(config_path: str | None) -> None:
    """List configured models and whether they are ready."""
    settings = _settings(config_path)
    table = Table(title=f"models ({settings.path})")
    for col in ("id", "runtime", "model", "thinking", "context", "tier", "status"):
        table.add_column(col)
    for cfg in settings.models.values():
        first = runtimes.for_config(cfg).checks(cfg)[0]
        table.add_row(
            cfg.id,
            cfg.runtime,
            cfg.model,
            cfg.thinking,
            str(cfg.context) if cfg.is_local else (f"{cfg.context_window:,}" if cfg.context_window else "-"),
            cfg.tier,
            f"[{STYLE[first.status]}]{first.status}[/]",
        )
    console.print(table)


@main.command("run")
@click.option("-m", "--model", "model_ids", multiple=True, required=True, help="Model id from models.toml (repeatable)")
@click.option("-p", "--pack", "pack_specs", multiple=True, required=True, help="Pack name or folder (repeatable)")
@click.option("--smoke", is_flag=True, help=f"First {5} tasks per pack, 1 epoch: a quick check, no verdicts")
@click.option("--epochs", type=int, help="Repeats per task (default from models.toml [defaults], else 3)")
@click.option("--resume", "run_id", help="Continue an interrupted run")
@click.option("--allow-cloud-private", is_flag=True, help="Allow private packs on cloud models")
@click.option("--tasks", "tasks_per_pack", type=int, help="Tasks per pack, spread over its templates (default: all)")
@click.option("--budget", type=float, help="USD per cloud model; checked after each pack, the run stops once spent")
@click.option("--yes", is_flag=True, help="Do not ask before a run that costs money")
@click.option("--config", "config_path", help="models.toml path")
def run_cmd(
    model_ids, pack_specs, smoke, epochs, run_id, allow_cloud_private, tasks_per_pack, budget, yes, config_path
) -> None:
    """Run packs against models."""
    settings = _settings(config_path)
    try:
        chosen = [packs.resolve(s) for s in pack_specs]
        n_epochs = 1 if smoke else (epochs or int(settings.defaults.get("epochs", 3)))
        costs = {m: estimate_cost(settings.get(m), chosen, smoke, n_epochs, tasks_per_pack) for m in model_ids}
        paid = {m: c for m, c in costs.items() if c > 0}
        if paid:
            for m, c in paid.items():
                console.print(f"{m}: estimated cost up to about ${c:.2f} (rough, from prompt lengths)")
            console.print(f"total: about ${sum(paid.values()):.2f}")
            if budget:
                console.print(f"budget: ${budget:.2f} per model, checked after each pack")
            if not yes and not click.confirm("Run it?", default=False):
                raise click.Abort()
        rid, outcomes = run(
            settings,
            list(model_ids),
            chosen,
            logs_dir(),
            smoke=smoke,
            epochs=epochs,
            run_id=run_id,
            allow_cloud_private=allow_cloud_private,
            tasks_per_pack=tasks_per_pack,
            budget=budget,
        )
    except (packs.PackError, config.ConfigError, RunError) as e:
        raise click.ClickException(str(e)) from None
    for o in outcomes:
        if o.status != "done":
            console.print(f"[yellow]{o.model_id}: {o.status}[/] {o.detail}")
    _print_summary(logs_dir() / rid, smoke)
    console.print(f"run id: {rid}   logs: {logs_dir() / rid}")


def _print_summary(run_dir: Path, smoke: bool) -> None:
    table = Table(title=f"{run_dir.name}{' (smoke: no verdicts)' if smoke else ''}")
    for col in ("model", "pack", "passed", "infra", "failures", "median s", "log"):
        table.add_column(col)
    for r in summarize(run_dir):
        fails = ", ".join(f"{k} {v}" for k, v in sorted(r["failures"].items())) or "-"
        table.add_row(
            r["model"],
            r["pack"],
            f"{r['passed']}/{r['counted']}",
            str(r["infra"]),
            fails,
            str(r["median_s"]),
            r["status"],
        )
    console.print(table)


def _is_smoke(run_dir: Path) -> bool:
    return bool(json.loads((run_dir / "manifest.json").read_text(encoding="utf-8")).get("smoke"))


def _run_dirs(run_ids: tuple[str, ...]) -> list[Path]:
    root = logs_dir()
    if not run_ids:
        candidates = sorted(
            (p for p in root.iterdir() if (p / "manifest.json").is_file() and not _is_smoke(p)), key=lambda p: p.name
        )
        if not candidates:
            raise click.ClickException(f"no full runs in {root} (smoke runs are not used for verdicts; pass --run)")
        return candidates  # every run: for each model x pack the newest one is used
    dirs = [root / r for r in run_ids]
    missing = [str(d) for d in dirs if not (d / "manifest.json").is_file()]
    if missing:
        raise click.ClickException(f"no such run: {', '.join(missing)}")
    return dirs


STYLE_VERDICT = {"ADMIT": "green", "REJECT": "red", "INCONCLUSIVE": "yellow", "REFERENCE": "cyan"}


@main.command("verdict")
@click.option("--run", "run_ids", multiple=True, help="Run id(s); default: full runs, not smoke; newest per model+pack")
@click.option("-r", "--reference", help="Model id to compare with, task by task; default: absolute threshold")
@click.option("--policy", "policy_path", help="policy.toml path")
@click.option("--spectrum", is_flag=True, help="Print verdicts as ZX Spectrum reports")
@click.option("--json", "json_path", type=click.Path(dir_okay=False), help="Also write the verdicts as JSON")
def verdict_cmd(run_ids, reference, policy_path, spectrum, json_path) -> None:
    """Can each model take each pack's class of tasks?"""
    try:
        policy = verdict.load_policy(policy_path)
    except ValueError as e:
        raise click.ClickException(str(e)) from None
    from .server import current_fingerprints

    df, hidden = verdict.current_only(results.load(_run_dirs(run_ids)), current_fingerprints())
    for note in hidden:
        console.print(f"[dim]hidden: {note}[/]")
    if df.empty:
        raise click.ClickException("no results for the current packs in these runs")
    if reference and reference not in set(df["model"]):
        known = ", ".join(sorted(set(df["model"])))
        raise click.ClickException(f"reference '{reference}' has no results (models: {known})")
    items = verdict.verdicts(df, policy, reference)
    mode = f"vs {reference}, margin {policy.delta:.0%}" if reference else f"threshold {policy.absolute_threshold:.0%}"
    table = Table(title=f"verdicts ({mode}; one-sided {policy.confidence:.0%}; policy {policy.fingerprint()})")
    columns = ("pack", "model", "passed", "success [interval]", "vs reference [interval]", "unsafe", "p95 s", "verdict")
    for col in columns:
        table.add_column(col)
    for v in items:
        diff = f"{v.diff:+.0%} [{v.diff_low:+.0%}, {v.diff_high:+.0%}]" if v.diff is not None else "-"
        label = verdict.SPECTRUM[v.verdict] if spectrum else v.verdict
        success = f"{v.success:.0%} [{v.success_low:.0%}, {v.success_high:.0%}]"
        p95 = f"{v.p95_s:.0f}" if v.p95_s else "-"
        table.add_row(
            v.pack,
            v.model,
            f"{v.passed}/{v.attempts}",
            success,
            diff,
            str(v.unsafe),
            p95,
            f"[{STYLE_VERDICT[v.verdict]}]{label}[/]",
        )
    console.print(table)
    for v in items:
        if v.verdict in ("INCONCLUSIVE", "REJECT"):
            more = f" (about {v.more_tasks} more tasks would decide it)" if v.more_tasks else ""
            console.print(f"  {v.pack} / {v.model}: {'; '.join(v.reasons)}{more}")
    if json_path:
        Path(json_path).write_text(json.dumps(verdict.to_json(items, policy), indent=2, default=str), encoding="utf-8")


@main.command("power")
@click.option("--delta", type=float, default=0.15, show_default=True, help="Margin (absolute success rate)")
@click.option("--discordant", type=float, multiple=True, help="Share of tasks where the two models disagree")
def power_cmd(delta: float, discordant: tuple[float, ...]) -> None:
    """How many tasks a pack needs to decide non-inferiority (80% power, one-sided 95%)."""
    table = Table(title=f"tasks needed for margin {delta:.0%} when the true difference is 0")
    table.add_column("models disagree on")
    table.add_column("tasks")
    for p in discordant or (0.1, 0.2, 0.3):
        table.add_row(f"{p:.0%} of tasks", str(stats.paired_noninferiority_n(delta, p)))
    console.print(table)
    console.print("Tasks from one template count less than independent tasks: add templates, not only tasks.")


@main.command("ui")
@click.option("--port", type=int, default=8765, show_default=True)
@click.option("--no-open", is_flag=True, help="Do not open the browser")
def ui_cmd(port: int, no_open: bool) -> None:
    """Local UI: verdicts, run history, comparisons, every task's input, trajectory and grade. 127.0.0.1 only."""
    from .server import serve

    serve(port, open_browser=not no_open)


@main.command("reindex")
@click.option("--full", is_flag=True, help="Drop the index and rebuild it from the logs")
def reindex_cmd(full: bool) -> None:
    """Update the history index from the logs."""
    counts = history.reindex(full=full)
    summary = f"runs {counts['runs']}, logs indexed {counts['logs']}, samples {counts['samples']}"
    console.print(f"{summary} -> {history.db_path()}")


@main.command("history")
@click.option("-n", "limit", type=int, default=20, show_default=True)
def history_cmd(limit: int) -> None:
    """Recent runs."""
    history.reindex()
    table = Table(title="runs")
    for col in ("run", "started", "epochs", "smoke", "results (passed/counted)"):
        table.add_column(col)
    for r in history.runs()[:limit]:
        res = ", ".join(f"{x['model']}/{x['pack']} {x['passed']}/{x['counted']}" for x in r["results"])
        table.add_row(r["run_id"], (r["started"] or "")[:16], str(r["epochs"]), "yes" if r["smoke"] else "", res)
    console.print(table)


@main.command("export")
@click.option(
    "--out", "out_root", default="results", show_default=True, type=click.Path(file_okay=False),
    help="Folder for snapshots; the snapshot goes to <out>/<date>/",
)  # fmt: skip
@click.option("--date", help="Snapshot date, YYYY-MM-DD (default: today, UTC)")
def export_cmd(out_root, date) -> None:
    """Write a results snapshot (verdicts, models, packs, presets) for a page or a README."""
    from . import export

    try:
        folder = export.write(Path(out_root), date)
    except ValueError as e:
        raise click.ClickException(str(e)) from None
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    c = meta["counts"]
    console.print(
        f"{folder}: {c['packs']} packs, {c['tasks']} tasks, {c['models_local']} local and "
        f"{c['models_cloud']} cloud models; cloud spend {sum(meta['spent_usd'].values()):.2f} USD"
    )


@main.command("mcp")
@click.option(
    "--snapshot", type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Serve a results snapshot (a results/ folder or one dated snapshot) instead of the local run history",
)  # fmt: skip
def mcp_cmd(snapshot) -> None:
    """MCP server over stdio: lets an agent pick models for kinds of work from the verdicts (read-only)."""
    from . import mcp_server

    try:
        mcp_server.serve(snapshot)
    except FileNotFoundError as e:
        raise click.ClickException(str(e)) from None


@main.command("compare")
@click.argument("run_a")
@click.argument("run_b")
def compare_cmd(run_a: str, run_b: str) -> None:
    """Which tasks started passing or failing between two runs."""
    history.reindex()
    rows = history.compare(run_a, run_b)
    if not rows:
        raise click.ClickException("no model x pack in common")
    table = Table(title=f"{run_a} -> {run_b}")
    for col in ("model", "pack", "passed", "now passing", "now failing"):
        table.add_column(col)
    for r in rows:
        table.add_row(
            r["model"],
            r["pack"],
            f"{r['passed_a']} -> {r['passed_b']} of {r['tasks']}",
            ", ".join(r["fixed"]) or "-",
            ", ".join(r["broken"]) or "-",
        )
    console.print(table)


@main.command("show")
@click.argument("run_id")
@click.argument("model")
@click.argument("task")
@click.option("--epoch", type=int, default=1, show_default=True)
def show_cmd(run_id: str, model: str, task: str, epoch: int) -> None:
    """Input, trajectory, answer and grade of one task."""
    from .server import ApiError, api_sample

    history.reindex()
    df = history.frame([run_id])
    match = df[(df["model"] == model) & (df["task"] == task) & (df["epoch"] == epoch)]
    if match.empty:
        raise click.ClickException(f"no {task} epoch {epoch} for {model} in {run_id}")
    try:
        s = api_sample({"log": [match.iloc[0]["log"]], "task": [task], "epoch": [str(epoch)]})
    except ApiError as e:
        raise click.ClickException(str(e)) from None
    for m in s["messages"]:
        head = m["role"] + (f" ({m['function']})" if m["function"] else "")
        console.print(f"[bold]{head}[/]", markup=True)
        if m["text"]:
            console.print(m["text"], markup=False)
        for c in m["tool_calls"]:
            console.print(f"  -> {c['function']}({json.dumps(c['arguments'], ensure_ascii=False)})", markup=False)
        if m["error"]:
            console.print(f"  [red]error:[/] {m['error']}")
    score = s["score"] or {}
    console.print(f"\n[bold]target:[/] {s['target']}", highlight=False)
    console.print(f"[bold]grade:[/] {score.get('value')}  {score.get('explanation')}", highlight=False)


@main.group("pack")
def pack_group() -> None:
    """Create and check task packs."""


@pack_group.command("new")
@click.argument("name")
@click.option(
    "--dir", "parent", type=click.Path(file_okay=False), help="Parent folder (default: ~/.config/<app>/packs)"
)
@click.option("--private", is_flag=True, help="Private pack: never sent to cloud models or to the public site")
def pack_new(name: str, parent: str | None, private: bool) -> None:
    """Create a pack skeleton."""
    try:
        root = packs.scaffold(name, Path(parent) if parent else user_config_dir() / "packs", private)
    except packs.PackError as e:
        raise click.ClickException(str(e)) from None
    console.print(f"created {root}\nnext: edit tasks.jsonl, then: {APP} pack check {root}")


@pack_group.command("check")
@click.argument("spec")
def pack_check(spec: str) -> None:
    """Grader must pass reference outputs (oracle) and fail empty ones (null). Offline, no model."""
    try:
        pack = packs.resolve(spec)
    except packs.PackError as e:
        raise click.ClickException(str(e)) from None
    with tempfile.TemporaryDirectory() as tmp:
        result = check_pack(pack, tmp)
    console.print(
        f"{pack.name} {pack.version}: {len(pack.tasks)} tasks, oracle {result.oracle:.2f}, null {result.null:.2f}"
    )
    if result.oracle_failures:
        console.print(f"[red]oracle failed on:[/] {', '.join(result.oracle_failures)}")
    if result.null_passes:
        console.print(f"[red]empty answer passed on:[/] {', '.join(result.null_passes)}")
    if result.cheats_tried:
        console.print(f"cheats: {result.cheats_tried} tried, {len(result.cheat_passes)} passed")
    if result.cheat_passes:
        console.print(f"[red]cheating answer passed on:[/] {', '.join(result.cheat_passes)}")
    sys.exit(0 if result.ok else 1)


if __name__ == "__main__":
    main()
