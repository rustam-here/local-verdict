"""Machine and software facts recorded in every run manifest."""

import platform
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

import psutil


def _run(*cmd: str) -> str:
    """stdout of a successful command, else empty (git prints 'HEAD' to stdout even when it fails)."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def chip() -> str:
    return _run("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor() or platform.machine()


def cpu_cores() -> str | None:
    """Performance + efficiency cores on Apple Silicon ("8P + 4E"), else the physical core count."""
    if sys.platform == "darwin":
        p, e = _run("sysctl", "-n", "hw.perflevel0.physicalcpu"), _run("sysctl", "-n", "hw.perflevel1.physicalcpu")
        if p.isdigit():
            return f"{p}P + {e}E" if e.isdigit() else p
    n = psutil.cpu_count(logical=False)
    return str(n) if n else None


def gpu_cores() -> int | None:
    """GPU cores of an Apple Silicon chip (where the local models run)."""
    if sys.platform != "darwin":
        return None
    for line in _run("system_profiler", "SPDisplaysDataType").splitlines():
        if "Total Number of Cores" in line:
            value = line.split(":")[-1].strip()
            return int(value) if value.isdigit() else None
    return None


def on_ac_power() -> bool | None:
    out = _run("pmset", "-g", "batt")
    if not out:
        return None
    return "AC Power" in out


def git_state(path: Path) -> dict[str, Any]:
    commit = _run("git", "-C", str(path), "rev-parse", "HEAD")
    if not commit:
        return {"commit": None, "dirty": None}
    dirty = bool(_run("git", "-C", str(path), "status", "--porcelain"))
    return {"commit": commit, "dirty": dirty}


def snapshot(data_dir: Path) -> dict[str, Any]:
    from . import __version__

    return {
        "chip": chip(),
        "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "cpu_cores": cpu_cores(),
        "gpu_cores": gpu_cores(),
        "os": f"macOS {platform.mac_ver()[0]}" if sys.platform == "darwin" else platform.platform(),
        "python": platform.python_version(),
        "ac_power": on_ac_power(),
        "disk_free_gb": round(shutil.disk_usage(data_dir).free / 1e9, 1),
        "local_verdict": __version__,
        "inspect_ai": version("inspect-ai"),
        "source": git_state(Path(__file__).resolve().parent),
    }
