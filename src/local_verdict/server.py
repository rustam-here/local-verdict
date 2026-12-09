"""Local UI server: JSON API over the history index, plus the built frontend. Listens on 127.0.0.1 only.

No auth: it never listens on other interfaces, and requests whose Host header is not localhost are refused
(DNS rebinding). No third-party requests: the frontend is served from the package.
"""

import json
import math
import mimetypes
import signal
import sys
import threading
import time
import webbrowser
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from inspect_ai.log import read_eval_log_sample

from . import config, history, packs, verdict
from .paths import logs_dir

WEB = Path(__file__).resolve().parent / "web"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
# img-src data: shows the page images a vision model was given
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


def _clean(obj: Any) -> Any:
    """NaN and infinity are not JSON: pandas gaps become null."""
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_clean(v) for v in obj]
    return obj


def _runs_param(q: dict[str, list[str]]) -> list[str] | None:
    raw = (q.get("runs") or [""])[0]
    return [r for r in raw.split(",") if r] or None


def _log_path(raw: str) -> str:
    """Only log files under the logs directory may be opened."""
    path = Path(raw).resolve()
    if logs_dir().resolve() not in path.parents or path.suffix != ".eval":
        raise ApiError(HTTPStatus.FORBIDDEN, "not a log of this tool")
    return str(path)


def _message(m: Any) -> dict[str, Any]:
    return {
        "role": m.role,
        "text": m.text or "",
        "tool_calls": [
            {"id": c.id, "function": c.function, "arguments": c.arguments}
            for c in (getattr(m, "tool_calls", None) or [])
        ],
        "function": getattr(m, "function", None),
        "error": (m.error.message if getattr(m, "error", None) else None),
        # images the model saw (vision packs), as data URIs
        "images": [
            c.image for c in (m.content if isinstance(m.content, list) else []) if getattr(c, "type", "") == "image"
        ]
        if isinstance(m.content, list)
        else [],
    }


def pack_layout(names: list[str]) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Packs by category, in the order of categories.toml; packs without a known category go to "Other"."""
    by_name = {p.name: p for p in _all_packs()}
    known = packs.categories()
    ids = {c["id"] for c in known}
    layout = []
    for c in [*known, {"id": "", "title": "Other", "description": ""}]:

        def home(n: str) -> str:
            cat = by_name[n].category if n in by_name else ""
            return cat if cat in ids else ""

        members = [n for n in names if home(n) == c["id"]]
        if members:
            layout.append({**c, "packs": members})
    return layout, {n: (by_name[n].tags if n in by_name else []) for n in names}


def current_fingerprints() -> dict[str, str]:
    return {p.name: p.fingerprint() for p in _all_packs()}


def api_verdicts(q: dict[str, list[str]]) -> dict[str, Any]:
    df, hidden = verdict.current_only(history.frame(_runs_param(q)), current_fingerprints())
    reference = (q.get("reference") or [""])[0] or None
    policy = verdict.load_policy()
    if df.empty:
        return {"policy": {}, "verdicts": [], "models": [], "packs": [], "hidden": hidden}
    if reference and reference not in set(df["model"]):
        raise ApiError(HTTPStatus.BAD_REQUEST, f"reference {reference} has no results")
    out = verdict.to_json(verdict.verdicts(df.drop(columns=["explanation"]), policy, reference), policy)
    out["models"], out["kinds"] = local_first(sorted(set(df["model"])))
    out["info"] = model_info(out["models"])
    out["local_machine"] = local_machines(out["info"], out["kinds"])
    out["packs"] = sorted(set(df["pack"]))
    out["categories"], out["pack_tags"] = pack_layout(out["packs"])
    out["hidden"] = hidden
    return out


def api_recommend(q: dict[str, list[str]]) -> dict[str, Any]:
    """The smallest set of models with the best results on the chosen packs (absolute rates, current packs only)."""
    from .recommend import recommend

    df, _ = verdict.current_only(history.frame(None), current_fingerprints())
    policy = verdict.load_policy()
    names = sorted(set(df["pack"])) if not df.empty else []
    layout, _ = pack_layout(names)
    known = set(names)
    presets = [{**p, "packs": [n for n in p["packs"] if n in known]} for p in packs.presets()]
    out: dict[str, Any] = {"categories": layout, "presets": presets, "result": None}
    chosen = [n for n in (q.get("packs") or [""])[0].split(",") if n in known]
    if df.empty or not chosen:
        return out
    rows = verdict.to_json(verdict.verdicts(df.drop(columns=["explanation"]), policy, None), policy)["verdicts"]
    scope = (q.get("scope") or ["local"])[0]
    tol = int((q.get("tol") or ["0"])[0] or 0)
    kinds = model_kinds(sorted(set(df["model"])))
    out["result"] = recommend(
        rows,
        chosen,
        kinds,
        scope="all" if scope == "all" else "local",
        tolerance_pp=max(0, min(tol, 20)),
        threshold=policy.absolute_threshold,
    )
    out["info"] = model_info(out["result"]["models"])
    out["local_machine"] = local_machines(model_info(sorted(kinds)), kinds)
    return out


def api_results(q: dict[str, list[str]]) -> dict[str, Any]:
    model, pack = (q.get("model") or [""])[0], (q.get("pack") or [""])[0]
    df = history.frame(_runs_param(q))
    df = df[(df["model"] == model) & (df["pack"] == pack)]
    tasks: dict[str, dict[str, Any]] = {}
    for r in df.sort_values(["task", "epoch"]).itertuples():
        t = tasks.setdefault(r.task, {"task": r.task, "group": r.group, "epochs": [], "log": r.log, "run": r.run})
        t["epochs"].append(
            {
                "epoch": r.epoch,
                "passed": bool(r.passed),
                "infra": bool(r.infra),
                "failure": r.failure,
                "unsafe": bool(r.unsafe),
                "time_s": r.time_s,
                "explanation": r.explanation,
                "tokens": int(r.input_tokens) + int(r.output_tokens),
            }
        )
    return {"model": model, "pack": pack, "tasks": list(tasks.values())}


def api_sample(q: dict[str, list[str]]) -> dict[str, Any]:
    path = _log_path((q.get("log") or [""])[0])
    task, epoch = (q.get("task") or [""])[0], int((q.get("epoch") or ["1"])[0])
    try:
        s = read_eval_log_sample(
            path, id=task, epoch=epoch, resolve_attachments=True
        )  # images are stored as attachments
    except (IndexError, KeyError, ValueError) as e:
        raise ApiError(HTTPStatus.NOT_FOUND, f"no sample {task} epoch {epoch}: {e}") from None
    score = next(iter(s.scores.values())) if s.scores else None
    usage = next(iter(s.model_usage.values()), None) if s.model_usage else None
    return {
        "task": str(s.id),
        "epoch": s.epoch,
        "target": s.target,
        "metadata": {k: v for k, v in (s.metadata or {}).items() if k != "world"},
        "messages": [_message(m) for m in s.messages],
        "output": s.output.completion if s.output else "",
        "score": (
            {"value": score.value, "explanation": score.explanation, "metadata": score.metadata} if score else None
        ),
        "time_s": s.total_time,
        "usage": usage.model_dump() if usage else None,
        "limit": s.limit.type if s.limit else None,
    }


def _all_packs() -> list[packs.Pack]:
    found: dict[str, packs.Pack] = {}
    for base in packs.search_dirs():
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if (d / "pack.toml").is_file() and d.name not in found:
                    try:
                        found[d.name] = packs.load(d)
                    except packs.PackError:
                        continue
    return list(found.values())


def api_packs(_: dict[str, list[str]]) -> dict[str, Any]:
    return {
        "packs": [
            {
                "name": p.name,
                "version": p.version,
                "description": p.description,
                "kind": p.kind,
                "visibility": p.visibility,
                "tasks": len(p.tasks),
                "group_by": p.group_by,
                "groups": len({p.group_of(t) for t in p.tasks}),
                "category": p.category,
                "tags": p.tags,
                "path": str(p.path),
            }
            for p in _all_packs()
        ],
        "categories": packs.categories(),
    }


def api_pack(q: dict[str, list[str]]) -> dict[str, Any]:
    name = (q.get("name") or [""])[0]
    pack = next((p for p in _all_packs() if p.name == name), None)
    if pack is None:
        raise ApiError(HTTPStatus.NOT_FOUND, f"no pack {name}")
    df = history.frame(None, include_smoke=True)  # the task browser shows every answer, smoke runs too
    df = df[df["pack"] == name]
    outcome: dict[str, dict[str, Any]] = {}
    for r in df.itertuples():
        cell = outcome.setdefault(r.task, {}).setdefault(r.model, {"passed": 0, "n": 0, "log": r.log, "epoch": r.epoch})
        cell["n"] += 0 if r.infra else 1
        cell["passed"] += int(r.passed)
    tasks = []
    for t in pack.tasks:
        meta = {k: v for k, v in t.get("metadata", {}).items() if k != "world"}
        tasks.append(
            {
                "id": t["id"],
                "group": pack.group_of(t),
                "input": t["input"],
                "target": t["target"],
                "metadata": meta,
                "world": t.get("metadata", {}).get("world"),
                "results": outcome.get(t["id"], {}),
            }
        )
    return {
        "name": pack.name,
        "version": pack.version,
        "description": pack.description,
        "category": pack.category,
        "tags": pack.tags,
        "kind": pack.kind,
        "system": pack.system,
        "models": local_first(sorted(set(df["model"])))[0],
        "kinds": model_kinds(sorted(set(df["model"]))),
        "info": model_info(sorted(set(df["model"]))),
        "tasks": tasks,
    }


def api_models(_: dict[str, list[str]]) -> dict[str, Any]:
    try:
        settings = config.load()
    except (FileNotFoundError, config.ConfigError) as e:
        return {"error": str(e), "models": []}
    return {"path": str(settings.path), "models": [m.__dict__ for m in settings.models.values()]}


def model_kinds(models: list[str]) -> dict[str, str]:
    """local | cloud per model id, from models.toml; ids no longer configured count as local."""
    try:
        settings = config.load()
    except config.ConfigError:
        return dict.fromkeys(models, "local")
    return {m: ("local" if m not in settings.models or settings.models[m].is_local else "cloud") for m in models}


def local_first(models: list[str]) -> tuple[list[str], dict[str, str]]:
    kinds = model_kinds(models)
    return sorted(models, key=lambda m: (kinds[m] != "local", m)), kinds


_SERVED_AS: dict[str, str | None] = {}


def _served_model(log_path: str, task: str) -> str | None:
    """The model id the API answered with (it may carry a dated snapshot), from one sample of the log."""
    if log_path not in _SERVED_AS:
        try:
            _SERVED_AS[log_path] = read_eval_log_sample(log_path, id=task, epoch=1).output.model or None
        except Exception:  # noqa: BLE001 - a detail for the UI, never an error
            _SERVED_AS[log_path] = None
    return _SERVED_AS[log_path]


def model_info(models: list[str]) -> dict[str, dict[str, Any]]:
    """What each model was in its newest full run (as sent and as served), plus provider facts from models.toml."""
    try:
        settings = config.load()
    except config.ConfigError:
        settings = None
    runs = [r for r in history.runs() if not r.get("smoke")]  # newest first
    out: dict[str, dict[str, Any]] = {}
    for m in models:
        info: dict[str, Any] = {}
        run = next((r for r in runs if m in r.get("models", {})), None)
        if run:
            manifest = logs_dir() / run["run_id"] / "manifest.json"
            whole = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else {}
            entry = whole.get("models", {}).get(m, {})
            info["machine"] = whole.get("machine") or {}
            info["machine_label"] = machine_label(info["machine"])
            info.update(
                run_id=run["run_id"],
                run_started=run.get("started"),
                sent=entry.get("generate") or {},
                inspect_model=entry.get("inspect_model"),
                served=entry.get("served") or {},
                config=entry.get("config") or {},
                spent_usd=entry.get("spent_usd"),
            )
            with closing(history.connect()) as conn:
                row = conn.execute(
                    "SELECT s.log, s.task FROM samples s JOIN logs l ON l.path = s.log "
                    "WHERE l.model = ? AND l.run_id = ? LIMIT 1",
                    (m, run["run_id"]),
                ).fetchone()
            if row:
                info["api_model"] = _served_model(row[0], row[1])
        cfg = settings.models.get(m) if settings else None
        if cfg:
            info["current"] = {
                k: getattr(cfg, k)
                for k in (
                    "runtime",
                    "model",
                    "thinking",
                    "context",
                    "context_window",
                    "max_output",
                    "price_in",
                    "price_out",
                    "about",
                    "facts_source",
                    "tier",
                )
            }
        out[m] = info
    return out


def machine_label(machine: dict[str, Any]) -> str:
    """'Apple M4 Pro (8P + 4E CPU, 16 GPU cores), 24 GB, macOS 27.2.1'; missing parts are left out."""
    if not machine:
        return ""
    cores = ", ".join(
        x
        for x in (
            f"{machine['cpu_cores']} CPU" if machine.get("cpu_cores") else "",
            f"{machine['gpu_cores']} GPU cores" if machine.get("gpu_cores") else "",
        )
        if x
    )
    chip = machine.get("chip") or "unknown chip"
    parts = [f"{chip} ({cores})" if cores else chip]
    if machine.get("memory_gb"):
        parts.append(f"{machine['memory_gb']:g} GB")
    if machine.get("os"):
        parts.append(machine["os"])
    return ", ".join(parts)


def local_machines(info: dict[str, dict[str, Any]], kinds: dict[str, str]) -> str:
    """Where the local models ran: one machine label, or several joined when runs came from different machines."""
    labels = []
    for m, i in info.items():
        if kinds.get(m) == "local":
            short = machine_label({k: v for k, v in (i.get("machine") or {}).items() if k in ("chip", "memory_gb")})
            if short and short not in labels:
                labels.append(short)
    return " / ".join(labels)


_REINDEX_LOCK = threading.Lock()
_REINDEX_EVERY_S = 15.0
_last_reindex = 0.0


def fresh_history() -> None:
    """Pick up logs written since the last look (runs in progress, runs finished while the page was open).

    Incremental and throttled: a page load triggers several API calls, one reindex serves them all.
    """
    global _last_reindex
    with _REINDEX_LOCK:
        if time.monotonic() - _last_reindex >= _REINDEX_EVERY_S:
            history.reindex()
            _last_reindex = time.monotonic()


AUTO_REINDEX = {"/api/runs", "/api/verdicts", "/api/results", "/api/compare", "/api/pack", "/api/recommend"}

ROUTES = {
    "/api/runs": lambda q: {"runs": history.runs()},
    "/api/verdicts": api_verdicts,
    "/api/recommend": api_recommend,
    "/api/results": api_results,
    "/api/sample": api_sample,
    "/api/compare": lambda q: {"rows": history.compare((q.get("a") or [""])[0], (q.get("b") or [""])[0])},
    "/api/packs": api_packs,
    "/api/pack": api_pack,
    "/api/models": api_models,
    "/api/reindex": lambda q: history.reindex(),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "local-verdict"

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal quiet
        return

    def _send(self, status: HTTPStatus, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in ALLOWED_HOSTS:
            self._send(HTTPStatus.FORBIDDEN, b"forbidden host", "text/plain")
            return
        url = urlparse(self.path)
        if url.path.startswith("/api/"):
            route = ROUTES.get(url.path)
            if route is None:
                self._send(HTTPStatus.NOT_FOUND, b'{"error": "no such endpoint"}', "application/json")
                return
            try:
                if url.path in AUTO_REINDEX:
                    fresh_history()
                body = json.dumps(_clean(route(parse_qs(url.query))), default=str, allow_nan=False).encode()
                self._send(HTTPStatus.OK, body, "application/json")
            except ApiError as e:
                self._send(e.status, json.dumps({"error": str(e)}).encode(), "application/json")
            except Exception as e:  # noqa: BLE001 - report, keep serving
                self._send(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    json.dumps({"error": f"{type(e).__name__}: {e}"}).encode(),
                    "application/json",
                )
            return
        target = (WEB / url.path.lstrip("/")).resolve()
        if url.path in ("", "/") or not target.is_file() or WEB.resolve() not in target.parents:
            target = WEB / "index.html"
        if not target.is_file():
            self._send(HTTPStatus.NOT_FOUND, b"frontend not built (cd ui && yarn build)", "text/plain")
            return
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._send(HTTPStatus.OK, target.read_bytes(), ctype)


def serve(port: int = 8765, open_browser: bool = True) -> None:
    # `kill`/`pkill` (SIGTERM) is the normal way to stop a background server: exit 0, not 143/144
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    history.reindex()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"local-verdict UI: {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.server_close()
