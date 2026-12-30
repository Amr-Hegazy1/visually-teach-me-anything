"""Configuration: where data lives, user settings, and .env loading.

Settings are stored as JSON in ``<home>/config.json``. ``<home>`` is, in order:
``$VTMA_HOME``, ``./data`` inside a source checkout, or ``~/.vtma``.
API keys can live in the config file (kept out of git by .gitignore) or in
environment variables / a ``.env`` file, which is the recommended way.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_DIR = PACKAGE_DIR.parent

DEFAULT_CONFIG: dict[str, Any] = {
    # Named AI connections. Each entry starts from a preset (see vtma/llm/presets.py)
    # and can override any field: base_url, api_key, api_key_env, model, command ...
    "providers": {
        "default": {"preset": "codex", "model": ""},
    },
    "active_provider": "default",
    # Optionally route individual jobs to other connections (empty = active_provider).
    # plan: outline the lesson, write: script + animation code, ask: answer questions,
    # fix: repair code that failed to render.
    "roles": {"plan": "", "write": "", "ask": "", "fix": ""},
    # Backup connections, tried in this order when a request fails on the chosen one (too slow,
    # empty answer, rate limited, signed out). Useful with free models that come and go.
    "fallbacks": [],
    "tts": {
        "backend": "edge",  # edge | openai | elevenlabs | chatterbox | kokoro | f5 | qwen3 | system | command | silent
        "voice": "",  # backend-specific voice id; empty = sensible default for the language
        "rate": "+0%",  # edge only
        "reference": "",  # id of a saved reference voice used by cloning backends
        "openai": {"base_url": "https://api.openai.com/v1", "api_key": "", "api_key_env": "OPENAI_API_KEY",
                    "model": "gpt-4o-mini-tts", "voice": "alloy", "instructions": "Warm, curious teacher. Natural pacing."},
        "elevenlabs": {"api_key": "", "api_key_env": "ELEVENLABS_API_KEY", "model": "eleven_multilingual_v2", "voice_id": ""},
        "chatterbox": {"device": "auto", "exaggeration": 0.5, "cfg_weight": 0.5, "multilingual": False},
        "kokoro": {"voice": "af_heart", "lang_code": "a", "speed": 1.0},
        "f5": {"device": "auto"},
        "qwen3": {"model": "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "device": "auto"},
        "command": {"template": "", "stdin": True},
        "line_gap": 0.28,
    },
    "render": {
        "manim_quality": "m",  # l=480p15, m=720p30, h=1080p60 (preview renders)
        "export_quality": "h",
        "timeout": 420,  # seconds per render
        "max_repairs": 2,  # LLM attempts to fix code that fails
        # lines: Chalkboard parts are animated one narration line at a time; before each line the model sees the code
        # so far and the measured screen (names, positions, arrow ends, free space, problems). whole: in one go (faster)
        "build": "lines",
        "step_fixes": 2,  # extra tries for a line whose screen still has measured problems
        "parallel_segments": 2,  # segments produced at the same time
        "fact_check": True,  # before a part is recorded, the model re-checks its numbers, formulas and claims
        "fact_check_rounds": 2,  # a corrected script is checked again, up to this many checks in all
        "clarity_check": True,  # before that, the model reads the script as a beginner and explains what would lose one
        "visual_review": True,  # layout review: fix measured text collisions (Storybook) and, with a vision model, what it sees
        "sandbox": "local",  # local | docker (render Manim inside a network-less container)
        "docker_image": "vtma-manim-sandbox",
        "adapt_plan": True,  # questions can reshape the segments that have not been made yet
    },
    "defaults": {
        "engine": "auto",  # auto | manim | canvas
        "minutes": 5,
        "level": "curious high-school student",
        "language": "English",
    },
    "ingest": {"max_source_chars": 120000, "pdf_page_images": 24},
    # Looking the topic up before planning (see vtma/research.py). mode: auto = only for a topic with nothing
    # attached (nothing from attachments is searched for), on, off. backends: tried in order until one answers.
    "research": {
        "mode": "auto",
        "backends": ["duckduckgo"],  # duckduckgo (free) | brave | tavily | searxng | openrouter
        "max_rounds": 3,  # rounds of searching and reading before the notes are written
        "max_results": 5,  # per search
        "max_pages": 4,  # pages read in full
        "brave": {"api_key": "", "api_key_env": "BRAVE_API_KEY"},
        "tavily": {"api_key": "", "api_key_env": "TAVILY_API_KEY"},
        "searxng": {"url": ""},  # e.g. http://localhost:8888 (JSON output enabled)
        "openrouter": {"model": ""},  # OpenRouter's web search: the OpenRouter connection's key; model empty = its model
        # MCP servers whose tools the model may use while it looks things up, by name:
        # {"command": "npx", "args": ["-y", "tavily-mcp"], "env": {"TAVILY_API_KEY": "..."}} or {"url": "...", "headers": {...}}
        "mcp": {},
    },
    "stt": {"backend": "auto", "model": "small", "base_url": "", "api_key": "", "api_key_env": "OPENAI_API_KEY"},
    "chromium_path": "",  # Chrome/Chromium executable for the storybook engine (auto-detected if empty)
}

_lock = threading.RLock()


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def home() -> Path:
    env = os.environ.get("VTMA_HOME")
    if env:
        p = Path(env).expanduser().resolve()
    elif (REPO_DIR / "pyproject.toml").exists() and (REPO_DIR / "vtma").is_dir():
        p = REPO_DIR / "data"
    else:
        p = Path.home() / ".vtma"
    p.mkdir(parents=True, exist_ok=True)
    return p


def lessons_dir() -> Path:
    p = home() / "lessons"
    p.mkdir(parents=True, exist_ok=True)
    return p


def voices_dir() -> Path:
    p = home() / "voices"
    p.mkdir(parents=True, exist_ok=True)
    return p


def venvs_dir() -> Path:
    p = home() / "venvs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return home() / "config.json"


def load_dotenv() -> None:
    """Load KEY=VALUE lines from .env files without overriding real environment variables."""
    for candidate in (Path.cwd() / ".env", REPO_DIR / ".env", home() / ".env"):
        if not candidate.is_file():
            continue
        for raw in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:]
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value


def load() -> dict[str, Any]:
    with _lock:
        path = config_path()
        user: dict = {}
        if path.exists():
            try:
                user = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                backup = path.with_suffix(".broken.json")
                path.replace(backup)
                user = {}
        cfg = _deep_merge(DEFAULT_CONFIG, user)
        # Providers are a free-form mapping: don't merge the default entry into user entries.
        if user.get("providers"):
            cfg["providers"] = copy.deepcopy(user["providers"])
        return cfg


def save(cfg: dict[str, Any]) -> None:
    with _lock:
        path = config_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        tmp.replace(path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


SECRET_KEYS = {"api_key", "token", "connection_token"}
SECRET_MAPS = {"env", "headers", "connection_headers"}  # every value is a secret (an MCP server's key, a bearer header)
MASK = "••••"


def _secret(key: str, parent: str | None) -> bool:
    return key in SECRET_KEYS or parent in SECRET_MAPS


def masked(cfg: dict[str, Any]) -> dict[str, Any]:
    """Copy of the config with secrets replaced by a mask (safe to send to the browser)."""

    def walk(node, parent=None):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if _secret(k, parent) and isinstance(v, str) and v:
                    out[k] = MASK + (v[-4:] if len(v) >= 12 else "")
                else:
                    out[k] = walk(v, k)
            return out
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(cfg)


def unmask(new: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    """Restore secrets the browser sent back still masked."""

    def walk(n, o, parent=None):
        if isinstance(n, dict):
            out = {}
            for k, v in n.items():
                ov = o.get(k) if isinstance(o, dict) else None
                if _secret(k, parent) and isinstance(v, str) and v.startswith(MASK):
                    out[k] = ov if isinstance(ov, str) else ""
                else:
                    out[k] = walk(v, ov, k)
            return out
        return n

    return walk(new, old)
