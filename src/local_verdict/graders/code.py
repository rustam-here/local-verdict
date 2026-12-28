"""Grader `code`: run the model's function against hidden test cases in the sandbox.

Target: {"language": "python" | "typescript", "function": name, "cases": [{"args": [...], "value": x} | {"args": [...],
"error": true}]}. A case with `error` passes if the function raises / throws. Pass = every case passes.
Failure labels: no_code, syntax_error, import_error, missing_function, tests_failed, timeout, crashed; sandbox_error
(the interpreter is missing or cannot run this syntax) is infra, not the model.
"""

import json
import re
import subprocess
import sys
from functools import cache

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState

from .. import sandbox

THINK = re.compile(r"<think>.*?</think>", flags=re.S)
FENCE = re.compile(r"```([a-zA-Z0-9_+-]*)\s*\n(.*?)```", flags=re.S)
LANG_TAGS = {"python": {"python", "py", "python3"}, "typescript": {"typescript", "ts", "tsx"}}

PY_RUNNER = r"""
import importlib.util, json, math, sys
def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b
try:
    spec = importlib.util.spec_from_file_location("solution", "solution.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
except SyntaxError as e:
    print(json.dumps({"error": "syntax_error", "detail": str(e)})); sys.exit()
except BaseException as e:
    print(json.dumps({"error": "import_error", "detail": repr(e)[:300]})); sys.exit()
fn = getattr(mod, NAME, None)
if not callable(fn):
    print(json.dumps({"error": "missing_function", "detail": NAME})); sys.exit()
cases = json.load(open("cases.json"))
passed, fails = 0, []
for c in cases:
    try:
        got = fn(*c["args"])
        ok = "value" in c and same(json.loads(json.dumps(got, default=str)), c["value"])
        detail = {"args": c["args"], "want": c.get("value", "error"), "got": got}
    except Exception as e:
        ok = bool(c.get("error"))
        detail = {"args": c["args"], "want": c.get("value", "error"), "got": f"raised {type(e).__name__}"}
    passed += ok
    if not ok:
        fails.append(detail)
print(json.dumps({"passed": passed, "total": len(cases), "fails": fails[:3]}, default=str))
"""

TS_RUNNER = r"""
import { readFileSync } from "node:fs";
const same = (a: unknown, b: unknown): boolean => {
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(b));
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((x, i) => same(x, b[i]));
  if (a && b && typeof a === "object" && typeof b === "object") {
    const ka = Object.keys(a as object).sort(), kb = Object.keys(b as object).sort();
    return JSON.stringify(ka) === JSON.stringify(kb) && ka.every((k) => same((a as any)[k], (b as any)[k]));
  }
  return a === b;
};
let mod: Record<string, unknown>;
try {
  mod = await import("./solution.ts");
} catch (e) {
  const kind = String(e).includes("SyntaxError") || String(e).includes("TypeScript") ? "syntax_error" : "import_error";
  const code = (e as any)?.code ?? "";
  console.log(JSON.stringify({ error: kind, detail: `${code} ${String(e)}`.trim().slice(0, 300) }));
  process.exit(0);
}
const fn = mod[NAME];
if (typeof fn !== "function") {
  console.log(JSON.stringify({ error: "missing_function", detail: NAME }));
  process.exit(0);
}
const cases = JSON.parse(readFileSync("cases.json", "utf8"));
let passed = 0; const fails: unknown[] = [];
for (const c of cases) {
  let ok = false, got: unknown;
  try {
    got = (fn as Function)(...c.args);
    ok = "value" in c && same(JSON.parse(JSON.stringify(got ?? null)), c.value);
  }
  catch (e) { ok = Boolean(c.error); got = `threw ${(e as Error)?.name}`; }
  if (ok) passed++; else fails.push({ args: c.args, want: "value" in c ? c.value : "error", got });
}
console.log(JSON.stringify({ passed, total: cases.length, fails: fails.slice(0, 3) }));
"""


def extract_code(text: str, language: str) -> str | None:
    text = THINK.sub("", text or "")
    blocks = FENCE.findall(text)
    tagged = [code for tag, code in blocks if tag.lower() in LANG_TAGS[language]]
    if tagged:
        return tagged[-1]
    if blocks:
        return blocks[-1][1]
    looks_like_code = ("def " in text or "import " in text) if language == "python" else ("function" in text)
    return text if looks_like_code else None


TS_NODE = (22, 7)  # Node runs TypeScript directly from 22.7
UNSUPPORTED_TS = "ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX"
TRANSFORM = "--experimental-transform-types"  # full TypeScript; removed in Node 26, which only strips types


def node_version(output: str) -> tuple[int, int] | None:
    """'v24.22.2' -> (24, 22)."""
    m = re.match(r"v?(\d+)\.(\d+)", output.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


_NODE: dict[str, tuple[int, int] | None] = {}


def installed_node() -> tuple[int, int] | None:
    if "v" not in _NODE:
        try:
            done = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10)
            _NODE["v"] = node_version(done.stdout) if done.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            _NODE["v"] = None
    return _NODE["v"]


@cache
def node_transforms() -> bool:
    """Does this Node still have the transform mode? Asked directly: a Node without the flag refuses to start."""
    try:
        return subprocess.run(["node", TRANSFORM, "--version"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run_tests(code: str, language: str, function: str, cases: list[dict]) -> dict:
    files = {"cases.json": json.dumps(cases)}
    if language == "typescript":
        found = installed_node()
        if found is not None and found < TS_NODE:
            # an old Node cannot run TypeScript at all: a problem of this machine, never the model's failure
            need = ".".join(map(str, TS_NODE))
            detail = f"Node {need}+ is needed for TypeScript tasks, found {found[0]}.{found[1]}"
            return {"error": "sandbox_error", "detail": detail}
    if language == "python":
        files |= {"solution.py": code, "run_tests.py": PY_RUNNER.replace("NAME", repr(function))}
        command = [sys.executable, "-I", "run_tests.py"]
    else:
        files |= {
            "solution.ts": code,
            "run_tests.ts": TS_RUNNER.replace("mod[NAME]", f"mod[{function!r}]").replace(
                "detail: NAME", f"detail: {function!r}"
            ),
        }
        command = [
            "node",
            *([TRANSFORM] if node_transforms() else []),
            "--disable-warning=ExperimentalWarning",
            "--max-old-space-size=1024",  # Node's own memory limit, instead of the sandbox's address-space cap
            "run_tests.ts",
        ]
    result = sandbox.run(files, command, timeout_s=30, cpu_s=20, address_space_limit=language != "typescript")
    # a killed process (wall clock or CPU limit) is the model's code running too long, not a harness problem
    if result.timed_out or (result.returncode is not None and result.returncode < 0):
        return {"error": "timeout", "isolation": result.isolation}
    lines = [line for line in result.stdout.strip().splitlines() if line.startswith("{")]
    if not lines and "not found on this machine" not in result.stderr:
        # the model's code ended the process itself (sys.exit, os._exit) before the tests reported
        return {"error": "crashed", "detail": result.stderr[-300:], "isolation": result.isolation}
    if not lines:
        detail = (result.stderr or result.stdout)[-400:]
        return {"error": "sandbox_error", "detail": detail, "isolation": result.isolation}
    out = json.loads(lines[-1])
    out["isolation"] = result.isolation
    if language == "typescript" and UNSUPPORTED_TS in str(out.get("detail")) and not node_transforms():
        # valid TypeScript (enum, namespace, parameter property) that a strip-only Node cannot run
        out["error"] = "sandbox_error"
    return out


@scorer(metrics=[accuracy(), stderr()])
def code() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        from . import pre_check

        if early := pre_check(state):
            return early
        want = json.loads(target.text)
        source = extract_code(state.output.completion, want["language"])
        if not source:
            meta = {"failure": "no_code", "infra": False}
            return Score(value="I", explanation="no code in the answer", metadata=meta)
        out = run_tests(source, want["language"], want["function"], want["cases"])
        if "error" in out:
            infra = out["error"] == "sandbox_error"
            return Score(
                value="I",
                explanation=f"{out['error']}: {str(out.get('detail', ''))[:300]}",
                metadata={"failure": out["error"], "infra": infra, "isolation": out.get("isolation")},
            )
        ok = out["passed"] == out["total"]
        return Score(
            value="C" if ok else "I",
            explanation=f"{out['passed']}/{out['total']} tests; first failures: "
            f"{json.dumps(out['fails'], default=str)[:400]}",
            metadata={
                "failure": None if ok else "tests_failed",
                "infra": False,
                "tests_passed": out["passed"],
                "tests_total": out["total"],
                "isolation": out.get("isolation"),
            },
        )

    return score
