import json
import sys

import httpx
import pytest

from vtma import config
from vtma.llm import build, get_llm, make_profile
from vtma.llm.base import LLMError, strip_reasoning
from vtma.llm.cli_bridge import expand_command, parse_opencode_json
from vtma.llm.presets import PRESETS


def test_every_preset_builds():
    for pid in PRESETS:
        prof = make_profile(pid, {"preset": pid})
        assert prof.type in ("cli", "openai", "azure", "anthropic", "mock"), pid
        build(prof)


def test_profile_overrides_and_empty_model_keeps_default():
    prof = make_profile("x", {"preset": "openai", "model": "", "base_url": "http://localhost:1/v1"})
    assert prof.model == PRESETS["openai"]["model"]
    assert prof.base_url == "http://localhost:1/v1"


def test_expand_command_optional_groups():
    tpl = ["tool", ["-m", "{model}"], "-o", "{output_file}", ["--image={image}"]]
    assert expand_command(tpl, {"model": "", "output_file": "o.txt"}, []) == ["tool", "-o", "o.txt"]
    out = expand_command(tpl, {"model": "big", "output_file": "o.txt"}, ["a.png", "b.png"])
    assert out == ["tool", "-m", "big", "-o", "o.txt", "--image=a.png", "--image=b.png"]


def test_parse_opencode_json():
    events = [{"type": "step_start"}, {"type": "text", "part": {"type": "text", "text": "Hello "}},
              {"type": "text", "part": {"type": "text", "text": "world"}}, {"type": "step_finish"}]
    out = parse_opencode_json("\n".join(json.dumps(e) for e in events))
    assert "Hello" in out and "world" in out and "step" not in out


def test_opencode_reasoning_cut_off_is_explained():
    # A reasoning model that spends its whole budget thinking finishes with reason "length" and no text.
    events = [{"type": "step_start"},
              {"type": "step_finish", "part": {"type": "step-finish", "reason": "length",
                                               "tokens": {"output": 0, "reasoning": 32000}}}]
    with pytest.raises(LLMError, match="reasoning"):
        parse_opencode_json("\n".join(json.dumps(e) for e in events))


async def test_openai_compatible_request(monkeypatch):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "READY"}, "finish_reason": "stop"}]})

    real = httpx.AsyncClient

    class Fake(real):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr("vtma.llm.openai_compat.httpx.AsyncClient", Fake)
    llm = build(make_profile("or", {"preset": "openrouter", "api_key": "sk-test", "model": "some/model"}))
    assert await llm.complete("sys", "hi") == "READY"
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["model"] == "some/model"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}


async def test_reasoning_setting_and_usage_reach_the_request_and_the_lesson(monkeypatch):
    from vtma.llm import base
    from vtma.llm.openai_compat import reasoning_fields
    from vtma.pipeline.lesson import Studio

    bodies = []

    def handler(request: httpx.Request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 800, "cost": 0.0004,
                      "completion_tokens_details": {"reasoning_tokens": 500}}})

    real = httpx.AsyncClient

    class Fake(real):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr("vtma.llm.openai_compat.httpx.AsyncClient", Fake)
    entry = {"preset": "openrouter", "api_key": "sk-test", "model": "qwen/qwen4-35b-a3b", "reasoning": "low",
             "extra_body": {"provider": {"sort": "price"}}}
    lesson = {"id": "x"}
    base.on_usage.set(lambda u: Studio._count_usage(lesson, u))
    llm = build(make_profile("q", entry))
    assert await llm.complete("sys", "hi") == "OK"
    assert await llm.complete("sys", "hi again") == "OK"
    assert bodies[0]["reasoning"] == {"effort": "low"} and bodies[0]["provider"] == {"sort": "price"}
    assert lesson["usage"]["qwen/qwen4-35b-a3b"] == {"calls": 2, "in": 2400, "out": 1600, "reasoning": 1000,
                                                     "cost": 0.0008}
    assert Studio.usage_text(lesson) == ("qwen/qwen4-35b-a3b: 2 calls, 2k tokens in, 2k out "
                                         "(1k of it hidden reasoning), $0.00")
    # each kind of server gets the setting in the form it reads
    local = make_profile("l", {"preset": "custom", "base_url": "http://localhost:8000/v1", "reasoning": "off"})
    assert reasoning_fields(local) == {"chat_template_kwargs": {"enable_thinking": False}}
    assert reasoning_fields(make_profile("o", {"preset": "openrouter", "reasoning": "off"})) == {
        "reasoning": {"enabled": False}}
    assert reasoning_fields(make_profile("a", {"preset": "openai", "reasoning": "high"})) == {
        "reasoning_effort": "high"}
    assert reasoning_fields(make_profile("d", {"preset": "openrouter"})) == {}
    # a check works its numbers through: a connection turned down for speed thinks at the model's default for it
    with base.careful_calls():
        assert reasoning_fields(local) == {}
        assert await llm.complete("sys", "check this") == "OK"
    assert "reasoning" not in bodies[-1] and bodies[-1]["provider"] == {"sort": "price"}
    assert reasoning_fields(local) == {"chat_template_kwargs": {"enable_thinking": False}}


def test_reasoning_written_into_the_answer_is_dropped():
    """Local reasoning models (llama.cpp, vLLM, LM Studio) often put their thinking in the answer itself."""
    assert strip_reasoning("<think>\nfirst x, then y\n</think>\n\nself.at(0)") == "self.at(0)"
    assert strip_reasoning("  <thinking>hmm</thinking>READY") == "READY"
    assert strip_reasoning("the template opened the tag, so only it closes</think>\nREADY") == "READY"
    assert strip_reasoning("<think>cut off while still thinking") == ""
    assert strip_reasoning("a = b  # no reasoning here") == "a = b  # no reasoning here"


async def test_a_reasoning_model_answer_is_cleaned_and_a_spent_budget_explained(monkeypatch):
    replies = [{"choices": [{"message": {"content": "<think>plan the reply</think>\nREADY"}, "finish_reason": "stop"}]},
               {"choices": [{"message": {"content": "", "reasoning": "long thoughts"}, "finish_reason": "length"}]}]
    calls = []

    def handler(request: httpx.Request):
        calls.append(1)
        return httpx.Response(200, json=replies[min(len(calls), 2) - 1])

    real = httpx.AsyncClient

    class Fake(real):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr("vtma.llm.openai_compat.httpx.AsyncClient", Fake)
    llm = build(make_profile("local", {"preset": "openai", "base_url": "http://localhost:1/v1", "model": "qwen3"}))
    assert await llm.complete("sys", "hi") == "READY"
    with pytest.raises(LLMError, match="whole answer budget on reasoning"):
        await llm.complete("sys", "hi")
    assert len(calls) == 2  # not asked again: it would end the same way


async def test_anthropic_request(monkeypatch):
    def handler(request: httpx.Request):
        assert request.headers["x-api-key"] == "k"
        body = json.loads(request.content)
        assert body["system"] == "sys"
        return httpx.Response(200, json={"content": [{"type": "text", "text": "READY"}], "stop_reason": "end_turn"})

    real = httpx.AsyncClient

    class Fake(real):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr("vtma.llm.anthropic.httpx.AsyncClient", Fake)
    llm = build(make_profile("a", {"preset": "anthropic", "api_key": "k"}))
    assert await llm.complete("sys", "hi") == "READY"


async def test_cli_bridge_stdin_and_file(tmp_path):
    script = tmp_path / "fake_cli.py"
    script.write_text(
        "import sys\n"
        "prompt = sys.stdin.read()\n"
        "out = sys.argv[sys.argv.index('-o') + 1]\n"
        "open(out, 'w').write('got ' + str(len(prompt)) + ' chars; has instructions: ' + str('<instructions>' in prompt))\n")
    llm = build(make_profile("c", {"preset": "custom-cli", "command": [sys.executable, str(script), "-o", "{output_file}"],
                                   "stdin": True, "output": "file"}))
    reply = await llm.complete("be brief", "hello")
    assert reply.startswith("got ") and "has instructions: True" in reply


async def test_opencode_refusal_is_reported_at_once(tmp_path):
    """OpenCode keeps retrying a refused request (free limit reached) until our timeout; its log shows why, so the
    request stops at once with the real reason instead of "too slow"."""
    import time

    fake = tmp_path / "opencode"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys, time\n"
        "logs = '--print-logs' in sys.argv\n"
        "if 'limit' in open(sys.argv[sys.argv.index('-f') + 1]).read():\n"
        "    if logs:\n"
        "        print('timestamp=x level=ERROR message=\"stream error\" error=\"AI_APICallError: Free usage limit "
        "reached. Subscribe to keep going\"', file=sys.stderr, flush=True)\n"
        "    time.sleep(60)\n"
        "print('timestamp=x level=INFO message=init', file=sys.stderr)\n"
        "print(json.dumps({'type': 'text', 'part': {'text': 'fine'}}))\n")
    fake.chmod(0o755)
    profile = {"preset": "opencode", "command": [str(fake), "run", "--format", "json", "Follow the file", "-f",
                                                 "{prompt_file}"], "output": "opencode-json", "timeout": 50}
    llm = build(make_profile("o", profile))
    assert await llm.complete("s", "hello") == "fine"
    t0 = time.time()
    with pytest.raises(LLMError, match="free usage limit is reached"):
        await llm.complete("s", "over the limit")
    assert time.time() - t0 < 20


async def test_cli_bridge_missing_command():
    llm = build(make_profile("c", {"preset": "custom-cli", "command": ["definitely-not-a-real-cli-xyz"]}))
    with pytest.raises(LLMError):
        await llm.complete("s", "u")


def test_get_llm_roles(mock_config):
    cfg = config.load()
    cfg["providers"]["other"] = {"preset": "mock"}
    cfg["roles"]["ask"] = "other"
    assert get_llm(cfg, "ask").profile.name == "other"
    assert get_llm(cfg, "write").profile.name == "demo"
    with pytest.raises(LLMError):
        get_llm(cfg, "write", override="missing")


def test_config_masking_roundtrip(vtma_home):
    cfg = config.load()
    cfg["providers"]["k"] = {"preset": "openai", "api_key": "sk-secret-1234"}
    config.save(cfg)
    shown = config.masked(config.load())
    assert "secret" not in json.dumps(shown)
    restored = config.unmask(shown, config.load())
    assert restored["providers"]["k"]["api_key"] == "sk-secret-1234"


async def test_slow_model_gets_one_more_try_and_retries_are_reported(monkeypatch):
    """A model that times out is tried twice, not four times, and each retry is reported to the caller."""
    from vtma.llm import base

    calls, heard = [], []

    class Slow(base.LLM):
        async def _complete(self, system, user, images, max_tokens):
            calls.append(1)
            raise base.RetryableError("opencode timed out after 900s without answering", wait=0.01, timeout=True)

    token = base.on_retry.set(heard.append)
    try:
        with pytest.raises(LLMError, match="too slow"):
            await Slow(make_profile("x", {"preset": "mock"})).complete("s", "u")
    finally:
        base.on_retry.reset(token)
    assert len(calls) == 2
    assert len(heard) == 1 and "Trying again (2 of 2)" in heard[0]


async def test_backup_connection_answers_when_the_first_is_too_slow():
    from vtma.llm.base import LLM, FallbackLLM, Profile, RetryableError

    calls = []

    class Slow(LLM):
        async def _complete(self, system, user, images, max_tokens):
            calls.append("slow")
            raise RetryableError("timed out", timeout=True, wait=0)

    class Fast(LLM):
        async def _complete(self, system, user, images, max_tokens):
            calls.append("fast")
            return "READY"

    chain = FallbackLLM([Slow(Profile(name="slow")), Fast(Profile(name="fast"))])
    assert await chain.complete("s", "u") == "READY"
    # With a backup waiting, the slow connection gets one try instead of two.
    assert calls == ["slow", "fast"]

    cfg = {"providers": {"a": {"preset": "mock"}, "b": {"preset": "mock"}}, "active_provider": "a",
           "roles": {}, "fallbacks": ["a", "b", "missing"]}
    llm = get_llm(cfg, "write")
    assert isinstance(llm, FallbackLLM) and [c.profile.name for c in llm.chain] == ["a", "b"]
    assert not isinstance(get_llm({**cfg, "fallbacks": []}, "write"), FallbackLLM)


def test_vtma_use_sets_how_long_a_thinking_model_thinks(vtma_home, capsys):
    from vtma import cli

    cli.main(["use", "openrouter", "--model", "qwen/qwen4-35b-a3b", "--key-env", "OPENROUTER_API_KEY",
              "--reasoning", "off", "--vision", "off"])
    entry = config.load()["providers"]["openrouter"]
    assert entry["model"] == "qwen/qwen4-35b-a3b" and entry["reasoning"] == "off"
    from vtma.llm import make_profile

    assert make_profile("openrouter", entry).reasoning == "off"


async def test_whether_a_model_sees_images_comes_from_its_server(monkeypatch):
    """OpenRouter lists each model's inputs and Ollama each model's capabilities: the connection reads them, so a
    model that can see is shown its own frames without anyone ticking a box. Other servers do not say."""
    def handler(request: httpx.Request):
        if request.url.host == "openrouter.ai":
            return httpx.Response(200, json={"data": [
                {"id": "qwen/qwen4-35b-a3b", "architecture": {"input_modalities": ["text", "image", "video"]}},
                {"id": "deepseek/deepseek-chat", "architecture": {"input_modalities": ["text"]}}]})
        if request.url.path == "/api/show":
            name = json.loads(request.content)["model"]
            return httpx.Response(200, json={"capabilities": ["completion", "vision"] if "vl" in name else ["completion"]})
        return httpx.Response(404)

    real = httpx.AsyncClient

    class Fake(real):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr("vtma.llm.openai_compat.httpx.AsyncClient", Fake)

    async def sees(entry):
        return await build(make_profile("t", entry)).accepts_images()

    assert await sees({"preset": "openrouter", "model": "qwen/qwen4-35b-a3b"}) is True
    assert await sees({"preset": "openrouter", "model": "qwen/qwen4-35b-a3b:nitro"}) is True  # a routing suffix
    assert await sees({"preset": "openrouter", "model": "deepseek/deepseek-chat"}) is False
    assert await sees({"preset": "openrouter", "model": "not/listed"}) is None
    assert await sees({"preset": "ollama", "model": "qwen3-vl:8b"}) is True
    assert await sees({"preset": "ollama", "model": "qwen3:8b"}) is False
    assert await sees({"preset": "vllm", "model": "whatever"}) is None


def test_vtma_use_turns_on_images_for_a_model_that_sees(vtma_home, monkeypatch, capsys):
    from vtma import cli
    from vtma.llm.openai_compat import OpenAICompatLLM

    async def yes(self):
        return True

    monkeypatch.setattr(OpenAICompatLLM, "accepts_images", yes)
    cli.main(["use", "openrouter", "--model", "qwen/qwen4-35b-a3b"])
    assert config.load()["providers"]["openrouter"]["vision"] is True
    assert "can see images" in capsys.readouterr().out
    cli.main(["use", "openrouter", "--model", "qwen/qwen4-35b-a3b", "--vision", "off"])  # the user's word wins
    assert config.load()["providers"]["openrouter"]["vision"] is False


async def test_a_helper_left_running_does_not_lose_the_answer(tmp_path):
    script = tmp_path / "tool.py"
    script.write_text("import subprocess, sys\n"
                      "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4)'], stdin=subprocess.DEVNULL,\n"
                      "                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                      "sys.stdin.read(); print('the answer')\n")
    llm = build(make_profile("x", {"preset": "custom-cli", "command": [sys.executable, str(script)], "stdin": True}))
    assert (await llm._complete("s", "u", [], None)).strip() == "the answer"


async def test_the_reason_survives_a_page_of_help(tmp_path):
    script = tmp_path / "tool.py"
    script.write_text("import sys\nsys.stdin.read()\nsys.exit('Invalid values: mode\\n' + '  --option  some help\\n' * 200)\n")
    llm = build(make_profile("x", {"preset": "custom-cli", "command": [sys.executable, str(script)], "stdin": True}))
    with pytest.raises(LLMError, match="Invalid values: mode"):
        await llm._complete("s", "u", [], None)


def test_the_error_line_is_kept_wherever_it_stands():
    from vtma.llm.cli_bridge import _ends

    said = "loading add-on\n" * 60 + "Error: This account requires a project\n    at file.js:1\n" + "goodbye\n" * 120
    assert _ends(said).startswith("Error: This account requires a project")
