"""Common interface for every AI connection.

All calls in this project are single-turn: a system prompt, a user prompt and
optionally some images. That keeps the interface small enough that an HTTP
API, a local server and a command-line coding agent can all implement it.
"""

from __future__ import annotations

import asyncio
import random
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# Set by the caller (the studio sets it per lesson) to hear about retries, e.g. to show them in the Activity log.
on_retry: ContextVar[Callable[[str], None] | None] = ContextVar("vtma_llm_on_retry", default=None)
# Set by the caller (the studio sets it per lesson) to count what each model call used: tokens and, where the
# provider reports it, cost. Hidden reasoning is billed like the answer, so it is counted on its own.
on_usage: ContextVar[Callable[[dict], None] | None] = ContextVar("vtma_llm_on_usage", default=None)
# True around a call whose answer has to be worked out (a plan's arithmetic, a fact check): a connection whose
# reasoning is turned down for speed thinks at its model's default for it. A model that answers a check without
# thinking can get the arithmetic wrong and order a "fix" that breaks a correct number.
careful: ContextVar[bool] = ContextVar("vtma_llm_careful", default=False)
# True while a backup connection is waiting: give up sooner and let the backup answer.
_backup_waiting: ContextVar[bool] = ContextVar("vtma_llm_backup_waiting", default=False)


class LLMError(RuntimeError):
    """A provider failed in a way the user should hear about (bad key, missing CLI ...)."""


@dataclass
class Profile:
    name: str
    preset: str = "custom"
    type: str = "openai"  # openai | azure | anthropic | cli | mock
    label: str = ""
    base_url: str = ""
    api_key: str = ""
    api_key_env: str = ""
    model: str = ""
    headers: dict = field(default_factory=dict)
    # cli providers
    command: list = field(default_factory=list)
    stdin: bool = True
    output: str = "stdout"  # stdout | file | opencode-json
    extra_args: list = field(default_factory=list)
    # behaviour
    vision: bool = False
    timeout: float = 600
    max_tokens: int = 0  # 0 = provider default
    temperature: float | None = None
    # How long a thinking model (Qwen 3 and 4, DeepSeek R1, gpt-oss, o-series ...) thinks before it answers:
    # "" = the model's default, or off | on | minimal | low | medium | high | xhigh | max, as far as the model goes.
    reasoning: str = ""
    extra_body: dict = field(default_factory=dict)  # sent as is with every request, for server-specific options
    concurrency: int = 2
    # azure
    api_version: str = ""
    deployment: str = ""


@contextmanager
def careful_calls():
    """``with careful_calls(): await llm.complete(...)``: the calls inside think at the model's default."""
    token = careful.set(True)
    try:
        yield
    finally:
        careful.reset(token)


def record_usage(profile: Profile, tokens_in: int, tokens_out: int, reasoning: int = 0,
                 cost: float | None = None) -> None:
    """Pass one call's usage to whoever is counting (see ``on_usage``); never lets counting break a call."""
    sink = on_usage.get()
    if sink is None:
        return
    try:
        sink({"model": profile.model or profile.name, "in": int(tokens_in or 0), "out": int(tokens_out or 0),
              "reasoning": int(reasoning or 0), "cost": float(cost) if cost is not None else None})
    except Exception:  # noqa: BLE001 - counting is a nicety
        pass


def model_item(model_id, label=None, efforts: list[str] | None = None, vision: bool | None = None) -> dict:
    """One line of a model picker. ``efforts``: the thinking levels it accepts, [] for none, None when not known."""
    model_id = str(model_id or "")
    return {"id": model_id, "label": str(label or model_id), "efforts": efforts, "vision": vision}


class LLM:
    models_note = ""  # a remark about the last list_models(), for the user

    def __init__(self, profile: Profile):
        self.profile = profile
        self._sem = asyncio.Semaphore(max(1, int(profile.concurrency or 1)))

    @property
    def supports_vision(self) -> bool:
        return bool(self.profile.vision)

    def describe(self) -> str:
        p = self.profile
        return f"{p.label or p.preset} · {p.model or 'default model'}"

    async def complete(self, system: str, user: str, images: list[Path] | None = None,
                       max_tokens: int | None = None, urgent: bool = False) -> str:
        """One request. ``urgent`` skips the queue (used for learner questions while a lesson is being made)."""
        images = [Path(i) for i in (images or []) if Path(i).exists()] if self.supports_vision else []
        if urgent:
            return await self._retry(lambda: self._answer(system, user, images, max_tokens))
        async with self._sem:
            return await self._retry(lambda: self._answer(system, user, images, max_tokens))

    async def _answer(self, system, user, images, max_tokens) -> str:
        text = strip_reasoning(await self._complete(system, user, images, max_tokens))
        if not text.strip():
            raise RetryableError("The model only wrote its reasoning, with no answer after it")
        return text

    async def _complete(self, system: str, user: str, images: list[Path], max_tokens: int | None) -> str:
        raise NotImplementedError

    async def _retry(self, fn, attempts: int = 4):
        """Retry passing failures (rate limits, network, empty replies). A model that runs out of time is
        given one more try only: four slow tries would keep a learner waiting for an hour."""
        delay, timeouts = 2.0, 0
        max_timeouts = 2
        if _backup_waiting.get():
            attempts, max_timeouts = min(attempts, 2), 1
        for i in range(attempts):
            try:
                return await fn()
            except RetryableError as exc:
                timeouts += bool(exc.timeout)
                if i == attempts - 1 or timeouts >= max_timeouts:
                    hint = (" The model is too slow for this: choose a faster model, or raise this connection's "
                            "timeout in Settings > AI.") if exc.timeout else ""
                    raise LLMError(f"{exc}{hint}") from exc
                notify = on_retry.get()
                if notify:
                    try:
                        notify(f"{self.describe()}: {exc}. Trying again ({i + 2} of {attempts if not exc.timeout else 2}).")
                    except Exception:  # noqa: BLE001 - a log line must never break a request
                        pass
                await asyncio.sleep(exc.wait or delay * (1 + random.random()))
                delay *= 2

    async def list_models(self) -> list[dict]:
        """The models this connection offers (see model_item); empty when it cannot say."""
        return []

    async def accepts_images(self) -> bool | None:
        """Whether the chosen model reads images, as its server says; None when the server does not say."""
        return None


def strip_reasoning(text: str) -> str:
    """Reasoning models served locally (llama.cpp, vLLM, LM Studio, some Ollama builds) often return their thinking
    inside the answer as <think>...</think>, or with only the closing tag when the chat template opened it. That
    text must never reach the code or the storyboard: keep what follows it."""
    if not text:
        return text
    head = text.lstrip()
    for tag in ("think", "thinking", "reasoning"):
        close = f"</{tag}>"
        if head.startswith(f"<{tag}>"):
            end = head.find(close)
            return head[end + len(close):].lstrip() if end >= 0 else ""  # cut off while still thinking
        end = text.find(close)
        if end >= 0 and f"<{tag}>" not in text[:end]:
            return text[end + len(close):].lstrip()
    return text


class FallbackLLM(LLM):
    """Several connections in order: when one fails (too slow, empty answer, rate limit, signed out), the
    next one answers the same request. Each keeps its own queue of parallel requests."""

    def __init__(self, chain: list[LLM]):
        self.chain = list(chain)
        self.profile = self.chain[0].profile

    @property
    def supports_vision(self) -> bool:
        return any(c.supports_vision for c in self.chain)

    def describe(self) -> str:
        return " → ".join(c.describe() for c in self.chain)

    async def complete(self, system: str, user: str, images: list[Path] | None = None,
                       max_tokens: int | None = None, urgent: bool = False) -> str:
        errors = []
        for i, llm in enumerate(self.chain):
            last = i == len(self.chain) - 1
            token = _backup_waiting.set(not last)
            try:
                return await llm.complete(system, user, images=images, max_tokens=max_tokens, urgent=urgent)
            except LLMError as exc:
                errors.append(f"{llm.describe()}: {exc}")
                if last:
                    raise LLMError(" | ".join(errors)) from exc
                notify = on_retry.get()
                if notify:
                    try:
                        notify(f"{llm.describe()} failed ({str(exc)[:160]}). Switching to {self.chain[i + 1].describe()}.")
                    except Exception:  # noqa: BLE001 - a log line must never break a request
                        pass
            finally:
                _backup_waiting.reset(token)
        raise LLMError("No AI connection is configured.")

    async def list_models(self) -> list[dict]:
        return await self.chain[0].list_models()


class RetryableError(Exception):
    def __init__(self, msg: str, wait: float | None = None, timeout: bool = False):
        super().__init__(msg)
        self.wait = wait
        self.timeout = timeout
