"""OpenAI chat-completions protocol (also Azure, Ollama, OpenRouter, Groq, vLLM, ...)."""

from __future__ import annotations

import base64
import mimetypes
import os
import re
from pathlib import Path

import httpx

from . import catalog
from .base import LLM, LLMError, RetryableError, careful, model_item, record_usage
from .presets import PRESETS


def _key(profile) -> str:
    return profile.api_key or (os.environ.get(profile.api_key_env, "") if profile.api_key_env else "")


def image_part(path: Path) -> dict:
    mime = mimetypes.guess_type(str(path))[0] or "image/png"
    data = base64.b64encode(Path(path).read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def _extract_text(data: dict) -> str:
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise LLMError(f"Unexpected response: {str(data)[:400]}")
    content = msg.get("content")
    if isinstance(content, list):  # some servers return content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    if not content:
        reason = data["choices"][0].get("finish_reason")
        if reason == "length":
            # A reasoning model spent its whole output budget thinking; asking again would end the same way.
            raise LLMError("The model used its whole answer budget on reasoning and wrote nothing. Raise this "
                           "connection's max tokens (or the server's context size), or pick a model that thinks less.")
        raise RetryableError(f"Empty reply from model (finish_reason={reason})")
    return content


def reasoning_fields(p) -> dict:
    """The request fields that set how long a thinking model thinks, in the form its server reads. Hidden reasoning
    is billed and waited for like the answer, and a model that thinks at length on every small step of a build
    can cost several times what its answers do."""
    r = (p.reasoning or "").strip().lower()
    if not r or (careful.get() and r in ("off", "low")):  # a check works numbers through: the model's own default
        return {}
    url = p.base_url
    if "openrouter.ai" in url:
        return {"reasoning": {"enabled": r == "on"} if r in ("off", "on") else {"effort": r}}
    if "api.openai.com" in url or p.type == "azure":
        if r == "on":
            return {}
        if r == "off":  # newer models can stop thinking; "low" is the least the others accept
            r = "none" if "off" in (catalog.efforts_of(catalog.known("openai", p.model)) or []) else "low"
        return {"reasoning_effort": r}
    if "dashscope" in url and r in ("off", "on"):
        return {"enable_thinking": r == "on"}
    if any(h in url for h in ("api.deepseek.com", "api.z.ai", "api.moonshot")):
        switch = {"thinking": {"type": "disabled" if r == "off" else "enabled"}}
        return switch if r in ("off", "on") else {**switch, "reasoning_effort": r}
    hosted = PRESETS.get(p.preset, {}).get("group") == "API key"
    if hosted or p.preset == "ollama" or ":11434" in url:
        return {} if r == "on" else {"reasoning_effort": "none" if r == "off" else r}
    # Local servers (vLLM, SGLang, llama.cpp, LM Studio): Qwen-style chat templates read enable_thinking.
    if r in ("off", "on"):
        return {"chat_template_kwargs": {"enable_thinking": r == "on"}}
    return {"reasoning_effort": r}


def _record(p, data: dict) -> None:
    u = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(u, dict):
        return
    details = u.get("completion_tokens_details") or {}
    record_usage(p, u.get("prompt_tokens", 0), u.get("completion_tokens", 0),
                 details.get("reasoning_tokens", 0) if isinstance(details, dict) else 0, u.get("cost"))


THINKING_REFUSED = re.compile(r"reason|think|effort|chat_template|unrecogni[sz]ed|unknown (field|param)|extra (field|input)", re.I)


class OpenAICompatLLM(LLM):
    def __init__(self, profile):
        super().__init__(profile)
        self._refused: set[str] = set()

    def _url(self, suffix: str) -> str:
        p = self.profile
        base = p.base_url.rstrip("/")
        if p.type == "azure":
            dep = p.deployment or p.model
            return f"{base}/openai/deployments/{dep}/{suffix}?api-version={p.api_version or '2024-10-21'}"
        return f"{base}/{suffix}"

    def _headers(self) -> dict:
        p = self.profile
        h = {"Content-Type": "application/json", **(p.headers or {})}
        key = _key(p)
        if p.type == "azure":
            if key:
                h["api-key"] = key
        elif key:
            h["Authorization"] = f"Bearer {key}"
        return h

    async def _complete(self, system, user, images, max_tokens):
        p = self.profile
        if not p.model and p.type != "azure":
            raise LLMError(f"No model chosen for '{p.name}'. Pick one in Settings > AI.")
        content = user if not images else [{"type": "text", "text": user}] + [image_part(i) for i in images]
        body: dict = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        if p.type != "azure":
            body["model"] = p.model
        mt = max_tokens or p.max_tokens
        if mt:
            # OpenAI's reasoning models only accept max_completion_tokens; most others accept max_tokens.
            body["max_completion_tokens" if "api.openai.com" in p.base_url else "max_tokens"] = mt
        if p.temperature is not None:
            body["temperature"] = p.temperature
        thinking = {k: v for k, v in reasoning_fields(p).items() if k not in self._refused}
        body.update(thinking)
        body.update(p.extra_body or {})
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(p.timeout, connect=20)) as client:
                r = await client.post(self._url("chat/completions"), json=body, headers=self._headers())
                if r.status_code in (400, 422) and thinking and THINKING_REFUSED.search(r.text):
                    # This model or server does not know the setting. An answer without it beats no answer.
                    self._refused |= set(thinking)
                    body = {k: v for k, v in body.items() if k not in thinking}
                    r = await client.post(self._url("chat/completions"), json=body, headers=self._headers())
        except httpx.ReadTimeout as exc:
            raise RetryableError(f"{p.base_url} did not answer within {p.timeout:.0f}s", timeout=True) from exc
        except httpx.TransportError as exc:  # connection refused, dropped or reset mid-reply
            if "localhost" in p.base_url or "127.0.0.1" in p.base_url:
                raise LLMError(f"Could not reach {p.base_url}. Is the local server running? ({exc})")
            raise RetryableError(f"Network error talking to {p.base_url}: {exc}")
        if r.status_code in (408, 409, 425, 429) or r.status_code >= 500:
            wait = None
            try:
                wait = float(r.headers.get("retry-after", ""))
            except ValueError:
                pass
            raise RetryableError(f"{r.status_code} from {p.base_url}: {r.text[:300]}", wait)
        if r.status_code >= 400:
            hint = " Check the API key." if r.status_code in (401, 403) else ""
            raise LLMError(f"{r.status_code} from {p.base_url}: {r.text[:500]}{hint}")
        data = r.json()
        _record(p, data)
        return _extract_text(data)

    async def accepts_images(self) -> bool | None:
        """OpenRouter lists the inputs of every model ("text", "image", ...) and Ollama the capabilities of each
        pulled model ("vision"); other servers do not say, and the setting is left as it is."""
        p = self.profile
        if not p.model or p.type == "azure":
            return None
        want = p.model.split(":")[0] if "openrouter.ai" in p.base_url else p.model  # "qwen/x:nitro" is model "qwen/x"
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                if "openrouter.ai" in p.base_url:
                    r = await client.get(self._url("models"), headers=self._headers())
                    for m in (r.json().get("data") or []) if r.status_code < 400 else []:
                        if want in (m.get("id"), m.get("canonical_slug")):
                            return "image" in ((m.get("architecture") or {}).get("input_modalities") or [])
                    return None
                if p.preset == "ollama" or ":11434" in p.base_url:
                    root = p.base_url.rstrip("/").removesuffix("/v1")
                    r = await client.post(f"{root}/api/show", json={"model": p.model})
                    caps = r.json().get("capabilities") if r.status_code < 400 else None
                    return "vision" in caps if isinstance(caps, list) else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return None

    async def list_models(self) -> list[dict]:
        p = self.profile
        if p.type == "azure":
            return [model_item(p.deployment)] if p.deployment else []
        async with httpx.AsyncClient(timeout=30) as client:
            # GitHub Models keeps its list outside the address that answers requests
            url = "https://models.github.ai/catalog/models" if "models.github.ai" in p.base_url else self._url("models")
            r = await client.get(url, headers=self._headers())
        if r.status_code >= 400:
            raise LLMError(f"{r.status_code}: {r.text[:300]}")
        data = r.json()
        items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
        ids = []
        for it in items or []:
            if isinstance(it, dict):
                ids.append(it.get("id") or it.get("name") or "")
            else:
                ids.append(str(it))
        # Google writes models/gemini-...; requests take the name without it
        thinks = {it["id"]: "reasoning" in it["supported_parameters"] for it in items or []
                  if isinstance(it, dict) and it.get("id") and isinstance(it.get("supported_parameters"), list)}
        listed = [model_item(x, efforts=[] if thinks.get(x) is False else None)
                  for x in sorted({i.removeprefix("models/") for i in ids if i})]
        return await catalog.enrich(PRESETS.get(p.preset, {}).get("catalog", ""), listed)
