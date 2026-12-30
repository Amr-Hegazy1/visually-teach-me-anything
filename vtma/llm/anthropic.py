"""Anthropic Messages API (native, so PDFs/images and long outputs work well)."""

from __future__ import annotations

import base64
import mimetypes
import re
from pathlib import Path

import httpx

from . import catalog
from .base import LLM, LLMError, RetryableError, careful, model_item, record_usage
from .openai_compat import _key


def thinking_fields(p, max_tokens: int) -> dict:
    """Claude 4.6 and later take an effort level and decide themselves when to think; older ones take a budget."""
    r = (p.reasoning or "").strip().lower()
    if not r or (careful.get() and r in ("off", "low")):
        return {}
    levels = catalog.efforts_of(catalog.known("anthropic", p.model))
    if r == "off":
        return {"thinking": {"type": "disabled"}} if levels and "off" in levels else {}
    if r == "on":
        return {"thinking": {"type": "enabled", "budget_tokens": min(8000, max_tokens // 2)}} if max_tokens >= 2048 else {}
    if levels is not None and r not in levels:
        return {}
    effort = {"output_config": {"effort": r}}
    return effort if "opus-4-5" in p.model else {"thinking": {"type": "adaptive"}, **effort}


class AnthropicLLM(LLM):
    async def _complete(self, system, user, images, max_tokens):
        p = self.profile
        key = _key(p)
        if not key:
            raise LLMError(f"No API key for '{p.name}'. Set {p.api_key_env or 'api_key'}.")
        content: list = []
        for img in images:
            mime = mimetypes.guess_type(str(img))[0] or "image/png"
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                         "data": base64.b64encode(Path(img).read_bytes()).decode()}})
        content.append({"type": "text", "text": user})
        body = {"model": p.model, "max_tokens": max_tokens or p.max_tokens or 32000, "system": system,
                "messages": [{"role": "user", "content": content}]}
        if p.temperature is not None:
            body["temperature"] = p.temperature
        thinking = thinking_fields(p, body["max_tokens"])
        body.update(thinking)
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json",
                   **(p.headers or {})}
        url = (p.base_url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(p.timeout, connect=20)) as client:
                r = await client.post(url, json=body, headers=headers)
                if r.status_code == 400 and thinking and re.search(r"thinking|effort|output_config", r.text):
                    # not a level this model takes: an answer without it beats no answer
                    r = await client.post(url, json={k: v for k, v in body.items() if k not in thinking}, headers=headers)
        except httpx.ReadTimeout as exc:
            raise RetryableError(f"{url} did not answer within {p.timeout:.0f}s", timeout=True) from exc
        except httpx.TransportError as exc:  # connection refused, dropped or reset mid-reply
            raise RetryableError(f"Network error: {exc}")
        if r.status_code in (429, 529) or r.status_code >= 500:
            raise RetryableError(f"{r.status_code}: {r.text[:300]}")
        if r.status_code >= 400:
            raise LLMError(f"{r.status_code}: {r.text[:500]}")
        data = r.json()
        u = data.get("usage") or {}
        record_usage(p, u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                     + u.get("cache_creation_input_tokens", 0), u.get("output_tokens", 0))
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if not text:
            raise RetryableError(f"Empty reply (stop_reason={data.get('stop_reason')})")
        return text

    async def list_models(self) -> list[dict]:
        p = self.profile
        key = _key(p)
        url = (p.base_url or "https://api.anthropic.com").rstrip("/") + "/v1/models?limit=100"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(url, headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        if r.status_code >= 400:
            raise LLMError(f"{r.status_code}: {r.text[:300]}")
        return await catalog.enrich("anthropic", [model_item(m["id"], m.get("display_name")) for m in r.json().get("data", [])])
