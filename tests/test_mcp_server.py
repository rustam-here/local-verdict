"""The MCP server's tools, on offline run history (a mock model) and on an exported snapshot."""

import asyncio

from local_verdict import export, mcp_server

from .test_history_and_server import data  # noqa: F401 - pytest fixture


def call(server, name, **args) -> str:
    return asyncio.run(server.call_tool(name, args)).content[0].text


def test_tools_are_read_only_and_listed(data):  # noqa: F811
    server = mcp_server.build(mcp_server.pick_source())
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert names == {
        "list_packs", "list_models", "list_presets", "get_verdicts", "recommend_model", "best_set",
        "compare_models", "show_failures",
    }  # fmt: skip
    assert all(t.annotations.read_only_hint and not t.annotations.destructive_hint for t in tools)


def test_live_history_answers(data):  # noqa: F811
    source = mcp_server.pick_source()
    assert isinstance(source, mcp_server.LiveSource)
    server = mcp_server.build(source)
    assert "contacts-mini" in call(server, "list_packs")
    verdicts = call(server, "get_verdicts", pack="contacts-mini")
    assert "| contacts-mini | good |" in verdicts and "3/3" in verdicts
    rec = call(server, "recommend_model", pack="contacts-mini")
    assert "| contacts-mini | good |" in rec
    assert "Unknown pack" in call(server, "recommend_model", pack="nope")
    best = call(server, "best_set", packs=["contacts-mini"])
    assert "Smallest set (1): good (local)" in best
    compare = call(server, "compare_models", model_a="good", model_b="bad")
    assert "| contacts-mini |" in compare
    failures = call(server, "show_failures", model="bad", pack="contacts-mini", k=2)
    assert "failed tasks of 3" in failures and "Answer:" in failures


def test_snapshot_answers_without_logs(data, tmp_path):  # noqa: F811
    export.write(tmp_path / "results", "2026-12-09")
    source = mcp_server.pick_source(tmp_path / "results")
    assert isinstance(source, mcp_server.SnapshotSource)
    server = mcp_server.build(source)
    assert "published snapshot" in call(server, "get_verdicts")
    assert "absolute threshold only" in call(server, "get_verdicts", reference="good")
    assert "need the run logs" in call(server, "show_failures", model="bad", pack="contacts-mini")
    assert "| contacts-mini | good |" in call(server, "recommend_model", pack="contacts-mini")
