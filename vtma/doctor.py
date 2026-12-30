"""Checks what is installed and what is missing, with a fix for each problem."""

from __future__ import annotations

import asyncio
import os
import platform
import shutil
import sys

from . import __version__, config
from .engines import canvas_engine, manim_engine
from .llm import make_profile
from .llm.presets import PRESETS


def _ok(name, detail="", fix=""):
    return {"name": name, "ok": True, "detail": detail, "fix": fix}


def _bad(name, detail="", fix="", optional=False):
    return {"name": name, "ok": False, "detail": detail, "fix": fix, "optional": optional}


def cli_found(preset_id: str, entry: dict | None = None) -> str | None:
    prof = make_profile("x", {"preset": preset_id, **(entry or {})})
    if prof.type != "cli" or not prof.command:
        return None
    exe = prof.command[0] if isinstance(prof.command[0], str) else ""
    return shutil.which(exe) if exe else None


def provider_check(cfg: dict) -> dict:
    name = cfg.get("active_provider") or ""
    entry = (cfg.get("providers") or {}).get(name)
    if not entry:
        return _bad("AI connection", "No AI connection is selected.", "Open Settings > AI and add one.")
    prof = make_profile(name, entry)
    label = f"{name}: {prof.label or prof.preset}" + (f" ({prof.model})" if prof.model else "")
    if prof.type == "cli":
        exe = prof.command[0] if prof.command else ""
        if not shutil.which(exe):
            install = PRESETS.get(prof.preset, {}).get("install", "")
            return _bad("AI connection", f"{label}: the '{exe}' command was not found.",
                        f"Install it ({install}) and sign in ({PRESETS.get(prof.preset, {}).get('login', '')}), "
                        "then restart vtma.")
        return _ok("AI connection", f"{label}: '{exe}' found. Use 'Test' in Settings to check the sign-in.")
    if prof.type in ("openai", "azure", "anthropic"):
        key = prof.api_key or (os.environ.get(prof.api_key_env) if prof.api_key_env else "")
        local = any(h in (prof.base_url or "") for h in ("localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal"))
        if not key and not local:
            return _bad("AI connection", f"{label}: no API key.",
                        f"Paste the key in Settings > AI or set {prof.api_key_env or 'the API key variable'} in .env.")
        return _ok("AI connection", f"{label} at {prof.base_url or 'default endpoint'}")
    return _ok("AI connection", label)


def research_check(cfg: dict) -> dict:
    """Which search backends can answer, and the MCP servers set for looking things up."""
    import importlib.util

    from . import research

    rc = cfg.get("research") or {}
    if str(rc.get("mode") or "auto") == "off":
        return _ok("Web research", "off (Settings > Web research)")
    ready, missing = [], []
    for b in research.backends(rc):
        if b == "duckduckgo":
            (ready if importlib.util.find_spec("ddgs") else missing).append(b if importlib.util.find_spec("ddgs")
                                                                            else "duckduckgo (pip install ddgs)")
        elif b in ("brave", "tavily"):
            (ready if research._key(rc.get(b) or {}) else missing).append(
                b if research._key(rc.get(b) or {}) else f"{b} (set {(rc.get(b) or {}).get('api_key_env') or 'its key'})")
        elif b == "openrouter":
            (ready if research._openrouter_conn(rc)[0] else missing).append(
                b if research._openrouter_conn(rc)[0] else "openrouter (set OPENROUTER_API_KEY)")
        elif b == "searxng":
            (ready if (rc.get("searxng") or {}).get("url") else missing).append(
                b if (rc.get("searxng") or {}).get("url") else "searxng (set its address)")
    servers = research.mcp_servers(rc)
    if servers and not importlib.util.find_spec("mcp"):
        missing.append('connected tools (pip install "mcp>=2", Python 3.11 or newer)')
    detail = ", ".join(ready) or "no search backend ready"
    if servers:
        detail += f"; tools from {len(servers)} MCP server(s): {', '.join(servers)}"
    if missing:
        detail += f"; not ready: {', '.join(missing)}"
    if not ready and not servers:
        return _bad("Web research", detail, "pip install ddgs (free search), or set a Brave/Tavily key in Settings",
                    optional=True)
    return _ok("Web research", detail + " (try it: vtma search \"your topic\")")


async def browser_check(cfg: dict) -> dict:
    if not canvas_engine.playwright_available():
        return _bad("Storybook engine (browser)", "Playwright is not installed.",
                    "pip install playwright && python -m playwright install chromium", optional=True)
    r = canvas_engine.get_renderer(cfg.get("chromium_path") or "")
    try:
        await asyncio.wait_for(r._ensure(), 60)
        return _ok("Storybook engine (browser)", f"headless browser ready ({r.browser_name or 'chromium'})")
    except Exception as exc:  # noqa: BLE001
        return _bad("Storybook engine (browser)", f"Could not start a browser: {str(exc)[:200]}",
                    "Run: python -m playwright install chromium  (or set chromium_path to Chrome/Edge in Settings)",
                    optional=True)


async def run_checks(deep: bool = True) -> list[dict]:
    cfg = config.load()
    out = []
    v = sys.version_info
    out.append(_ok("Python", f"{platform.python_version()} on {platform.system()} {platform.machine()}")
               if v >= (3, 10) else _bad("Python", platform.python_version(), "Python 3.10 or newer is required."))
    try:
        from .util import ffmpeg_exe

        out.append(_ok("ffmpeg", ffmpeg_exe()))
    except Exception as exc:  # noqa: BLE001
        out.append(_bad("ffmpeg", str(exc), "pip install imageio-ffmpeg  (or install ffmpeg)"))
    out.append(provider_check(cfg))
    out.append(research_check(cfg))
    if manim_engine.available():
        try:
            from importlib.metadata import version

            mv = version("manim")
        except Exception:
            mv = "?"
        out.append(_ok("Chalkboard engine (Manim)", f"manim {mv}"))
        try:
            import matplotlib  # noqa: F401

            has_mpl = True
        except Exception:
            has_mpl = False
        if manim_engine.latex_available():
            out.append(_ok("LaTeX", "real LaTeX equations"))
        elif has_mpl:
            out.append(_ok("Equations", "Computer Modern via matplotlib (install LaTeX for TeX's exact output)"))
        else:
            out.append(_bad("Equations", "Neither LaTeX nor matplotlib is installed: equations fall back to plain text.",
                            "pip install matplotlib  (or install a TeX distribution with dvisvgm)", optional=True))
    else:
        out.append(_bad("Chalkboard engine (Manim)", "manim is not installed.",
                        "pip install manim  (Linux also needs: libcairo2-dev libpango1.0-dev pkg-config)", optional=True))
    if deep:
        out.append(await browser_check(cfg))
    elif canvas_engine.playwright_available():
        out.append(_ok("Storybook engine (browser)", "playwright installed"))
    if not manim_engine.available() and not canvas_engine.playwright_available():
        out.append(_bad("Animation engines", "No engine installed: lessons cannot be made.",
                        "pip install 'visually-teach-me-anything[all]'"))
    tts = cfg.get("tts") or {}
    backend = tts.get("backend", "edge")
    if backend == "edge":
        try:
            import edge_tts  # noqa: F401

            out.append(_ok("Voice", "Edge neural voices (needs internet)"))
        except ImportError:
            out.append(_bad("Voice", "edge-tts is not installed.", "pip install edge-tts"))
    elif backend in ("chatterbox", "kokoro", "f5", "qwen3"):
        from .tts import worker_python

        py = worker_python(backend)
        out.append(_ok("Voice", f"{backend} installed ({py})") if py else
                   _bad("Voice", f"The {backend} model is not installed.", "Set it up in Settings > Voice."))
    else:
        out.append(_ok("Voice", backend))
    if tts.get("reference"):
        from .voices import get_voice

        ref = get_voice(tts["reference"])
        out.append(_ok("Reference voice", f"{ref['name']} ({ref['duration']}s)") if ref else
                   _bad("Reference voice", "The selected reference voice no longer exists.", "Pick another in Settings > Voice."))
    from .stt import available as stt_available

    st = stt_available(cfg)
    out.append(_ok("Speech to text", st) if st else
               _bad("Speech to text", "Not set up. Spoken questions use the browser's speech recognition instead.",
                    "Optional: pip install faster-whisper", optional=True))
    if (cfg.get("render") or {}).get("sandbox") == "docker":
        out.append(_ok("Docker sandbox", shutil.which("docker")) if manim_engine.docker_available() else
                   _bad("Docker sandbox", "Docker sandbox selected but docker was not found.", "Install Docker or set sandbox to local."))
    out.append(_ok("Data folder", str(config.home())))
    out.append(_ok("Version", __version__))
    return out
