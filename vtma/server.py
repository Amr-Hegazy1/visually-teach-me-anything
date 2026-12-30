"""Local web app: FastAPI backend for the browser player and settings.

Listens on 127.0.0.1 only by default. Every request that changes something must
carry the ``X-VTMA`` header (which a foreign web page cannot add without a CORS
preflight that this server never approves), and the Host header must be a local
name, which blocks DNS-rebinding attacks.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, config, doctor, progress, tools, voices
from .engines import canvas_engine, manim_engine
from .export import run_export
from .llm import LLMError, build, make_profile
from .llm import catalog
from .llm.presets import PRESETS
from .pipeline.lesson import Studio, available_engines

WEB = Path(__file__).parent / "web"
log = logging.getLogger("vtma")
MAX_UPLOAD = 512 * 1024 * 1024

studio = Studio()
jobs: dict[str, dict] = {}  # long-running installs: name -> {state, log}
_tasks: set[asyncio.Task] = set()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    config.load_dotenv()
    studio.resume_all()
    yield
    await studio.shutdown()


app = FastAPI(title="visually teach me anything", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
app.state.allowed_hosts = {"localhost", "127.0.0.1", "[::1]", "::1"}


@app.middleware("http")
async def guard(request: Request, call_next):
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
    if host and host not in app.state.allowed_hosts and "*" not in app.state.allowed_hosts:
        return JSONResponse({"detail": "Host not allowed. Start with --host to allow it."}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if request.headers.get("x-vtma") != "1":
            return JSONResponse({"detail": "Missing X-VTMA header."}, status_code=403)
        if origin and origin.split("://", 1)[-1].rsplit(":", 1)[0].lower() not in app.state.allowed_hosts \
                and "*" not in app.state.allowed_hosts:
            return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/static/"):  # after an update, never old scripts with new styles
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def _bg(coro) -> asyncio.Task:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return t


def _lesson_or_404(lid: str) -> dict:
    try:
        return studio.get(lid)
    except KeyError:
        raise HTTPException(404, "Lesson not found")


async def _save_upload(up: UploadFile, folder: Path) -> Path:
    name = Path(up.filename or "upload").name.replace("\x00", "")[:150] or "upload"
    dst = folder / name
    size = 0
    with open(dst, "wb") as f:
        while chunk := await up.read(1 << 20):
            size += len(chunk)
            if size > MAX_UPLOAD:
                raise HTTPException(413, f"{name} is larger than {MAX_UPLOAD >> 20} MB")
            f.write(chunk)
    return dst


# ---------------------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse((WEB / "index.html").read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/canvas-frame.html", response_class=HTMLResponse)
async def canvas_frame():
    # Loaded in <iframe sandbox="allow-scripts">: an opaque origin with no network (CSP) and no access to this app.
    return HTMLResponse(canvas_engine.frame_html(), headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------------------- status & settings
@app.get("/api/status")
async def status():
    cfg = config.load()
    name = cfg.get("active_provider")
    entry = (cfg.get("providers") or {}).get(name) or {}
    prof = make_profile(name or "", entry) if entry else None
    return {"version": __version__, "engines": available_engines(), "latex": manim_engine.latex_available(),
            "provider": {"name": name, "label": prof.label if prof else "", "model": prof.model if prof else "",
                         "preset": prof.preset if prof else "", "vision": bool(prof and prof.vision)},
            "voice": (cfg.get("tts") or {}).get("backend"), "reference": (cfg.get("tts") or {}).get("reference"),
            "defaults": cfg.get("defaults"), "research": (cfg.get("research") or {}).get("mode", "auto"),
            "home": str(config.home()),
            "configured": bool(entry)}


@app.get("/api/doctor")
async def run_doctor():
    return {"checks": await doctor.run_checks(deep=True)}


@app.get("/api/config")
async def get_config():
    return config.masked(config.load())


@app.put("/api/config")
async def put_config(request: Request):
    new = await request.json()
    if not isinstance(new, dict):
        raise HTTPException(400, "Expected a JSON object")
    old = config.load()
    merged = config.unmask(new, old)
    config.save(merged)
    return config.masked(config.load())


@app.get("/api/presets")
async def presets():
    out = []
    for pid, p in PRESETS.items():
        item = {"id": pid, **p}
        if p.get("type") == "cli":
            item["found"] = bool(doctor.cli_found(pid))
        out.append(item)
    return out


def _profile_from(body: dict):
    cfg = config.load()
    name = body.get("name") or "test"
    entry = body.get("entry") or (cfg.get("providers") or {}).get(name) or {}
    old = (cfg.get("providers") or {}).get(name) or {}
    entry = config.unmask(entry, old)
    return make_profile(name, entry)


@app.post("/api/providers/test")
async def test_provider(request: Request):
    body = await request.json()
    prof = _profile_from(body)
    prof.timeout = min(prof.timeout or 180, 240)
    llm = build(prof)
    t0 = time.time()
    try:
        reply = await asyncio.wait_for(
            llm.complete("You are a test endpoint.", "TASK: ping\nReply with exactly the word: READY", max_tokens=4000), 260)  # reasoning models think first
    except (LLMError, asyncio.TimeoutError, Exception) as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:1500] or "Timed out", "seconds": round(time.time() - t0, 1)}
    ok = "READY" in reply.upper() or (prof.type == "mock")
    return {"ok": ok, "reply": reply[:400], "seconds": round(time.time() - t0, 1),
            "error": None if ok else "Got a reply, but not the expected one. The model may still work."}


@app.post("/api/providers/models")
async def list_models(request: Request):
    """What a connection's model picker shows. When it cannot be asked: the preset's own names, and the reason."""
    body = await request.json()
    prof = _profile_from(body)
    llm = build(prof)
    try:
        models = await asyncio.wait_for(llm.list_models(), 90 if prof.type == "cli" else 30)
    except Exception as exc:  # noqa: BLE001
        listed = PRESETS.get(prof.preset, {}).get("catalog", "") if prof.type != "cli" else ""
        return {"models": await catalog.models(listed) if listed else [], "error": str(exc)[:500] or "Timed out"}
    return {"models": models, "note": llm.models_note}


@app.post("/api/providers/vision")
async def model_vision(request: Request):
    """Whether the chosen model reads images, when its server says (OpenRouter, Ollama): null otherwise."""
    body = await request.json()
    try:
        return {"vision": await asyncio.wait_for(build(_profile_from(body)).accepts_images(), 30)}
    except Exception:  # noqa: BLE001 - only a convenience
        return {"vision": None}


@app.post("/api/research/test")
async def research_test(request: Request):
    """One search with the backends in Settings, and the tools of the connected MCP servers."""
    from . import research

    body = await request.json()
    rc = config.load().get("research") or {}
    out: dict = {"results": [], "tools": [], "warnings": []}
    try:
        hits, used = await research.search(str(body.get("query") or "gradient descent")[:200], rc,
                                           int(rc.get("max_results") or 5))
        out.update(backend=used, results=[{"title": h.title, "url": h.url} for h in hits])
    except research.SearchError as exc:
        out["error"] = f"No search answered: {exc}"
    try:
        async with research.Tools(rc, warn=out["warnings"].append) as tools:
            out["tools"] = list(tools.tools)
    except Exception as exc:  # noqa: BLE001 - shown in Settings
        out["warnings"].append(f"Connected tools: {exc}")
    return out


# ---------------------------------------------------------------------------- lessons
@app.get("/api/lessons")
async def lessons():
    return studio.list()


@app.post("/api/lessons")
async def create_lesson(topic: str = Form(""), options: str = Form("{}"), urls: str = Form(""),
                        files: list[UploadFile] = File(default=[])):
    try:
        opts = json.loads(options or "{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "options must be JSON")
    url_list = [u for u in urls.replace(",", "\n").split() if u.startswith(("http://", "https://"))]
    if not topic.strip() and not files and not url_list:
        raise HTTPException(400, "Give a topic, attach something, or paste a link.")
    tmp = Path(tempfile.mkdtemp(prefix="upload-", dir=config.home()))
    try:
        paths = [await _save_upload(f, tmp) for f in files if f.filename]
        lesson = studio.create(topic, opts, paths, url_list)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    studio.start(lesson["id"])
    return lesson


@app.get("/api/lessons/{lid}")
async def get_lesson(lid: str):
    return _lesson_or_404(lid)


@app.delete("/api/lessons/{lid}")
async def delete_lesson(lid: str):
    _lesson_or_404(lid)
    await studio.delete(lid)
    return {"ok": True}


@app.post("/api/lessons/{lid}/stop")
async def stop_lesson(lid: str):
    _lesson_or_404(lid)
    await studio.stop(lid)
    return studio.get(lid)


@app.post("/api/lessons/{lid}/resume")
async def resume_lesson(lid: str):
    lesson = _lesson_or_404(lid)
    for s in lesson.get("segments") or []:
        if s.get("state") == "failed":
            s.update(state="planned", error=None)
    if lesson.get("status") not in ("queued", "reading", "planning", "making"):
        lesson["status"] = "making" if lesson.get("plan") else "queued"
        lesson["error"] = None
        studio.save(lesson)
    studio.start(lid)
    return lesson


@app.post("/api/lessons/{lid}/retry")
async def retry(lid: str, request: Request):
    body = await request.json()
    _lesson_or_404(lid)
    try:
        return studio.retry(lid, body.get("clip", ""), body.get("feedback", ""), bool(body.get("keep_narration")))
    except KeyError:
        raise HTTPException(404, "No such part")
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/lessons/{lid}/ask")
async def ask(lid: str, clip: str = Form(...), t: float = Form(...), question: str = Form(...),
              frame: UploadFile | None = File(default=None)):
    _lesson_or_404(lid)
    data = await frame.read(20 * 1024 * 1024) if frame else None
    try:
        return await studio.ask(lid, clip, t, question, data)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/lessons/{lid}/export")
async def export(lid: str, request: Request):
    lesson = _lesson_or_404(lid)
    body = await request.json()
    if (lesson.get("export") or {}).get("state") == "running":
        raise HTTPException(409, "An export is already running.")
    lesson["export"] = {"state": "running", "stage": "Starting", "progress": 0}
    studio.save(lesson)
    _bg(run_export(studio, lid, include_asides=bool(body.get("include_asides", True)), high=bool(body.get("high", True)),
                   resolution=body.get("resolution", "1080p")))
    return lesson["export"]


@app.get("/files/{lid}/{path:path}")
async def lesson_file(lid: str, path: str):
    try:
        base = studio.dir(lid).resolve()
    except KeyError:
        raise HTTPException(404)
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404)
    download = target.parent.name == "export"
    return FileResponse(target, headers={"Cache-Control": "no-cache"},
                        filename=target.name if download else None)


# ---------------------------------------------------------------------------- voices
@app.get("/api/voices")
async def list_voices():
    return {"voices": voices.list_voices(), "read_aloud": voices.READ_ALOUD, "max_seconds": voices.MAX_REF_SECONDS}


@app.post("/api/voices")
async def add_voice(name: str = Form(...), transcript: str = Form(""), consent: str = Form(""),
                    file: UploadFile = File(...)):
    tmp = Path(tempfile.mkdtemp(prefix="upload-", dir=config.home()))
    try:
        src = await _save_upload(file, tmp)
        meta = await asyncio.to_thread(voices.add_voice, src, name, transcript,
                                       consent.lower() in ("1", "true", "yes", "on"), config.load())
    except PermissionError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not use that recording: {exc}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return meta


@app.patch("/api/voices/{vid}")
async def update_voice(vid: str, request: Request):
    body = await request.json()
    try:
        return voices.update_voice(vid, **body)
    except KeyError:
        raise HTTPException(404)


@app.delete("/api/voices/{vid}")
async def delete_voice(vid: str):
    voices.delete_voice(vid)
    cfg = config.load()
    if (cfg.get("tts") or {}).get("reference") == vid:
        cfg["tts"]["reference"] = ""
        config.save(cfg)
    return {"ok": True}


@app.get("/api/voices/{vid}/audio")
async def voice_audio(vid: str):
    v = voices.get_voice(vid)
    if not v:
        raise HTTPException(404)
    return FileResponse(v["path"], media_type="audio/wav")


@app.post("/api/tts/preview")
async def tts_preview(request: Request):
    from .tts import get_backend, narrate

    body = await request.json()
    cfg = config.load()
    tts = {**(cfg.get("tts") or {}), **{k: v for k, v in (body.get("tts") or {}).items() if k != "api_key"}}
    text = (body.get("text") or "Hi! Let's figure this out together, one picture at a time.")[:400]
    out = Path(tempfile.mkdtemp(prefix="preview-", dir=config.home()))
    try:
        backend = get_backend({**cfg, "tts": tts}, body.get("language") or "English")
        wav, _lines, _d = await narrate([text], out, backend, 0.2)
        data = wav.read_bytes()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Voice test failed: {str(exc)[:800]}")
    finally:
        shutil.rmtree(out, ignore_errors=True)
    return Response(data, media_type="audio/wav")


@app.post("/api/stt")
async def speech_to_text(file: UploadFile = File(...)):
    from .stt import available, transcribe_file

    cfg = config.load()
    if not available(cfg):
        raise HTTPException(400, "Speech to text is not set up (pip install faster-whisper, or set an STT endpoint).")
    tmp = Path(tempfile.mkdtemp(prefix="upload-", dir=config.home()))
    try:
        src = await _save_upload(file, tmp)
        text = await asyncio.to_thread(transcribe_file, src, cfg)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not transcribe: {exc}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"text": text}


# ---------------------------------------------------------------------------- installers
def _job(name: str) -> dict:
    return jobs.setdefault(name, {"state": "idle", "log": []})


async def _run_job(name: str, coro_factory, task: progress.Task | None = None):
    job = _job(name)
    job.update(state="running", log=[], started=time.time())

    def say(line: str):
        job["log"].append(line)
        del job["log"][:-400]

    try:
        await coro_factory(say)
        job["state"] = "done"
        if task:
            task.finish()
    except Exception as exc:  # noqa: BLE001
        say(f"ERROR: {exc}")
        job["state"] = "failed"
        if task:
            task.finish(str(exc)[:1500] or "Stopped")


@app.get("/api/activity")
async def activity():
    """Everything the user is waiting for that is not a lesson: installs, downloads, a voice getting ready."""
    return {"tasks": progress.current()}


@app.get("/api/voice-status/{name}")
async def voice_state(name: str, language: str = "English"):
    from .tts import WORKER_PACKAGES, voice_status

    if name not in WORKER_PACKAGES:
        raise HTTPException(404)
    return await asyncio.to_thread(voice_status, config.load(), name, language)


@app.get("/api/tools/{tool}")
async def tool_status(tool: str):
    if tool not in tools.TOOLS:
        raise HTTPException(404)
    return await tools.status(tool)


@app.post("/api/tools/{tool}/{action}")
async def tool_action(tool: str, action: str):
    if tool not in tools.TOOLS or action not in ("install", "login"):
        raise HTTPException(404)
    if action == "login":
        return tools.sign_in(tool)
    tid = f"tool:{tool}"
    if progress.running(tid):
        raise HTTPException(409, "Already running")
    label = PRESETS[tool]["label"].split("(")[-1].rstrip(")").removesuffix(" CLI")
    task = progress.start(tid, f"{'Updating' if doctor.cli_found(tool) else 'Installing'} {label}")
    task.update("Downloading (usually under two minutes)")
    _bg(_run_job(tid, lambda say: tools.install(tool, say), task))
    return task.public()


@app.post("/api/setup/{what}")
async def setup(what: str):
    from .tts import VOICE_NAMES, WORKER_PACKAGES, get_backend, setup_worker, worker_installed

    if _job(what).get("state") == "running":
        raise HTTPException(409, "Already running")
    if what in WORKER_PACKAGES:
        if progress.running(f"voice:{what}"):
            raise HTTPException(409, "Already running")
        task = progress.start(f"voice:{what}", f"Setting up the {VOICE_NAMES[what]} voice")

        async def voice(say):
            task.update("Preparing")
            if not worker_installed(what):
                await setup_worker(what, say, task)
            cfg = config.load()
            await get_backend({**cfg, "tts": {**(cfg.get("tts") or {}), "backend": what}}).prepare()

        _bg(_run_job(what, voice, task))
    elif what == "browser":
        import sys

        task = progress.start("setup:browser", "Setting up Storybook drawings")
        task.update("Downloading (about 150 MB)")

        async def install(say):
            proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "playwright", "install", "chromium",
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            async for line in proc.stdout:
                say(line.decode(errors="ignore").rstrip())
            if await proc.wait() != 0:
                raise RuntimeError("playwright install failed")
            await canvas_engine.get_renderer().close()

        _bg(_run_job(what, install, task))
    else:
        raise HTTPException(404, "Unknown installer")
    return _job(what)


@app.get("/api/setup/{what}")
async def setup_status(what: str):
    return _job(what)
