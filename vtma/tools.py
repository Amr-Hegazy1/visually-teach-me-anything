"""Install, update and sign in to the command-line tools behind a subscription, from buttons in Settings.

Every command here is fixed: nothing that comes in over the web app ends up in one.
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

import httpx

from .util import arun, strip_ansi

TOOLS: dict[str, dict] = {
    "codex": {"exe": "codex", "package": "@openai/codex", "login": ["codex", "login"]},
    "claude-code": {"exe": "claude", "package": "@anthropic-ai/claude-code", "login": ["claude", "auth", "login"],
                    "self_update": ["update"]},
    "gemini-cli": {"exe": "gemini", "package": "@google/gemini-cli", "login": ["gemini"]},
    "copilot": {"exe": "copilot", "package": "@github/copilot", "login": ["copilot", "login"], "self_update": ["update"]},
    "qwen-code": {"exe": "qwen", "package": "@qwen-code/qwen-code", "login": ["qwen"]},
    "opencode": {"exe": "opencode", "package": "opencode-ai", "login": ["opencode", "auth", "login"],
                 "self_update": ["upgrade"]},
}
_latest: dict[str, tuple[float, str]] = {}


class ToolError(RuntimeError):
    pass


def _version(text: str) -> str:
    m = re.search(r"\d+\.\d+\.\d+", text)
    return m.group(0) if m else ""


def newer(latest: str, installed: str) -> bool:
    def parts(v):
        return [int(x) for x in v.split(".")]

    return bool(latest and installed) and parts(latest) > parts(installed)


async def _latest_version(package: str) -> str:
    at, v = _latest.get(package, (0, ""))
    if time.time() - at > 3600:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                v = _version((await client.get(f"https://registry.npmjs.org/{package}/latest")).json().get("version", ""))
        except (httpx.HTTPError, ValueError, AttributeError):
            v = ""
        _latest[package] = (time.time(), v)
    return v


def _version_on_disk(exe: str, package: str) -> str:
    """The version in the files npm installed. Asking the program itself can take a minute (Gemini CLI)."""
    real = Path(os.path.realpath(exe))
    for folder in (Path(exe).parent / "node_modules" / package, *real.parents):
        try:
            d = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("name") == package:
            return _version(str(d.get("version")))
    return ""


async def status(tool: str) -> dict:
    t = TOOLS[tool]
    exe = shutil.which(t["exe"])
    if not exe:
        return {"found": False, "can_install": bool(shutil.which("npm"))}

    async def installed() -> str:
        if v := _version_on_disk(exe, t["package"]):
            return v
        try:
            _c, out, _e = await arun([exe, "--version"], timeout=15)
            return _version(strip_ansi(out.decode(errors="ignore")))
        except (TimeoutError, OSError):
            return ""

    version, latest = await asyncio.gather(installed(), _latest_version(t["package"]))
    return {"found": True, "version": version, "latest": latest, "update": newer(latest, version)}


async def _npm_owns(exe: str, npm: str) -> bool:
    try:
        _c, out, _e = await arun([npm, "prefix", "-g"], timeout=40)
    except (TimeoutError, OSError):
        return False
    prefix = out.decode(errors="ignore").strip()
    return bool(prefix) and os.path.normcase(os.path.abspath(exe)).startswith(os.path.normcase(os.path.abspath(prefix)))


async def install(tool: str, log=lambda line: None) -> None:
    """Install the tool, or bring it up to date in the way it was installed."""
    t = TOOLS[tool]
    exe, npm = shutil.which(t["exe"]), shutil.which("npm")
    if exe and not (npm and await _npm_owns(exe, npm)):
        if not t.get("self_update"):
            raise ToolError(f"{t['exe']} was installed in another way, so it has to be updated the same way.")
        cmd = [exe, *t["self_update"]]
    elif npm:
        cmd = [npm, "install", "-g", f"{t['package']}@latest"]
    else:
        raise ToolError("Node.js is needed first. Install it from https://nodejs.org, then restart this app.")
    code, out, err = await arun(cmd, timeout=900)
    text = strip_ansi((out + b"\n" + err).decode(errors="ignore")).strip()
    log(text)
    if code != 0:
        raise ToolError(text[-600:] or f"The installer stopped with code {code}.")
    _latest.pop(t["package"], None)


def sign_in(tool: str) -> dict:
    """Open a terminal window with the tool's own sign-in, which needs a real terminal and usually opens the browser."""
    cmd = " ".join(TOOLS[tool]["login"])
    system = platform.system()
    if system == "Windows":
        subprocess.Popen(f"cmd /k {cmd}", creationflags=subprocess.CREATE_NEW_CONSOLE, cwd=os.path.expanduser("~"))
        return {"opened": True}
    if system == "Darwin":
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "{cmd}"',
                          "-e", 'tell application "Terminal" to activate'])
        return {"opened": True}
    for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
        if shutil.which(term):
            subprocess.Popen([term, "--", *TOOLS[tool]["login"]] if term == "gnome-terminal" else [term, "-e", cmd])
            return {"opened": True}
    return {"opened": False, "command": cmd}
