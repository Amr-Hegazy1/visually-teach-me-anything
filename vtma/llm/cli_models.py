"""Ask a signed-in command-line agent which models it offers.

These tools have no /models address, but each can say what its own model picker shows, without a prompt being
sent (so listing costs nothing). A preset names the way in ``models_via``:

* ``opencode``: ``opencode models`` prints them.
* ``codex``: ``codex app-server`` answers ``model/list``.
* ``claude``: Claude Code names them in reply to the ``initialize`` request of its streaming mode.
* ``acp``: tools that speak the Agent Client Protocol (Gemini, Copilot, Qwen) name them when a session opens.
"""

from __future__ import annotations

import json
import os
import re
import tempfile

from ..util import arun, exchange_json, strip_ansi
from .base import LLMError, model_item
from .catalog import NOT_CHAT

TIMEOUT = 80  # Gemini CLI alone can take most of a minute to start on Windows

OUTDATED = "Codex needs an update to show the newest models."


def parse_opencode(stdout: str) -> list[dict]:
    """``opencode models --verbose``: each name on a line of its own, then what is known about it as JSON."""
    out, name, body = [], "", []

    def close():
        if not name:
            return
        try:
            d = json.loads("\n".join(body)) if body else {}
        except ValueError:
            d = {}
        caps = d.get("capabilities") or {}
        levels = ["off" if v == "none" else v for v in d.get("variants") or {}]
        known = (levels if caps.get("reasoning") else []) if d else None
        label = f"{d['name']} · {name.split('/')[0]}" if d.get("name") else name
        out.append(model_item(name, label, known, (caps.get("input") or {}).get("image")))

    for line in strip_ansi(stdout).splitlines():
        if re.fullmatch(r"[\w.@-]+/\S+", line.rstrip()):
            close()
            name, body = line.strip(), []
        elif line.startswith((" ", "{", "}")):
            body.append(line)
    close()
    return out


def parse_codex(result: dict) -> list[dict]:
    return [model_item(m.get("model") or m.get("id"), m.get("displayName"),
                       ["off" if e.get("reasoningEffort") == "none" else e.get("reasoningEffort")
                        for e in m.get("supportedReasoningEfforts") or []],
                       "image" in (m.get("inputModalities") or ["image"]))
            for m in result.get("data") or [] if not m.get("hidden")]


def parse_claude(result: dict) -> list[dict]:
    out = []
    for m in result.get("models") or []:
        if m.get("value") in (None, "", "default"):  # the picker's empty choice already means the default
            continue
        # "Opus 4.7 · Most capable for complex work": the alias alone does not say which version it is
        version = (m.get("description") or "").split(" · ")[0]
        name = m.get("displayName") or m["value"]
        out.append(model_item(m["value"], version if version.lower().startswith(name.lower()) else name,
                              m.get("supportedEffortLevels") or []))
    return out


def parse_acp(result: dict) -> list[dict]:
    found = [(m.get("modelId") or m.get("id"), m.get("name"))
             for m in (result.get("models") or {}).get("availableModels") or []]
    if not found:  # newer versions of the protocol list models as a session option
        for opt in result.get("configOptions") or []:
            if opt.get("category") == "model" or opt.get("id") == "model":
                for o in opt.get("options") or []:
                    found += [(x.get("value"), x.get("name")) for x in (o.get("options") or [o])]
    out = []
    for mid, name in found:
        mid = str(mid or "")
        if mid.startswith("qwen-route:"):  # only means something inside that session, not to --model
            continue
        out.append(model_item(re.sub(r"\([\w-]+\)$", "", mid), name))  # Qwen Code writes "model(sign-in type)"
    return out


def _reply_to(n: int):
    return lambda d: d.get("id") == n and ("result" in d or "error" in d)


def _result(reply: dict) -> dict:
    if reply.get("error"):
        err = reply["error"]
        raise LLMError(str(err.get("message") if isinstance(err, dict) else err)[:400])
    return reply.get("result") or {}


async def list_cli_models(exe: str, via: str, acp_flag: str = "--acp", timeout: float = TIMEOUT) -> tuple[list[dict], str]:
    """The models the tool at ``exe`` offers, and a remark for the user ("" when there is none)."""
    env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb"}
    note = ""
    with tempfile.TemporaryDirectory(prefix="vtma-models-", ignore_cleanup_errors=True) as wd:
        opts = {"timeout": timeout, "cwd": wd, "env": env}
        if via == "opencode":
            # Without plugins: one that hangs or crashes while loading would take the list down with it.
            for argv in (["models", "--pure", "--verbose"], ["models"]):
                code, out, err = await arun([exe, *argv], **{**opts, "timeout": timeout / 2})
                models = [m for m in parse_opencode(out.decode(errors="ignore")) if not NOT_CHAT.search(m["id"])]
                if models:
                    break
            if not models:
                said = strip_ansi((err or out).decode(errors="ignore")).strip()
                raise LLMError(f"opencode models failed: {said[-400:] or f'exit code {code}'}")
        elif via == "codex":
            hello = {"id": 1, "method": "initialize",
                     "params": {"clientInfo": {"name": "vtma", "title": "Visually Teach Me Anything", "version": "1"}}}
            replies, err = await exchange_json([exe, "app-server"], [
                ([hello], _reply_to(1)),
                ([{"method": "initialized"}, {"id": 2, "method": "model/list", "params": {"limit": 100}}], _reply_to(2)),
            ], **opts)
            models = parse_codex(_result(replies[-1]))
            if "failed to decode models response" in err:
                note = OUTDATED
        elif via == "claude":
            ask = {"type": "control_request", "request_id": "1", "request": {"subtype": "initialize"}}
            argv = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                    "--tools", "", "--no-session-persistence"]
            replies, _ = await exchange_json(argv, [([ask], lambda d: d.get("type") == "control_response")], **opts)
            resp = replies[-1].get("response") or {}
            if resp.get("subtype") == "error":
                raise LLMError(str(resp.get("error"))[:400])
            result = resp.get("response") or {}
            models = parse_claude(result)
            for m in result.get("models") or []:
                if m.get("value") == "default" and m.get("description"):
                    note = f"The default is {m['description'].split(' · ')[0]}."
        elif via == "acp":
            hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": 1, "clientCapabilities": {}}}
            session = {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": wd, "mcpServers": []}}
            replies, _ = await exchange_json([exe, acp_flag], [([hello], _reply_to(1)), ([session], _reply_to(2))], **opts)
            models = parse_acp(_result(replies[-1]))
        else:
            return [], ""
    if not models:
        raise LLMError("This version of the tool does not say which models it offers. Updating it may help.")
    return list({m["id"]: m for m in models if m["id"]}.values()), note
