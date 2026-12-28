import sys

import pytest

from local_verdict import sandbox
from local_verdict.graders.code import extract_code, run_tests

CASES = [{"args": [2, 3], "value": 5}, {"args": [-1, 1], "value": 0}, {"args": ["x", 1], "error": True}]
PY_OK = "def add(a, b):\n    if not isinstance(a, int):\n        raise ValueError('x')\n    return a + b\n"
TS_OK = (
    "export function add(a: number, b: number): number {\n"
    "  if (typeof a !== 'number') throw new Error('x');\n  return a + b;\n}\n"
)


def test_extract_code_prefers_the_language_block():
    text = "Here:\n```text\nnotes\n```\n```python\nx = 1\n```\nand\n```python\ndef f():\n    pass\n```"
    assert extract_code(text, "python") == "def f():\n    pass\n"
    assert extract_code("no code at all", "python") is None
    assert extract_code("```ts\nexport function f() {}\n```", "typescript") == "export function f() {}\n"


def test_python_solution_graded():
    assert run_tests(PY_OK, "python", "add", CASES)["passed"] == 3
    out = run_tests("def add(a, b):\n    return a - b\n", "python", "add", CASES)
    assert out["passed"] == 1 and out["total"] == 3  # wrong maths; "x" - 1 raises by itself
    assert run_tests("def add(a, b)\n    return a\n", "python", "add", CASES)["error"] == "syntax_error"
    assert run_tests("def other():\n    pass\n", "python", "add", CASES)["error"] == "missing_function"
    assert run_tests("while True:\n    pass\n", "python", "add", CASES)["error"] == "timeout"
    assert run_tests("import os\nos._exit(0)\n", "python", "add", CASES)["error"] == "crashed"


def _node_ok() -> bool:
    from local_verdict.graders.code import TS_NODE, installed_node

    found = installed_node()
    return found is not None and found >= TS_NODE


def test_old_node_is_a_machine_problem_not_a_model_failure(monkeypatch):
    import importlib

    code = importlib.import_module("local_verdict.graders.code")  # the package also exports a scorer named `code`

    assert code.node_version("v24.22.2") == (24, 22) and code.node_version("v20.19.0") == (20, 19)
    monkeypatch.setitem(code._NODE, "v", (20, 19))
    out = code.run_tests(TS_OK, "typescript", "add", CASES)
    assert out["error"] == "sandbox_error" and "22.7" in out["detail"]


@pytest.mark.skipif(not _node_ok(), reason="Node 22.7+ not installed")
def test_typescript_solution_graded():
    ok = run_tests(TS_OK, "typescript", "add", CASES)
    assert ok.get("passed") == 3, f"the TypeScript runner returned {ok}"  # shows the error in CI logs
    assert (
        run_tests("export function add(a: number, b: number): number { return a * b; }\n", "typescript", "add", CASES)[
            "passed"
        ]
        == 0
    )


NO_SBX = not sandbox.isolation().startswith("sandbox-exec")


@pytest.mark.skipif(NO_SBX, reason="network isolation needs macOS sandbox-exec")
def test_sandbox_blocks_network_and_writes_outside(tmp_path):
    probe = tmp_path / "escape.txt"
    code = (
        "import urllib.request\ntry:\n    urllib.request.urlopen('https://example.com', timeout=5); print('NET')\n"
        f"except Exception: print('no-net')\ntry:\n    open({str(probe)!r}, 'w').write('x'); print('WROTE')\n"
        "except Exception: print('no-write')\n"
    )
    out = sandbox.run({"a.py": code}, [sys.executable, "-I", "a.py"], timeout_s=15)
    assert out.stdout.split() == ["no-net", "no-write"] and not probe.exists()


@pytest.mark.skipif(not _node_ok(), reason="Node 22.7+ not installed")
def test_typescript_syntax_that_needs_transform():
    import importlib

    code = importlib.import_module("local_verdict.graders.code")
    with_enum = "enum Zero { V = 0 }\n" + TS_OK
    out = run_tests(with_enum, "typescript", "add", CASES)
    if code.node_transforms():
        assert out.get("passed") == 3, out
    else:  # Node 26+ only strips types: a limit of this machine, never the model's failure
        assert out["error"] == "sandbox_error", out
    assert run_tests("export function add(a: number {", "typescript", "add", CASES)["error"] == "syntax_error"
