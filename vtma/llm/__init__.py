"""Build an LLM client from the user's configuration."""

from __future__ import annotations

import dataclasses

from .base import LLM, FallbackLLM, LLMError, Profile
from .presets import PRESETS

_cache: dict[str, LLM] = {}


def make_profile(name: str, entry: dict) -> Profile:
    preset_id = entry.get("preset") or "custom"
    preset = PRESETS.get(preset_id, {})
    merged = {**preset, **{k: v for k, v in entry.items() if v not in (None,)}}
    # Empty strings in the user entry should not wipe preset defaults for structural fields.
    for k in ("command", "base_url", "type", "output", "model"):
        if not entry.get(k) and preset.get(k):
            merged[k] = preset[k]
    fields = {f.name for f in dataclasses.fields(Profile)}
    kwargs = {k: v for k, v in merged.items() if k in fields}
    kwargs["name"] = name
    kwargs["preset"] = preset_id
    return Profile(**kwargs)


def build(profile: Profile) -> LLM:
    if profile.type in ("openai", "azure"):
        from .openai_compat import OpenAICompatLLM

        return OpenAICompatLLM(profile)
    if profile.type == "anthropic":
        from .anthropic import AnthropicLLM

        return AnthropicLLM(profile)
    if profile.type == "cli":
        from .cli_bridge import CLILLM

        return CLILLM(profile)
    if profile.type == "mock":
        from .mock import MockLLM

        return MockLLM(profile)
    raise LLMError(f"Unknown provider type '{profile.type}'")


def get_llm(cfg: dict, role: str = "write", override: str | None = None) -> LLM:
    providers = cfg.get("providers") or {}
    name = override or (cfg.get("roles") or {}).get(role) or cfg.get("active_provider") or next(iter(providers), "")
    if name not in providers:
        raise LLMError(f"AI connection '{name}' is not configured. Open Settings to add one.")
    chain = [_cached(name, providers[name])]
    for backup in cfg.get("fallbacks") or []:
        if backup != name and backup in providers:
            chain.append(_cached(backup, providers[backup]))
    return chain[0] if len(chain) == 1 else FallbackLLM(chain)


def _cached(name: str, entry: dict) -> LLM:
    # One client per connection and settings, so its queue of parallel requests is shared by every job.
    key = name + repr(sorted(entry.items(), key=lambda kv: kv[0]))
    if key not in _cache:
        _cache[key] = build(make_profile(name, entry))
    return _cache[key]


__all__ = ["LLM", "FallbackLLM", "LLMError", "Profile", "get_llm", "make_profile", "build", "PRESETS"]
