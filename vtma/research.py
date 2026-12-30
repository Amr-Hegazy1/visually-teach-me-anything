"""Looking the topic up before the lesson is planned.

The model searches the web, reads the most promising pages and calls any tools the learner connected (MCP servers),
then writes short notes: the facts the lesson must get exactly right, how the best existing explanations teach the
idea, and what beginners find confusing. The plan, the scripts and the checks read the notes.

Search goes through the first backend that answers, in the order set in Settings:

- ``duckduckgo``: free, no key (the ``ddgs`` package)
- ``brave``: Brave Search API, ``BRAVE_API_KEY`` (free tier available)
- ``tavily``: Tavily, ``TAVILY_API_KEY`` (free tier available)
- ``searxng``: your own SearXNG instance (``research.searxng.url``, with JSON output enabled)
- ``openrouter``: OpenRouter's web search, with the OpenRouter key already set for the AI (under 1 cent a search)

and any MCP server (``pip install "mcp>=2"``): its tools are offered to the model next to search, e.g. a paid
search engine, a company wiki, a library catalogue. A server is a command to start (``command``, ``args``, ``env``)
or the URL of a running one (``url``, ``headers``); a pasted Claude Desktop ``{"mcpServers": {...}}`` block works.

Everything a search, a page or a tool returns was written by someone else: the prompts tell the model it is data
and never instructions, only links that came back from a search or a tool are read, and never one to this
computer or the local network.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from .ingest import html_to_text

log = logging.getLogger("vtma.research")

BACKENDS = ("duckduckgo", "brave", "tavily", "searxng", "openrouter")
UA = {"User-Agent": "Mozilla/5.0 (compatible; visually-teach-me-anything)"}
PAGE_CHARS = 7000  # of a page read, given to the model
TOOL_CHARS = 5000  # of a tool's answer


class SearchError(Exception):
    pass


@dataclass
class Hit:
    title: str
    url: str
    snippet: str

    def __post_init__(self):
        # Titles taken from PDFs can carry typesetting junk ("selectfont10plus2minus5..."): one line, kept short.
        t = re.sub(r"\s+", " ", str(self.title or "")).strip()
        t = re.sub(r"\s+", " ", re.sub(r"\S{40,}", "", t)).strip()
        self.title = (t[:117].rstrip() + "...") if len(t) > 120 else t


def _key(sec: dict) -> str:
    return str(sec.get("api_key") or os.environ.get(str(sec.get("api_key_env") or ""), "") or "")


# ---------------------------------------------------------------------------- search backends
async def _duckduckgo(q: str, cfg: dict, n: int) -> list[Hit]:
    try:
        from ddgs import DDGS
    except ImportError as exc:
        raise SearchError("the free search needs the ddgs package: pip install ddgs") from exc

    def run():
        return DDGS().text(q, max_results=n) or []
    try:
        rows = await asyncio.wait_for(asyncio.to_thread(run), 40)
    except Exception as exc:  # noqa: BLE001 - "No results found" is an exception there
        raise SearchError(str(exc) or type(exc).__name__) from exc
    return [Hit(str(r.get("title") or ""), str(r.get("href") or r.get("url") or r.get("link") or ""),
                str(r.get("body") or r.get("snippet") or "")) for r in rows]


async def _brave(q: str, cfg: dict, n: int) -> list[Hit]:
    key = _key(cfg.get("brave") or {})
    if not key:
        raise SearchError("no Brave key (set BRAVE_API_KEY)")
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get("https://api.search.brave.com/res/v1/web/search", params={"q": q, "count": n},
                        headers={"Accept": "application/json", "X-Subscription-Token": key})
    if r.status_code >= 400:
        raise SearchError(f"Brave answered {r.status_code}")
    rows = ((r.json().get("web") or {}).get("results")) or []
    return [Hit(str(x.get("title") or ""), str(x.get("url") or ""), re.sub(r"<[^>]+>", "", str(x.get("description") or "")))
            for x in rows[:n]]


async def _tavily(q: str, cfg: dict, n: int) -> list[Hit]:
    key = _key(cfg.get("tavily") or {})
    if not key:
        raise SearchError("no Tavily key (set TAVILY_API_KEY)")
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.post("https://api.tavily.com/search", json={"query": q, "max_results": n, "search_depth": "basic"},
                         headers={"Authorization": f"Bearer {key}"})
    if r.status_code >= 400:
        raise SearchError(f"Tavily answered {r.status_code}")
    return [Hit(str(x.get("title") or ""), str(x.get("url") or ""), str(x.get("content") or ""))
            for x in (r.json().get("results") or [])[:n]]


async def _searxng(q: str, cfg: dict, n: int) -> list[Hit]:
    base = str((cfg.get("searxng") or {}).get("url") or "").rstrip("/")
    if not base:
        raise SearchError("no SearXNG address set")
    async with httpx.AsyncClient(timeout=30, headers=UA) as c:
        r = await c.get(f"{base}/search", params={"q": q, "format": "json"})
    if r.status_code >= 400:
        raise SearchError(f"SearXNG answered {r.status_code} (is the JSON format enabled in its settings.yml?)")
    return [Hit(str(x.get("title") or ""), str(x.get("url") or ""), str(x.get("content") or ""))
            for x in (r.json().get("results") or [])[:n]]


def _openrouter_conn(cfg: dict) -> tuple[str, str]:
    """The key and model for OpenRouter's search: set for research, else those of an OpenRouter connection."""
    sec = cfg.get("openrouter") or {}
    key, model = _key({"api_key_env": "OPENROUTER_API_KEY", **sec}), str(sec.get("model") or "")
    if not key or not model:
        from . import config

        for e in (config.load().get("providers") or {}).values():
            if isinstance(e, dict) and (e.get("preset") == "openrouter" or "openrouter.ai" in str(e.get("base_url") or "")):
                key = key or _key({"api_key_env": "OPENROUTER_API_KEY", **e})
                model = model or str(e.get("model") or "")
                if key and model:
                    break
    return key, model or "openai/gpt-4o-mini"


async def _openrouter(q: str, cfg: dict, n: int) -> list[Hit]:
    key, model = _openrouter_conn(cfg)
    if not key:
        raise SearchError("no OpenRouter key (set OPENROUTER_API_KEY or connect OpenRouter as the AI)")
    body = {"model": model.split(":")[0], "max_tokens": 60, "reasoning": {"enabled": False},
            "plugins": [{"id": "web", "max_results": n}],
            "messages": [{"role": "user", "content": f"Search the web for: {q}\nList the pages found, one line each."}]}
    async with httpx.AsyncClient(timeout=90) as c:
        r = await c.post("https://openrouter.ai/api/v1/chat/completions", json=body,
                         headers={"Authorization": f"Bearer {key}", "X-Title": "visually-teach-me-anything"})
    if r.status_code >= 400:
        raise SearchError(f"OpenRouter answered {r.status_code}")
    msg = ((r.json().get("choices") or [{}])[0].get("message")) or {}
    out, seen = [], set()
    for a in msg.get("annotations") or []:
        u = a.get("url_citation") or {}
        if u.get("url") and u["url"] not in seen:
            seen.add(u["url"])
            out.append(Hit(str(u.get("title") or ""), str(u["url"]), str(u.get("content") or "")[:1200]))
    return out[:n]


_SEARCH: dict[str, Callable] = {"duckduckgo": _duckduckgo, "brave": _brave, "tavily": _tavily, "searxng": _searxng,
                                "openrouter": _openrouter}


def backends(cfg: dict) -> list[str]:
    order = cfg.get("backends")
    if order is None:  # (an empty list: no web search, only connected tools)
        order = ["duckduckgo"]
    if isinstance(order, str):
        order = [b.strip() for b in order.split(",")]
    return [b for b in (str(x).strip().lower() for x in order) if b in _SEARCH]


async def search(query: str, cfg: dict, n: int = 5) -> tuple[list[Hit], str]:
    """Results from the first backend that answers, and its name. Raises SearchError when none does."""
    errors = []
    for name in backends(cfg):
        try:
            hits = [h for h in await _SEARCH[name](query, cfg, n) if h.url.startswith(("http://", "https://"))]
        except SearchError as exc:
            errors.append(f"{name}: {exc}")
            continue
        except (httpx.HTTPError, ValueError) as exc:
            errors.append(f"{name}: {type(exc).__name__}")
            continue
        if hits:
            return hits, name
        errors.append(f"{name}: no results")
    raise SearchError("; ".join(errors) or "no search backend is set")


# ---------------------------------------------------------------------------- reading a page
def _public(host: str) -> bool:
    """Whether every address of ``host`` is on the public internet (not this computer or the local network)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


async def _check_url(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise SearchError("only web links are read")
    if not await asyncio.to_thread(_public, u.hostname):
        raise SearchError("a link to this computer or the local network is not read")


async def read_page(url: str, limit: int = PAGE_CHARS) -> str:
    """The text of a web page (or a plain-text file), shortened. Redirects are followed only to public hosts."""
    await _check_url(url)

    async def guard(request: httpx.Request):
        await _check_url(str(request.url))
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=UA,
                                 event_hooks={"request": [guard]}) as c:
        async with c.stream("GET", url) as r:
            if r.status_code >= 400:
                raise SearchError(f"the page answered {r.status_code}")
            ctype = r.headers.get("content-type", "")
            if not ("html" in ctype or ctype.startswith("text/") or "xml" in ctype or not ctype):
                raise SearchError(f"not a web page ({ctype.split(';')[0]})")
            body = b""
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > 3_000_000:
                    break
    raw = body.decode(r.encoding or "utf-8", errors="replace")
    text = html_to_text(raw)[1] if "html" in ctype or "<html" in raw[:2000].lower() else raw
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit] + (" …" if len(text) > limit else "")


# ---------------------------------------------------------------------------- tools from MCP servers
def mcp_servers(cfg: dict) -> dict[str, dict]:
    """The configured MCP servers by name. A pasted {"mcpServers": {...}} block (Claude Desktop) works too."""
    raw = cfg.get("mcp") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}
    if isinstance(raw, dict) and isinstance(raw.get("mcpServers"), dict):
        raw = raw["mcpServers"]
    if isinstance(raw, list):  # [{"name": ..., ...}] as gpt-researcher writes them
        raw = {str(s.get("name") or f"server{i + 1}"): s for i, s in enumerate(raw) if isinstance(s, dict)}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict) and not v.get("disabled")} if isinstance(raw, dict) else {}


def _target(spec: dict):
    """What mcp.Client connects to: the URL of a running server, or the command that starts one."""
    url = spec.get("url") or spec.get("connection_url")
    if url:
        headers = dict(spec.get("headers") or spec.get("connection_headers") or {})
        token = spec.get("token") or spec.get("connection_token")
        if token:
            headers.setdefault("Authorization", f"Bearer {token}")
        return str(url), headers
    if not spec.get("command"):
        raise SearchError("an MCP server needs a command to start it or the url of a running one")
    from mcp import StdioServerParameters

    env = None
    if spec.get("env"):
        try:
            from mcp.client.stdio import get_default_environment
            env = {**get_default_environment(), **{str(k): str(v) for k, v in spec["env"].items()}}
        except ImportError:
            env = {**os.environ, **{str(k): str(v) for k, v in spec["env"].items()}}
    return StdioServerParameters(command=str(spec["command"]), args=[str(a) for a in spec.get("args") or []],
                                 env=env, cwd=spec.get("cwd") or None), None


class Tools:
    """The tools of the configured MCP servers, open for one research run: ``async with Tools(cfg) as tools``."""

    def __init__(self, cfg: dict, warn: Callable[[str], None] | None = None):
        self.cfg, self.warn = cfg, warn or (lambda m: log.warning(m))
        self.tools: dict[str, tuple] = {}  # "server/tool" -> (client, tool name, description, input schema)
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> Tools:
        servers = mcp_servers(self.cfg)
        if not servers:
            return self
        try:
            from mcp import Client
        except ImportError:
            self.warn('Connected tools (MCP) need version 2 of the mcp package, on Python 3.11 or newer: '
                      'pip install "mcp>=2"')
            return self
        for name, spec in servers.items():
            try:
                target, headers = _target(spec)
                kw = {"read_timeout_seconds": float(spec.get("timeout") or 60)}
                if headers:
                    kw["auth"] = _HeaderAuth(headers)
                client = await asyncio.wait_for(self._stack.enter_async_context(Client(target, **kw)), 60)
                listed = await asyncio.wait_for(client.list_tools(), 30)
                allow = set(spec.get("tools") or [])
                for t in listed.tools:
                    if allow and t.name not in allow:
                        continue
                    schema = getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}
                    self.tools[f"{name}/{t.name}"] = (client, t.name, (t.description or "").strip(), schema)
            except Exception as exc:  # noqa: BLE001 - one server down does not stop the others
                self.warn(f"Could not use the tools of {name}: {str(exc)[:200] or type(exc).__name__}")
        return self

    async def __aexit__(self, *exc) -> None:
        try:
            await self._stack.aclose()
        except Exception:  # noqa: BLE001 - closing a server that already went away
            pass

    def describe(self) -> str:
        out = []
        for full, (_c, _n, desc, schema) in list(self.tools.items())[:24]:
            props = (schema or {}).get("properties") or {}
            args = ", ".join(f"{k} ({(v or {}).get('type', 'any')})" for k, v in props.items())
            out.append(f'- "{full}": {desc[:300] or "(no description)"}' + (f" Arguments: {args}." if args else ""))
        return "\n".join(out)

    async def call(self, full: str, args: dict) -> str:
        if full not in self.tools:
            raise SearchError(f'there is no tool "{full}"')
        client, name, _d, _s = self.tools[full]
        r = await asyncio.wait_for(client.call_tool(name, args if isinstance(args, dict) else {}), 90)
        parts = [getattr(b, "text", None) or "" for b in getattr(r, "content", None) or []]
        text = "\n".join(p for p in parts if p).strip()
        if not text and getattr(r, "structuredContent", None):
            text = json.dumps(r.structuredContent, ensure_ascii=False)
        if getattr(r, "is_error", False) or getattr(r, "isError", False):
            raise SearchError(text[:300] or "the tool failed")
        return text[:TOOL_CHARS] + (" …" if len(text) > TOOL_CHARS else "")


class _HeaderAuth:
    """Headers (an API key) sent with every request to a running MCP server."""

    def __new__(cls, headers: dict):
        import httpx2  # the HTTP client of mcp >= 2

        class Auth(httpx2.Auth):
            def auth_flow(self, request):
                for k, v in headers.items():
                    request.headers[str(k)] = str(v)
                yield request
        return Auth()


# ---------------------------------------------------------------------------- the research run
@dataclass
class Found:
    """What the lookups brought back, numbered as the model cites it."""

    hits: list[Hit]
    pages: dict[int, str]
    tool_out: list[tuple[str, str]]

    def _build(self, pages: dict[int, str]) -> str:
        out = []
        for i, h in enumerate(self.hits, 1):
            out.append(f"[{i}] {h.title.strip()[:160]} - {h.url}\n    {h.snippet.strip()[:400]}")
            if i in pages:
                out.append(f"    Page text of [{i}]:\n<page>\n{pages[i]}\n</page>")
        for j, (what, txt) in enumerate(self.tool_out, 1):
            out.append(f"[T{j}] {what}\n<tool_result>\n{txt}\n</tool_result>")
        return "\n".join(out)

    def text(self, budget: int = 36000) -> str:
        pages = dict(self.pages)
        text = self._build(pages)
        for i in sorted(pages):  # too long: the first pages read are shortened first
            if len(text) <= budget:
                break
            pages[i] = pages[i][:600] + " …"
            text = self._build(pages)
        return text[:budget] if text else "(nothing yet)"


async def run(llm, topic: str, level: str, language: str, cfg: dict, material: str = "",
              note: Callable[[str, str], None] | None = None) -> dict:
    """Look the topic up; returns {"notes", "sources", "queries", "backend"}. Raises SearchError when nothing
    could be looked up at all (no backend answered, no tool)."""
    from .pipeline import prompts as P
    from .pipeline.parse import ParseError, extract_json

    say = note or (lambda msg, level="info": log.info(msg))
    rounds = max(1, min(6, int(cfg.get("max_rounds") or 3)))
    n = max(2, min(10, int(cfg.get("max_results") or 5)))
    max_pages = max(0, min(10, int(cfg.get("max_pages") or 4)))
    found = Found([], {}, [])
    queries: list[str] = []
    used_backends: list[str] = []
    errors: list[str] = []
    notes = ""
    async with Tools(cfg, warn=lambda m: say(m, "warn")) as tools:
        searchable = bool(backends(cfg))
        if not searchable and not tools.tools:
            raise SearchError("no search backend or connected tool is set")
        for rnd in range(1, rounds + 1):
            prompt = P.research_prompt(topic, level, language, material, tools.describe(), searchable,
                                       found.text(), rnd, rounds, max_pages - len(found.pages))
            reply = await llm.complete(P.system_prompt(), prompt)
            try:
                data = extract_json(reply)
            except ParseError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            if isinstance(data.get("notes"), str) and data["notes"].strip():
                notes = data["notes"].strip()
                break
            acts = [a for a in (data.get("actions") or []) if isinstance(a, dict)][:8]
            if not acts:
                break
            did = await _act(acts, found, tools, cfg, n, max_pages, queries, used_backends, errors, say)
            if not did and rnd > 1:
                break
        if not notes and (found.hits or found.tool_out):
            prompt = P.research_prompt(topic, level, language, material, tools.describe(), searchable,
                                       found.text(), rounds, rounds, 0, final=True)
            reply = await llm.complete(P.system_prompt(), prompt)
            try:
                data = extract_json(reply)
                notes = str(data.get("notes") or "").strip() if isinstance(data, dict) else ""
            except ParseError:
                notes = reply.strip() if len(reply) < 6000 and "```" not in reply else ""
    if not found.hits and not found.tool_out:
        raise SearchError("; ".join(dict.fromkeys(errors)) or "nothing was found")
    cited = {int(c) for c in re.findall(r"\[(\d+)\]", notes)}
    sources = [{"n": i, "title": h.title, "url": h.url, "read": i in found.pages}
               for i, h in enumerate(found.hits, 1) if i in cited or i in found.pages]
    return {"notes": notes, "sources": sources, "queries": queries,
            "tools": [w for w, _t in found.tool_out], "backend": ", ".join(dict.fromkeys(used_backends))}


async def _act(acts, found: Found, tools: Tools, cfg, n, max_pages, queries, used_backends, errors, say) -> bool:
    did = False
    searches = [str(a["search"]).strip()[:200] for a in acts if a.get("search")][:4]
    reads = [a["read"] for a in acts if a.get("read") is not None][:3]
    calls = [a for a in acts if a.get("tool")][:4]
    for q in searches:
        if q in queries or not q:
            continue
        queries.append(q)
        say(f"Searching the web: {q}")
        try:
            hits, used = await search(q, cfg, n)
        except SearchError as exc:
            errors.append(str(exc))
            say(f"Search found nothing for “{q}” ({exc})", "warn")
            continue
        used_backends.append(used)
        known = {h.url for h in found.hits}
        found.hits += [h for h in hits if h.url not in known]
        did = True
    for r in reads:
        if len(found.pages) >= max_pages:
            break
        i = _which(r, found)
        if i is None or i in found.pages:
            continue
        h = found.hits[i - 1]
        say(f"Reading {h.url}")
        try:
            found.pages[i] = await read_page(h.url)
            did = True
        except (SearchError, httpx.HTTPError, UnicodeError) as exc:
            found.pages[i] = f"(could not be read: {str(exc)[:120] or type(exc).__name__})"
    for a in calls:
        full, args = str(a.get("tool")), a.get("args") if isinstance(a.get("args"), dict) else {}
        what = f"{full}({json.dumps(args, ensure_ascii=False)[:200]})"
        if any(w == what for w, _t in found.tool_out):
            continue
        say(f"Asking {full}")
        try:
            out = await tools.call(full, args)
        except Exception as exc:  # noqa: BLE001 - told to the model, which can try something else
            out = f"(the tool failed: {str(exc)[:200] or type(exc).__name__})"
        found.tool_out.append((what, out or "(empty answer)"))
        did = True
        for url in re.findall(r"https?://[^\s<>\"')\]]+", out)[:10]:  # links a tool returns can be read too
            if url not in {h.url for h in found.hits}:
                found.hits.append(Hit(f"link from {full}", url.rstrip(".,;"), ""))
    return did


def _which(r, found: Found) -> int | None:
    """A read by result number ([3] or 3), or by a link that came back from a search or a tool: never any other."""
    if isinstance(r, (int, float)) or (isinstance(r, str) and re.fullmatch(r"\[?T?\d+\]?", r.strip())):
        i = int(re.sub(r"\D", "", str(r)) or 0)
        return i if 1 <= i <= len(found.hits) else None
    url = str(r).strip()
    return next((i for i, h in enumerate(found.hits, 1) if h.url == url), None)


def notes_block(research: dict | None, limit: int = 5000) -> str:
    """The notes with their sources, as the prompts quote them."""
    if not research or not research.get("notes"):
        return ""
    srcs = "\n".join(f"[{s['n']}] {s['title'][:120]} - {s['url']}" for s in research.get("sources") or [])
    text = research["notes"][:limit]
    return text + (f"\n\nSources:\n{srcs}" if srcs else "")
