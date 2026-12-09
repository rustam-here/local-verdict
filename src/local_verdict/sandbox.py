"""Run model-written code and its hidden tests, isolated as far as the machine allows without Docker.

Every run gets a fresh temporary folder, a minimal environment (no HOME, no API keys), a wall-clock timeout and
CPU / memory limits. On macOS the process also runs under `sandbox-exec` with a profile that denies network
access and allows writes only inside the temporary folder. On other systems only the limits apply: `doctor`
says so. A Docker sandbox can replace this later without changing the packs.
"""

import contextlib
import os
import platform
import resource
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

PROFILE = """(version 1)
(allow default)
(deny network*)
(allow network* (local unix))
(deny file-write*)
(allow file-write* (subpath "{work}") (subpath "/private{work}") (literal "/dev/null") (literal "/dev/stdout")
       (literal "/dev/stderr") (literal "/dev/tty") (regex #"^/dev/fd/"))
"""


@dataclass
class Result:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    isolation: str


def isolation() -> str:
    if platform.system() == "Darwin" and Path(SANDBOX_EXEC).exists():
        return "sandbox-exec: no network, writes only in a temp folder, cpu/memory limits"
    return "limits only (cpu, memory, timeout): no network isolation on this system"


def _limits(cpu_s: int, mem_mb: int | None):
    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        if mem_mb is not None:
            # macOS ignores RLIMIT_AS for most processes; Linux honours it
            with contextlib.suppress(ValueError, OSError):
                resource.setrlimit(resource.RLIMIT_AS, (mem_mb * 2**20, mem_mb * 2**20))
        os.setsid()

    return apply


def run(
    files: dict[str, str],
    command: list[str],
    timeout_s: int = 20,
    cpu_s: int = 15,
    mem_mb: int = 1024,
    address_space_limit: bool = True,
) -> Result:
    """Write files into a fresh folder and run the command there.

    address_space_limit=False leaves virtual memory unlimited (CPU and time limits stay): Node's V8 reserves far more
    address space than it uses (WebAssembly guard regions), so an address-space cap can stop it from starting on Linux;
    Node limits its own heap instead (--max-old-space-size).
    """
    work = Path(tempfile.mkdtemp(prefix="lae-sbx-")).resolve()
    try:
        for name, content in files.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        env = {
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "TMPDIR": str(work),
            "PYTHONDONTWRITEBYTECODE": "1",
            "NODE_OPTIONS": "--no-warnings",
            "LANG": "C.UTF-8",
        }
        program = command[0] if os.path.isabs(command[0]) else shutil.which(command[0])
        if program is None:
            return Result(None, "", f"{command[0]} not found on this machine", False, isolation())
        cmd = [program, *command[1:]]
        mode = isolation()
        if mode.startswith("sandbox-exec"):
            cmd = [SANDBOX_EXEC, "-p", PROFILE.format(work=str(work).removeprefix("/private")), *cmd]
        try:
            done = subprocess.run(
                cmd,
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                preexec_fn=_limits(cpu_s, mem_mb if address_space_limit else None),
            )
            return Result(done.returncode, done.stdout[-20000:], done.stderr[-20000:], False, mode)
        except subprocess.TimeoutExpired as e:
            return Result(
                None,
                (e.stdout or b"").decode(errors="replace")[-5000:]
                if isinstance(e.stdout, bytes)
                else (e.stdout or "")[-5000:],
                "timeout",
                True,
                mode,
            )
    finally:
        shutil.rmtree(work, ignore_errors=True)
