"""Settings lists the models each connection offers, including tools that have no /models address."""

import sys

import httpx
import pytest

from vtma.llm import build, make_profile
from vtma.llm.cli_models import list_cli_models, parse_acp, parse_claude, parse_codex, parse_opencode
from vtma.llm.presets import PRESETS
from vtma.util import exchange_json


def ids(models):
    return [m["id"] for m in models]


def test_every_signed_in_tool_can_be_asked():
    for pid, p in PRESETS.items():
        if p["type"] == "cli" and pid != "custom-cli":
            assert p.get("models_via") in ("codex", "claude", "acp", "opencode"), pid


def test_replies_are_read():
    assert ids(parse_opencode("\x1b[0mopencode/big-pickle\r\nopenrouter/qwen/qwen3:free\nError: no such thing\n")) == [
        "opencode/big-pickle", "openrouter/qwen/qwen3:free"]
    assert ids(parse_codex({"data": [{"model": "a", "displayName": "A"}, {"model": "b", "hidden": True}]})) == ["a"]
    pairs = lambda models: [(m["id"], m["label"]) for m in models]  # noqa: E731
    assert pairs(parse_claude({"models": [
        {"value": "default", "displayName": "Default"},
        {"value": "opus", "displayName": "Opus", "description": "Opus 4.7 · Most capable"},
        {"value": "x", "displayName": "X", "description": "Something else"}]})) == [("opus", "Opus 4.7"), ("x", "X")]
    # Qwen Code adds the sign-in type, and ids that only mean something inside its own session
    assert pairs(parse_acp({"models": {"availableModels": [
        {"modelId": "qwen3(qwen-oauth)", "name": "Qwen 3"}, {"modelId": "qwen-route:v1:ab", "name": "?"}]}})) == [("qwen3", "Qwen 3")]
    # the newer form of the protocol, flat and grouped
    assert ids(parse_acp({"configOptions": [
        {"id": "mode", "category": "mode", "options": [{"value": "plan"}]},
        {"id": "m", "category": "model", "options": [{"value": "a", "name": "A"},
                                                     {"group": "g", "options": [{"value": "b", "name": "B"}]}]}]})) == ["a", "b"]


FAKE = """
import json, sys
print("starting up")
for line in sys.stdin:
    d = json.loads(line)
    if d.get("id") == 1:
        print(json.dumps({"id": 1, "result": {}}), flush=True)
    if d.get("id") == 2:
        print("failed to decode models response", file=sys.stderr, flush=True)
        print(json.dumps({"method": "note"}))
        print(json.dumps({"id": 2, "result": {"n": 7}}), flush=True)
    if d.get("id") == 3:
        sys.exit("please log in")
"""


def reply(n):
    return lambda d: d.get("id") == n


async def test_exchange_json(tmp_path):
    script = tmp_path / "fake.py"
    script.write_text(FAKE)
    cmd = [sys.executable, str(script)]
    replies, err = await exchange_json(cmd, [([{"id": 1}], reply(1)), ([{"id": 2}], reply(2))], timeout=20)
    assert replies[-1]["result"] == {"n": 7} and "failed to decode" in err
    with pytest.raises(RuntimeError, match="please log in"):
        await exchange_json(cmd, [([{"id": 3}], reply(3))], timeout=20)
    with pytest.raises(TimeoutError):
        await exchange_json(cmd, [([{"id": 9}], reply(9))], timeout=1)


async def test_an_outdated_codex_is_pointed_out(monkeypatch):
    async def fake(cmd, steps, **kw):
        return [{"id": 1, "result": {}}, {"id": 2, "result": {"data": [{"model": "gpt-x"}]}}], "failed to decode models response"

    monkeypatch.setattr("vtma.llm.cli_models.exchange_json", fake)
    models, note = await list_cli_models("codex", "codex")
    assert ids(models) == ["gpt-x"] and "needs an update" in note


async def test_api_lists(monkeypatch):
    seen = []

    def handler(request: httpx.Request):
        seen.append(str(request.url))
        if "github" in str(request.url):
            return httpx.Response(200, json=[{"id": "openai/gpt-4.1"}])
        return httpx.Response(200, json={"data": [{"id": "models/gemini-b"}, {"id": "models/gemini-a"}]})

    real = httpx.AsyncClient
    monkeypatch.setattr("vtma.llm.openai_compat.httpx.AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert ids(await build(make_profile("g", {"preset": "gemini", "api_key": "k"})).list_models()) == ["gemini-a", "gemini-b"]
    assert ids(await build(make_profile("h", {"preset": "github-models", "api_key": "k"})).list_models()) == ["openai/gpt-4.1"]
    assert seen[1] == "https://models.github.ai/catalog/models"


def test_thinking_levels_are_read():
    said = """opencode/deep
{
  "name": "Deep",
  "capabilities": { "reasoning": true, "input": { "image": false } },
  "variants": { "none": {}, "high": {} }
}
opencode/plain
{
  "name": "Plain",
  "capabilities": { "reasoning": false, "input": { "image": true } },
  "variants": {}
}
"""
    deep, plain = parse_opencode(said)
    assert deep["efforts"] == ["off", "high"] and deep["vision"] is False and deep["label"] == "Deep · opencode"
    assert plain["efforts"] == [] and plain["vision"] is True
    codex = parse_codex({"data": [{"model": "a", "supportedReasoningEfforts": [{"reasoningEffort": "none"}, {"reasoningEffort": "low"}]}]})
    assert codex[0]["efforts"] == ["off", "low"]
    assert parse_claude({"models": [{"value": "opus", "supportedEffortLevels": ["low", "max"]}]})[0]["efforts"] == ["low", "max"]


def _listed(monkeypatch, data):
    from vtma.llm import catalog

    monkeypatch.setattr(catalog, "_data", {k: {m["id"]: m for m in v} for k, v in data.items()})


def _model(mid, date="2026-01-01", levels=("low", "high")):
    return {"id": mid, "name": mid.title(), "release_date": date, "reasoning": True, "reasoning_options": [{"type": "effort", "values": list(levels)}],
            "modalities": {"input": ["text", "image"], "output": ["text"]}}


async def test_claude_lists_models_newer_than_the_installed_tool(monkeypatch):
    _listed(monkeypatch, {"anthropic": [_model("claude-old", "2025-01-01"), _model("claude-new", "2026-12-01")]})
    models = await build(make_profile("c", {"preset": "claude-code"})).list_models()
    assert ids(models) == ["claude-new", "claude-old"] and models[0]["efforts"] == ["low", "high"]


async def test_gemini_cli_leaves_out_what_it_does_not_serve(monkeypatch):
    _listed(monkeypatch, {"google": [_model("gemini-x"), _model("gemma-x")]})
    models = await build(make_profile("g", {"preset": "gemini-cli"})).list_models()
    assert ids(models) == ["gemini-x"] and models[0]["efforts"] == []  # the tool has no setting for it


def test_a_failed_list_shows_no_made_up_names(mock_config, monkeypatch):
    from fastapi.testclient import TestClient

    from vtma.server import app

    async def fail(*a, **kw):
        raise RuntimeError("too old")

    monkeypatch.setattr("vtma.llm.cli_models.list_cli_models", fail)
    monkeypatch.setattr("vtma.llm.cli_bridge.shutil.which", lambda exe: exe)
    app.state.allowed_hosts.add("testserver")
    with TestClient(app) as c:
        r = c.post("/api/providers/models", json={"name": "g", "entry": {"preset": "gemini-cli"}}, headers={"x-vtma": "1"})
    assert r.json() == {"models": [], "error": "too old"}


def test_effort_reaches_each_tool():
    from vtma.llm.base import careful_calls

    def words(preset, level):
        llm = build(make_profile("x", {"preset": preset, "reasoning": level}))
        level = llm._reasoning()
        return [w.replace("{reasoning}", level) for part in llm.profile.command if isinstance(part, list)
                and "{reasoning}" in " ".join(part) and level for w in part]

    assert words("codex", "xhigh") == ["-c", "model_reasoning_effort=xhigh"]
    assert words("codex", "off") == ["-c", "model_reasoning_effort=none"]
    assert words("claude-code", "max") == ["--effort", "max"]
    assert words("opencode", "low") == ["--variant", "low"]
    assert words("opencode", "") == [] and words("claude-code", "on") == []
    with careful_calls():
        assert words("codex", "low") == [] and words("codex", "high")


def test_effort_in_the_form_each_service_expects(monkeypatch):
    from vtma.llm.anthropic import thinking_fields
    from vtma.llm.openai_compat import reasoning_fields

    _listed(monkeypatch, {"anthropic": [_model("claude-new")], "openai": [_model("gpt-new", levels=("none", "low")), _model("gpt-old")]})

    def f(preset, level, model=""):
        return reasoning_fields(make_profile("x", {"preset": preset, "reasoning": level, "model": model}))

    assert f("gemini", "off") == {"reasoning_effort": "none"} and f("groq", "high") == {"reasoning_effort": "high"}
    assert f("openai", "off", "gpt-new") == {"reasoning_effort": "none"} and f("openai", "off", "gpt-old") == {"reasoning_effort": "low"}
    assert f("deepseek", "off") == {"thinking": {"type": "disabled"}}
    assert f("dashscope", "on") == {"enable_thinking": True} and f("openrouter", "on") == {"reasoning": {"enabled": True}}
    claude = lambda level: thinking_fields(make_profile("a", {"preset": "anthropic", "reasoning": level, "model": "claude-new"}), 8000)  # noqa: E731
    assert claude("high") == {"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}}
    assert claude("off") == {} and claude("max") == {} and claude("") == {}


async def test_a_refused_thinking_level_does_not_stop_the_answer(monkeypatch):
    sent = []

    def handler(request: httpx.Request):
        import json

        sent.append(json.loads(request.content))
        if "reasoning_effort" in sent[-1]:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: reasoning_effort"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    real = httpx.AsyncClient
    monkeypatch.setattr("vtma.llm.openai_compat.httpx.AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    llm = build(make_profile("g", {"preset": "groq", "api_key": "k", "model": "m", "reasoning": "low"}))
    assert await llm.complete("s", "u") == "hi" and await llm.complete("s", "u") == "hi"
    assert ["reasoning_effort" in b for b in sent] == [True, False, False]  # and it is not tried again
