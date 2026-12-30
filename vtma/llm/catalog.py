"""Which models exist now, and how long each can be told to think: the public list at https://models.dev.

OpenCode and Hermes Agent use the same list. It fills in what a connection does not say itself: a command-line tool
only knows the models that existed when it was installed, and a provider's /models address rarely says which thinking
levels a model accepts. Only a plain download is made; nothing about the user or their settings is sent.
"""

from __future__ import annotations

import asyncio
import re
import time

import httpx

from ..config import home
from ..util import read_json, write_json
from .base import model_item

URL = "https://models.dev/api.json"
FRESH = 4 * 3600
NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|moderation|transcri|realtime|rerank|imagen|veo|sora|-live|guard|image|lyria|deep-research", re.I)

_lock = asyncio.Lock()
_data: dict | None = None
_at = 0.0
_retry_at = 0.0


def _slim(raw: dict) -> dict:
    from .presets import PRESETS

    keep = {p["catalog"] for p in PRESETS.values() if p.get("catalog")}
    fields = ("id", "name", "release_date", "reasoning", "reasoning_options", "modalities", "status", "type")
    return {pid: {mid: {k: m[k] for k in fields if k in m} for mid, m in (raw[pid].get("models") or {}).items()}
            for pid in keep if pid in raw}


def _path():
    return home() / "cache" / "models.json"


def _from_disk() -> None:
    global _data, _at
    if _data is None:
        saved = read_json(_path(), {}) or {}
        _data, _at = saved.get("providers") or {}, saved.get("at") or 0


async def load(refresh: bool = False) -> dict:
    """{provider: {model id: facts}}. From memory, then the copy on disk; an old copy is better than none."""
    global _data, _at, _retry_at
    async with _lock:
        path = _path()
        _from_disk()
        now = time.time()
        if (now - _at > FRESH or refresh) and now > _retry_at:
            try:
                async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                    r = await client.get(URL)
                    r.raise_for_status()
                slim = _slim(r.json())
                if slim:
                    _data, _at = slim, now
                    path.parent.mkdir(parents=True, exist_ok=True)
                    write_json(path, {"at": now, "providers": slim})
            except (httpx.HTTPError, ValueError, OSError, AttributeError, TypeError):
                _retry_at = now + 300
        return _data


def efforts_of(fact: dict) -> list[str] | None:
    """The thinking levels of a model, in rising order: [] when it does not think, None when that is not known."""
    if fact.get("reasoning") is False:
        return []
    options = fact.get("reasoning_options")
    if not options:
        return None
    kinds = {o.get("type"): o for o in options if isinstance(o, dict)}
    if "effort" in kinds:
        levels = ["off" if v in (None, "none") else str(v) for v in kinds["effort"].get("values") or []]
        return (["off"] if "toggle" in kinds and "off" not in levels else []) + levels
    if "toggle" in kinds:
        return ["off", "on"]
    return ["low", "medium", "high"] if "budget_tokens" in kinds else None


def item(fact: dict) -> dict:
    seen = (fact.get("modalities") or {}).get("input")
    return model_item(fact["id"], fact.get("name"), efforts_of(fact), "image" in seen if seen else None)


def is_chat(fact: dict) -> bool:
    out = (fact.get("modalities") or {}).get("output")
    return not fact.get("type") and (not out or "text" in out) and not NOT_CHAT.search(fact.get("id", ""))


async def models(provider: str, refresh: bool = False) -> list[dict]:
    """A provider's chat models that are still offered, newest first."""
    facts = [f for f in (await load(refresh)).get(provider, {}).values() if is_chat(f) and f.get("status") != "deprecated"]
    return [item(f) for f in sorted(facts, key=lambda f: (f.get("release_date") or "", f["id"]), reverse=True)]


async def enrich(provider: str, items: list[dict]) -> list[dict]:
    """Add names and thinking levels to models a server listed, newest first, without those that cannot chat."""
    facts = (await load()).get(provider, {}) if provider else {}
    out = []
    for i, m in enumerate(items):
        # dated versions ("gpt-5-2025-08-07") and OpenRouter variants ("qwen/x:free") share the plain model's facts
        f = facts.get(m["id"]) or facts.get(re.sub(r"(-\d{4}-?\d{2}-?\d{2}|:[\w-]+)$", "", m["id"])) or {}
        if NOT_CHAT.search(m["id"]) or (f and not is_chat(f)):
            continue
        known = item(f) if f else {}
        label = m["label"] if m["label"] != m["id"] or f.get("id") != m["id"] else known.get("label", m["id"])
        out.append(((f.get("release_date") or ""), i, {**m, "label": label,
                    "efforts": m.get("efforts") if m.get("efforts") is not None else known.get("efforts"),
                    "vision": m.get("vision") if m.get("vision") is not None else known.get("vision")}))
    out.sort(key=lambda x: x[1])
    out.sort(key=lambda x: x[0], reverse=True)
    return [x[2] for x in out] or items


def known(provider: str, model: str) -> dict:
    """What is known about a model without going online, for a request about to be sent."""
    _from_disk()
    return (_data.get(provider) or {}).get(model) or {}
