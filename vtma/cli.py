"""Command line: ``vtma serve`` starts the app; other commands script the same pipeline."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import shutil
import sys
import time
import webbrowser
from pathlib import Path

from . import __version__, config


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "asyncio", "PIL", "matplotlib", "primp", "ddgs", "mcp", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# ---------------------------------------------------------------------------- serve
def cmd_serve(a) -> None:
    import uvicorn

    from .server import app

    config.load_dotenv()
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: listening on {a.host}. Anyone who can reach this address can use your AI connection "
              "and run lessons. Only do this on a network you trust.", file=sys.stderr)
        app.state.allowed_hosts |= {a.host.lower()} | set(h.lower() for h in a.allow_host) | ({"*"} if a.host == "0.0.0.0" and a.allow_any_host else set())
    url = f"http://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0', '::') else a.host}:{a.port}/"
    print(f"\n  visually teach me anything {__version__}\n  open {url}\n  data folder: {config.home()}\n")
    if not a.no_browser:
        import threading

        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


# ---------------------------------------------------------------------------- make
async def _make(a) -> int:
    from .export import run_export
    from .pipeline.lesson import Studio

    studio = Studio()
    opts = {"engine": a.engine, "minutes": "full" if a.minutes == "full" else float(a.minutes) if a.minutes else None,
            "level": a.level, "language": a.language, "provider": a.provider}
    if getattr(a, "research", None):
        opts["research"] = a.research == "on"
    if a.voice:
        opts["voice"] = {"reference": a.voice}
    files = [Path(f) for f in a.file]
    for f in files:
        if not f.exists():
            print(f"File not found: {f}", file=sys.stderr)
            return 2
    lesson = studio.create(a.topic or "", opts, files, a.url)
    lid = lesson["id"]
    print(f"Lesson {lid} -> {studio.dir(lid)}")
    studio.start(lid)
    seen = 0
    try:
        while True:
            await asyncio.sleep(1)
            L = studio.get(lid)
            for e in L["log"][seen:]:
                print(f"  {e['msg']}")
            seen = len(L["log"])
            # finished, and no layout fix still running in the background
            if L["status"] in ("ready", "partial", "failed", "stopped") and not studio.side_tasks:
                break
        L = studio.get(lid)
        if L["status"] == "failed":
            print(f"\nFailed: {L.get('error')}", file=sys.stderr)
            return 1
        print(f"\n{L['title']}: {sum(1 for s in L['segments'] if s['state'] == 'ready')}/{len(L['segments'])} parts ready")
        if not a.no_export:
            print("Exporting MP4…")
            await run_export(studio, lid, include_asides=False, high=not a.preview, resolution=a.resolution)
            ex = studio.get(lid).get("export") or {}
            if ex.get("state") == "ready":
                out = studio.dir(lid) / ex["file"]
                print(f"Video: {out}\nCaptions: {studio.dir(lid) / ex['captions']}")
                if a.out:
                    shutil.copy(out, a.out)
                    print(f"Copied to {a.out}")
            else:
                print(f"Export failed: {ex.get('error')}", file=sys.stderr)
                return 1
        print(f"Watch and ask questions: vtma serve, then open the Library ({lid})")
        return 0
    finally:
        await studio.shutdown()


def cmd_make(a) -> None:
    config.load_dotenv()
    if not a.verbose:
        logging.getLogger("vtma").setLevel(logging.WARNING)  # progress is printed by _make itself
    sys.exit(asyncio.run(_make(a)))


async def _export(a) -> int:
    from .export import run_export
    from .pipeline.lesson import Studio

    studio = Studio()
    try:
        studio.get(a.lesson)
    except KeyError:
        print("No such lesson. See: vtma list", file=sys.stderr)
        return 2
    try:
        await run_export(studio, a.lesson, include_asides=not a.no_questions, high=not a.preview, resolution=a.resolution)
        ex = studio.get(a.lesson).get("export") or {}
        if ex.get("state") != "ready":
            print(f"Export failed: {ex.get('error')}", file=sys.stderr)
            return 1
        print(studio.dir(a.lesson) / ex["file"])
        return 0
    finally:
        await studio.shutdown()


def cmd_export(a) -> None:
    sys.exit(asyncio.run(_export(a)))


def cmd_list(a) -> None:
    from .pipeline.lesson import Studio

    for item in Studio().list():
        print(f"{item['id']}  {item['status']:<8} {item['ready']}/{item['segments']} parts  {item['title'][:70]}")


# ---------------------------------------------------------------------------- doctor & providers
def cmd_doctor(a) -> None:
    from .doctor import run_checks

    config.load_dotenv()

    async def go():
        checks = await run_checks(deep=True)
        from .engines.canvas_engine import get_renderer

        await get_renderer().close()
        return checks

    bad = 0
    for c in asyncio.run(go()):
        mark = "OK " if c["ok"] else ("-- " if c.get("optional") else "XX ")
        print(f"{mark} {c['name']:<28} {c['detail']}")
        if not c["ok"] and c.get("fix"):
            print(f"    fix: {c['fix']}")
        bad += (not c["ok"] and not c.get("optional"))
    sys.exit(1 if bad else 0)


def cmd_search(a) -> None:
    from . import research

    config.load_dotenv()
    rc = config.load().get("research") or {}

    async def go() -> int:
        try:
            hits, used = await research.search(a.query, rc, int(rc.get("max_results") or 5))
        except research.SearchError as exc:
            print(f"No search backend answered: {exc}", file=sys.stderr)
            return 1
        print(f"Results from {used}:")
        for i, h in enumerate(hits, 1):
            print(f"[{i}] {h.title}\n    {h.url}\n    {h.snippet[:200]}")
        if a.read and hits:
            try:
                print("\n" + (await research.read_page(hits[0].url, 1500)))
            except Exception as exc:  # noqa: BLE001
                print(f"Could not read {hits[0].url}: {exc}", file=sys.stderr)
        async with research.Tools(rc, warn=lambda m: print(m, file=sys.stderr)) as tools:
            if tools.tools:
                print("\nConnected tools the model can use:\n" + tools.describe())
        return 0
    sys.exit(asyncio.run(go()))


def cmd_providers(a) -> None:
    from .doctor import cli_found
    from .llm.presets import PRESETS

    cfg = config.load()
    print("Configured connections:")
    for name, e in (cfg.get("providers") or {}).items():
        star = "*" if name == cfg.get("active_provider") else " "
        print(f" {star} {name:<14} preset={e.get('preset')} model={e.get('model') or '(default)'}")
    print("\nAvailable presets (vtma use <preset> [--model M]):")
    group = None
    for pid, p in PRESETS.items():
        if p.get("group") != group:
            group = p.get("group")
            print(f"\n  {group}")
        extra = ""
        if p.get("type") == "cli":
            extra = "  [installed]" if cli_found(pid) else "  [not installed]"
        print(f"    {pid:<14} {p.get('label', '')}{extra}")


def cmd_use(a) -> None:
    from .llm.presets import PRESETS

    if a.preset not in PRESETS:
        print(f"Unknown preset '{a.preset}'. See: vtma providers", file=sys.stderr)
        sys.exit(2)
    cfg = config.load()
    name = a.name or a.preset
    entry = {"preset": a.preset, "model": a.model or ""}
    if a.base_url:
        entry["base_url"] = a.base_url
    if a.key_env:
        entry["api_key_env"] = a.key_env
    if a.key:
        entry["api_key"] = a.key
    if a.reasoning:
        entry["reasoning"] = a.reasoning
    vision = getattr(a, "vision", "auto")
    if vision in ("on", "off"):
        entry["vision"] = vision == "on"
    elif entry["model"]:
        from .llm import build, make_profile

        config.load_dotenv()
        try:
            seen = asyncio.run(build(make_profile(name, entry)).accepts_images())
        except Exception:  # noqa: BLE001 - only a convenience
            seen = None
        if seen is not None:
            entry["vision"] = seen
            print("The model can see images: it will look at the frames it draws." if seen else
                  "The model cannot see images: it works from measured layout problems only.")
    cfg.setdefault("providers", {})[name] = entry
    cfg["active_provider"] = name
    config.save(cfg)
    print(f"Active AI connection: {name} ({PRESETS[a.preset]['label']})")
    p = PRESETS[a.preset]
    if p.get("type") == "cli":
        print(f"Make sure it is installed ({p.get('install')}) and signed in ({p.get('login')}). Then: vtma test")
    else:
        print("Then: vtma test")


def cmd_test(a) -> None:
    from .llm import get_llm

    config.load_dotenv()
    cfg = config.load()

    async def go():
        llm = get_llm(cfg, "write", override=a.name)
        print(f"Testing {llm.describe()} …")
        t0 = time.time()
        reply = await llm.complete("You are a test endpoint.", "TASK: ping\nReply with exactly the word: READY")
        return reply, time.time() - t0

    try:
        reply, dt = asyncio.run(go())
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"Reply ({dt:.1f}s): {reply.strip()[:300]}")
    print("OK" if "READY" in reply.upper() else "Got a reply, but not the expected one.")


# ---------------------------------------------------------------------------- voices
def cmd_voice(a) -> None:
    from . import voices
    from .tts import WORKER_PACKAGES, setup_worker

    cfg = config.load()
    if a.voice_cmd == "setup":
        if a.backend not in WORKER_PACKAGES:
            print(f"Choose one of: {', '.join(WORKER_PACKAGES)}", file=sys.stderr)
            sys.exit(2)
        asyncio.run(setup_worker(a.backend))
        cfg["tts"]["backend"] = a.backend
        config.save(cfg)
        print(f"Voice backend set to {a.backend}.")
    elif a.voice_cmd == "add":
        if not a.i_have_consent:
            print("Add --i-have-consent to confirm this is your voice or you have the speaker's permission.", file=sys.stderr)
            sys.exit(2)
        meta = voices.add_voice(Path(a.file), a.name, a.transcript or "", consent=True, cfg=cfg)
        cfg["tts"]["reference"] = meta["id"]
        config.save(cfg)
        print(f"Added and selected voice {meta['id']} ({meta['duration']}s).")
    elif a.voice_cmd == "list":
        for v in voices.list_voices():
            star = "*" if v["id"] == cfg["tts"].get("reference") else " "
            print(f" {star} {v['id']:<24} {v['name']}  {v['duration']}s")
        print(f"\nBackend: {cfg['tts'].get('backend')}")
    elif a.voice_cmd == "use":
        if a.voice_id != "none" and not voices.get_voice(a.voice_id):
            print("No such voice. See: vtma voice list", file=sys.stderr)
            sys.exit(2)
        cfg["tts"]["reference"] = "" if a.voice_id == "none" else a.voice_id
        if a.backend:
            cfg["tts"]["backend"] = a.backend
        config.save(cfg)
        print("Saved.")


# ---------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="vtma", description="visually teach me anything: animated lessons you can interrupt with questions.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="start the web app (default)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=int(os.environ.get("VTMA_PORT", 8765)))
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--allow-host", action="append", default=[], help="extra Host header to accept (with --host)")
    s.add_argument("--allow-any-host", action="store_true", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_serve)

    m = sub.add_parser("make", help="make a lesson from the terminal and export it as MP4")
    m.add_argument("topic", nargs="?", default="")
    m.add_argument("-f", "--file", action="append", default=[], help="attachment (pdf, pptx, docx, txt, image, audio…)")
    m.add_argument("-u", "--url", action="append", default=[], help="link to a web page or PDF")
    m.add_argument("--engine", choices=["auto", "manim", "canvas"], default=None)
    m.add_argument("--minutes", default=None, help="target length, or 'full' to cover all attachments")
    m.add_argument("--level", default=None)
    m.add_argument("--language", default=None)
    m.add_argument("--provider", default=None, help="name of a configured AI connection")
    m.add_argument("--voice", default=None, help="reference voice id (see vtma voice list)")
    m.add_argument("--research", choices=["on", "off"], default=None,
                   help="look the topic up on the web before planning (default: Settings; auto = only with no attachments)")
    m.add_argument("--no-export", action="store_true")
    m.add_argument("--preview", action="store_true", help="export at preview quality (faster)")
    m.add_argument("--resolution", choices=["720p", "1080p"], default="1080p")
    m.add_argument("-o", "--out", default=None, help="copy the MP4 here")
    m.set_defaults(fn=cmd_make)

    r = sub.add_parser("search", help="try the web search used to look topics up (vtma search \"gradient descent\")")
    r.add_argument("query")
    r.add_argument("--read", action="store_true", help="also read the first result")
    r.set_defaults(fn=cmd_search)

    e = sub.add_parser("export", help="export a lesson as MP4 (+ SRT)")
    e.add_argument("lesson")
    e.add_argument("--no-questions", action="store_true", help="leave out the answered questions")
    e.add_argument("--preview", action="store_true")
    e.add_argument("--resolution", choices=["720p", "1080p"], default="1080p")
    e.set_defaults(fn=cmd_export)

    sub.add_parser("list", help="list lessons").set_defaults(fn=cmd_list)
    sub.add_parser("doctor", help="check the installation").set_defaults(fn=cmd_doctor)
    sub.add_parser("providers", help="list AI connection presets").set_defaults(fn=cmd_providers)

    u = sub.add_parser("use", help="set the active AI connection, e.g. `vtma use codex`")
    u.add_argument("preset")
    u.add_argument("--model", default="")
    u.add_argument("--name", default="")
    u.add_argument("--base-url", default="")
    u.add_argument("--key-env", default="", help="environment variable holding the API key")
    u.add_argument("--key", default="", help="API key (stored in data/config.json; prefer --key-env)")
    u.add_argument("--reasoning", default="", choices=["", "off", "on", "minimal", "low", "medium", "high", "xhigh", "max"],
                   help="how long a thinking model (Qwen 3/4, DeepSeek R1, gpt-oss) thinks; checks always think")
    u.add_argument("--vision", default="auto", choices=["auto", "on", "off"],
                   help="whether the model sees images (its own frames, the paused frame); auto asks OpenRouter or Ollama")
    u.set_defaults(fn=cmd_use)

    t = sub.add_parser("test", help="send a tiny request to the active (or named) AI connection")
    t.add_argument("name", nargs="?", default=None)
    t.set_defaults(fn=cmd_test)

    v = sub.add_parser("voice", help="voice models and reference voices")
    vs = v.add_subparsers(dest="voice_cmd", required=True)
    x = vs.add_parser("setup", help="install a local voice model: chatterbox, kokoro, f5, qwen3")
    x.add_argument("backend")
    x = vs.add_parser("add", help="add a reference voice from an audio file")
    x.add_argument("file")
    x.add_argument("--name", default="My voice")
    x.add_argument("--transcript", default="")
    x.add_argument("--i-have-consent", action="store_true")
    vs.add_parser("list", help="list reference voices")
    x = vs.add_parser("use", help="select a reference voice (or 'none')")
    x.add_argument("voice_id")
    x.add_argument("--backend", default=None)
    v.set_defaults(fn=cmd_voice)

    a = p.parse_args(argv)
    _setup_logging(a.verbose)
    if not getattr(a, "fn", None):
        a = p.parse_args(["serve", *(argv or sys.argv[1:])])
    a.fn(a)


if __name__ == "__main__":
    main()
