import pytest

from local_verdict.config import ConfigError, ModelConfig
from local_verdict.runtimes.base import RuntimeError_
from local_verdict.runtimes.ollama import OllamaRuntime, default_host, derived_name, effort_for


def fake(models: dict[str, dict]):
    """In-memory Ollama: models = {tag: {"details": ..., "capabilities": ..., "ctx": n}}."""
    calls = []

    def call(method, path, body):
        calls.append((method, path, body))
        if path == "/api/version":
            return {"version": "0.40.18"}
        if path == "/api/tags":
            return {"models": [{"name": t, "digest": f"sha-{t}", "size": 5_000_000_000} for t in models]}
        if path == "/api/show":
            tag = body["model"] if ":" in body["model"] else body["model"] + ":latest"
            m = models[tag]
            return {
                "details": m["details"],
                "capabilities": m["capabilities"],
                "model_info": {f"{m['details']['family']}.context_length": m["ctx"]},
            }
        if path in ("/api/create", "/api/generate"):
            return {"status": "success"}
        if path == "/api/ps":
            return {"models": []}
        raise AssertionError(path)

    return call, calls


GGUF = {
    "details": {"family": "qwen2", "format": "gguf", "quantization_level": "Q4_K_M"},
    "capabilities": ["completion", "tools"],
    "ctx": 32768,
}
MLX = {
    "details": {"family": "qwen3_5", "format": "safetensors", "quantization_level": "nvfp4", "runner": "mlx"},
    "capabilities": ["completion", "tools", "thinking"],
    "ctx": 262144,
}
GPT_OSS = {
    "details": {"family": "gpt-oss", "format": "gguf", "quantization_level": "MXFP4", "runner": "llamacpp"},
    "capabilities": ["completion", "tools", "thinking"],
    "ctx": 131072,
}


def cfg(model, **kw):
    return ModelConfig(id="x", runtime="ollama", model=model, **kw)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("", "http://127.0.0.1:11434"),
        ("127.0.0.1", "http://127.0.0.1:11434"),  # the setting found on the dev machine
        ("0.0.0.0", "http://127.0.0.1:11434"),
        ("localhost:8080", "http://localhost:8080"),
        ("https://gpu-box:443", "https://gpu-box:443"),
        ("[::1]:11434", "http://[::1]:11434"),
    ],
)
def test_default_host(value, expected):
    assert default_host(value) == expected


def test_derived_name_and_effort():
    assert derived_name("qwen2.5:7b", 16384) == "lae-qwen2-5-7b-ctx16384"
    assert effort_for("off") == "none" and effort_for("default") is None and effort_for("low") == "low"


def test_gguf_gets_derived_model_and_thinking_off():
    call, calls = fake({"qwen2.5:7b": GGUF})
    ep = OllamaRuntime("http://h:1", call).ensure(cfg("qwen2.5:7b", context=16384))
    assert ep.inspect_model == "openai-api/ollama/lae-qwen2-5-7b-ctx16384"
    assert ep.base_url == "http://h:1/v1"
    assert ep.generate == {"temperature": 0, "seed": 7, "reasoning_effort": "none"}
    assert ep.manifest["engine"] == "llamacpp" and ep.manifest["context_enforced"] is True
    assert ep.manifest["digest"] == "sha-qwen2.5:7b"
    create = [b for m, p, b in calls if p == "/api/create"][0]
    assert create == {
        "model": "lae-qwen2-5-7b-ctx16384",
        "from": "qwen2.5:7b",
        "parameters": {"num_ctx": 16384},
        "stream": False,
    }


def test_mlx_context_not_enforced_and_default_thinking_sends_no_effort():
    call, _ = fake({"qwen3.5:9b": MLX})
    ep = OllamaRuntime("http://h:1", call).ensure(cfg("qwen3.5:9b", thinking="default"))
    assert ep.manifest["context_enforced"] is False
    assert "reasoning_effort" not in ep.generate


def test_gpt_oss_cannot_switch_thinking_off():
    call, _ = fake({"gpt-oss:20b": GPT_OSS})
    with pytest.raises(ConfigError, match="cannot switch thinking off"):
        OllamaRuntime("http://h:1", call).ensure(cfg("gpt-oss:20b", thinking="off"))
    assert (
        OllamaRuntime("http://h:1", call).ensure(cfg("gpt-oss:20b", thinking="low")).generate["reasoning_effort"]
        == "low"
    )


def test_thinking_effort_needs_capability():
    call, _ = fake({"qwen2.5:7b": GGUF})
    with pytest.raises(ConfigError, match="no thinking capability"):
        OllamaRuntime("http://h:1", call).ensure(cfg("qwen2.5:7b", thinking="high"))


def test_context_above_model_limit():
    call, _ = fake({"qwen2.5:7b": GGUF})
    with pytest.raises(ConfigError, match="model limit 32768"):
        OllamaRuntime("http://h:1", call).ensure(cfg("qwen2.5:7b", context=65536))


def test_not_pulled():
    call, _ = fake({})
    rt = OllamaRuntime("http://h:1", call)
    with pytest.raises(RuntimeError_, match="ollama pull qwen2.5:7b"):
        rt.ensure(cfg("qwen2.5:7b"))
    assert rt.checks(cfg("qwen2.5:7b"))[0].status == "fail"


def test_checks_warn_for_mlx():
    call, _ = fake({"qwen3.5:9b": MLX})
    statuses = [c.status for c in OllamaRuntime("http://h:1", call).checks(cfg("qwen3.5:9b"))]
    assert statuses == ["ok", "warn"]
