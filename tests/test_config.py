import pytest

from local_verdict import config
from local_verdict.paths import data_dir

GOOD = """
[defaults]
context = 8192
[models.a]
runtime = "ollama"
model = "qwen2.5:7b"
[models.b]
runtime = "ollama"
model = "qwen3.5:9b"
thinking = "default"
context = 32768
[models.c]
runtime = "anthropic"
model = "claude-haiku-5-5"
"""


def test_parse_defaults_and_overrides():
    s = config.parse(GOOD)
    assert s.get("a").context == 8192 and s.get("a").thinking == "off" and s.get("a").is_local
    assert s.get("b").context == 32768 and s.get("b").thinking == "default"
    assert s.get("c").tier == "cloud-reference" and not s.get("c").is_local


@pytest.mark.parametrize(
    "body, message",
    [
        ('[models.x]\nruntime = "ollama"\nmodel = "m"\ncontxt = 1', "unknown keys: contxt"),
        ('[models.x]\nruntime = "vllm"\nmodel = "m"', "runtime must be one of"),
        ('[models.x]\nruntime = "ollama"', "missing 'model'"),
        ('[models.x]\nruntime = "ollama"\nmodel = "m"\nthinking = "on"', "thinking must be one of"),
        ('[models.x]\nruntime = "ollama"\nmodel = "m"\ncontext = 512', "too small"),
        ('[models.x]\nruntime = "openai-compatible"\nmodel = "m"', "needs base_url"),
        ("[models.x\n", "models.toml"),
    ],
)
def test_parse_errors(body, message):
    with pytest.raises(config.ConfigError, match=message):
        config.parse(body, config.Path("models.toml"))


def test_unknown_model_lists_known():
    with pytest.raises(config.ConfigError, match="known: a, b, c"):
        config.parse(GOOD).get("nope")


def test_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_VERDICT_DATA_DIR", str(tmp_path / "x"))
    assert data_dir() == tmp_path / "x" and data_dir().is_dir()


def test_data_dir_default(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCAL_VERDICT_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert data_dir() == tmp_path / "local-verdict" and data_dir().is_dir()
