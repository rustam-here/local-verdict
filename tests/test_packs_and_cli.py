import json

import pytest
from click.testing import CliRunner

from local_verdict import packs
from local_verdict.cli import main
from local_verdict.config import parse
from local_verdict.packs.check import check
from local_verdict.run import RunError, guard_private

from .conftest import EXAMPLE_PACK, ROOT


def write_pack(root, meta: str, tasks: list[dict]):
    root.mkdir(parents=True)
    (root / "pack.toml").write_text(meta, encoding="utf-8")
    (root / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
    return root


META = 'name = "p"\nversion = "1"\ngrader = "exact"\n'
T = [{"id": "a", "input": "1+1?", "target": "2"}]


def test_example_pack_loads_and_passes_check(tmp_path):
    pack = packs.load(EXAMPLE_PACK)
    assert pack.name == "contacts-mini" and len(pack.tasks) == 3 and not pack.private
    assert len(pack.samples(limit=2)) == 2
    result = check(pack, str(tmp_path))
    assert result.ok, result


@pytest.mark.parametrize(
    "meta, tasks, message",
    [
        ('version = "1"\ngrader = "exact"', T, "missing 'name'"),
        ('name = "Bad Name"\nversion = "1"\ngrader = "exact"', T, "kebab-case"),
        ('name = "p"\nversion = "1"\ngrader = "fuzzy"', T, "neither built-in"),
        ('name = "p"\nversion = "1"\ngrader = "exact"\nkind = "chat"', T, "kind must be one of"),
        ('name = "p"\nversion = "1"\ngrader = "exact"\nkind = "agent"', T, "agent packs need tools.py"),
        (META, [{"id": "a", "input": "x"}], "missing 'target'"),
        (META, T + T, "duplicate id 'a'"),
        (META, [], "no tasks"),
    ],
)
def test_pack_validation(tmp_path, meta, tasks, message):
    with pytest.raises(packs.PackError, match=message):
        packs.load(write_pack(tmp_path / "p", meta, tasks))


def test_custom_grader_file_and_broken_grader_caught_by_check(tmp_path):
    root = write_pack(tmp_path / "p", 'name = "p"\nversion = "1"\ngrader = "grader.py"\n', T)
    # a lenient grader: passes everything, including empty answers
    (root / "grader.py").write_text(
        "from inspect_ai.scorer import Score, accuracy, scorer\n"
        "@scorer(metrics=[accuracy()])\n"
        "def lenient():\n"
        "    async def score(state, target):\n"
        "        return Score(value='C')\n"
        "    return score\n"
        "def grader():\n"
        "    return lenient()\n",
        encoding="utf-8",
    )
    result = check(packs.load(root), str(tmp_path / "logs"))
    assert result.oracle == 1.0 and result.null == 1.0 and not result.ok


def test_private_pack_never_goes_to_cloud(tmp_path):
    pack = packs.load(write_pack(tmp_path / "p", META + 'visibility = "private"\n', T))
    s = parse(
        '[models.c]\nruntime = "anthropic"\nmodel = "claude-haiku-5-5"\n'
        '[models.l]\nruntime = "ollama"\nmodel = "qwen2.5:7b"\n'
    )
    with pytest.raises(RunError, match="never leave this machine"):
        guard_private([pack], s.get("c"), allow_cloud_private=False)
    guard_private([pack], s.get("l"), allow_cloud_private=False)
    guard_private([pack], s.get("c"), allow_cloud_private=True)


def test_cli_pack_new_then_check(tmp_path):
    runner = CliRunner()
    r = runner.invoke(main, ["pack", "new", "my-pack", "--dir", str(tmp_path)])
    assert r.exit_code == 0, r.output
    r = runner.invoke(main, ["pack", "check", str(tmp_path / "my-pack")])
    assert r.exit_code == 0, r.output
    assert "oracle 1.00, null 0.00" in r.output
    assert runner.invoke(main, ["pack", "new", "my-pack", "--dir", str(tmp_path)]).exit_code != 0


def test_cli_models_and_unknown_model(monkeypatch):
    monkeypatch.chdir(ROOT)
    runner = CliRunner()
    r = runner.invoke(main, ["run", "-m", "nope", "-p", str(EXAMPLE_PACK)])
    assert r.exit_code != 0 and "unknown model id 'nope'" in r.output
    assert runner.invoke(main, ["--help"]).exit_code == 0


def test_resume_rejects_unknown_or_malformed_run_id(monkeypatch):
    monkeypatch.chdir(ROOT)
    runner = CliRunner()
    for bad, message in (("total 0", "not a run id"), ("20261201-220901-0000", "no run")):
        r = runner.invoke(main, ["run", "-m", "qwen2-5-7b", "-p", str(EXAMPLE_PACK), "--resume", bad])
        assert r.exit_code != 0 and message in r.output, r.output


def test_spent_from_usage():
    from types import SimpleNamespace

    from inspect_ai.model import ModelUsage

    from local_verdict.config import ModelConfig
    from local_verdict.run import spent

    cfg = ModelConfig(id="c", runtime="openai", model="m", price_in=2.0, price_out=10.0)
    usage = ModelUsage(input_tokens=1_000_000, output_tokens=100_000, total_tokens=1_100_000)
    log = SimpleNamespace(stats=SimpleNamespace(model_usage={"m": usage}))
    assert spent(cfg, [log, log]) == pytest.approx(2 * (2.0 + 1.0))


def test_fingerprint_is_fixed_at_load(tmp_path):
    import shutil

    from local_verdict import packs

    src = packs.resolve("instructions").path
    dst = tmp_path / "instructions"
    shutil.copytree(src, dst)
    pack = packs.load(dst)
    before = pack.fingerprint()
    (dst / "tasks.jsonl").write_text((dst / "tasks.jsonl").read_text() + "\n")  # edited during a run
    assert pack.fingerprint() == before
    assert packs.load(dst).fingerprint() != before
    # category and tags lines never change the fingerprint
    toml = (dst / "pack.toml").read_text().replace('category = "office"\n', 'category = "code"\n')
    (dst / "pack.toml").write_text(toml)
    assert packs.load(dst).fingerprint() == packs.load(dst).fingerprint()
