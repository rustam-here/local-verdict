"""Where configuration, logs and history live, in one place."""

import os
from pathlib import Path

from . import APP


def data_dir() -> Path:
    """Logs and history: survive project upgrades and checkouts."""
    explicit = os.environ.get("LOCAL_VERDICT_DATA_DIR")
    if explicit:
        path = Path(explicit)
    else:
        path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP


def config_candidates(name: str, explicit: str | None = None) -> list[Path]:
    """Search order: explicit path, ./config/<name>, ~/.config/<app>/<name>."""
    found = [Path(explicit)] if explicit else []
    return found + [Path.cwd() / "config" / name, user_config_dir() / name]


def find_config(name: str, explicit: str | None = None) -> Path:
    for candidate in config_candidates(name, explicit):
        if candidate.is_file():
            return candidate
    tried = ", ".join(str(p) for p in config_candidates(name, explicit))
    raise FileNotFoundError(f"{name} not found (tried: {tried})")
