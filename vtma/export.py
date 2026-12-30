"""Export a lesson as one MP4 (+ SRT captions), optionally with the answered questions spliced in."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from . import config
from .engines import canvas_engine, manim_engine
from .util import arun, ffmpeg_exe, read_json, slug

SIZES = {"720p": (1280, 720), "1080p": (1920, 1080)}


def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


async def _normalize(src: Path, out: Path, start: float, end: float | None, size: tuple[int, int]) -> None:
    w, h = size
    cmd = [ffmpeg_exe(), "-v", "error", "-y"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if end is not None:
        cmd += ["-t", f"{max(0.05, end - start):.3f}"]
    cmd += ["-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p",
            "-af", "aresample=48000,aformat=channel_layouts=stereo", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    code, _o, err = await arun(cmd, timeout=1800)
    if code != 0:
        raise RuntimeError("ffmpeg failed while preparing a clip: " + err.decode(errors="ignore")[-400:])


async def _clip_video(lesson: dict, clip: dict, cdir: Path, high: bool, size: tuple[int, int], progress,
                      warn=None) -> Path:
    """A playable MP4 with sound for one segment or answer."""
    cfg = config.load()
    rcfg = cfg.get("render") or {}
    if lesson["engine"] == "manim":
        preview_q = rcfg.get("manim_quality", "m")
        export_q = rcfg.get("export_quality", "h")
        if not high or export_q == preview_q:
            return cdir / "clip.mp4"
        out = cdir / f"export-{export_q}.mp4"
        if out.exists() and out.stat().st_mtime >= (cdir / "clip.mp4").stat().st_mtime:
            return out
        code = (cdir / "code.py").read_text(encoding="utf-8")
        frame = cdir / "frame.png"
        work = cdir / "export-work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        if (cdir / manim_engine.CARRY_IN).exists():  # the board the part before left: the part starts on it
            shutil.copy(cdir / manim_engine.CARRY_IN, work / manim_engine.CARRY_IN)
        try:
            pic = await manim_engine.render(code, work, clip["lines"], clip["duration"], quality=export_q,
                                            timeout=float(rcfg.get("timeout", 420)) * 3,
                                            style=(lesson.get("plan") or {}).get("style") or {},
                                            frame_image=frame if frame.exists() else None,
                                            sandbox=rcfg.get("sandbox", "local"),
                                            docker_image=rcfg.get("docker_image", "vtma-manim-sandbox"))
            await manim_engine.mux(pic, cdir / "narration.wav", out)
        except Exception as exc:  # keep the preview quality rather than failing the export, and say so
            if warn is not None:
                first = " ".join(ln.strip() for ln in str(exc).splitlines() if ln.strip())[:300]
                warn(f"{clip['id']} could not be rendered again in high quality ({first}); its preview is used")
            return cdir / "clip.mp4"
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return out
    w = size[0]
    out = cdir / f"export-{w}.mp4"
    if out.exists() and out.stat().st_mtime >= (cdir / "code.js").stat().st_mtime:
        return out
    code = (cdir / "code.js").read_text(encoding="utf-8")
    spec = read_json(cdir / "spec.json", {})
    frame = cdir / "frame.png"
    renderer = canvas_engine.get_renderer(cfg.get("chromium_path") or "")
    await renderer.render_mp4(code, spec, out, audio=cdir / "narration.wav", frame_png=frame if frame.exists() else None,
                              fps=30, width=w, progress=progress)
    return out


async def export_lesson(studio, lid: str, include_asides: bool = True, high: bool = True, resolution: str = "1080p") -> Path:
    lesson = studio.get(lid)
    ldir = studio.dir(lid)
    size = SIZES.get(resolution, SIZES["1080p"])
    segs = [s for s in lesson.get("segments") or [] if s.get("state") == "ready"]
    if not segs:
        raise ValueError("No finished segments to export yet.")
    asides = [a for a in lesson.get("asides") or [] if a.get("state") == "ready" and not a.get("parent")]
    work = ldir / "export" / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    # Timeline: (kind, clip, start, end) pieces.
    pieces: list[tuple[str, dict, float, float | None]] = []
    for s in segs:
        cuts = sorted((a for a in asides if a.get("segment") == s["id"]), key=lambda a: a["t"]) if include_asides else []
        pos = 0.0
        for a in cuts:
            if a["t"] > pos + 0.05:
                pieces.append(("segments", s, pos, a["t"]))
            pieces.append(("asides", a, 0.0, None))
            pos = min(a.get("resume_t", a["t"]), a["t"])
        pieces.append(("segments", s, pos, None))

    state = {"done": 0, "base": 0.0}
    total = len(pieces)

    def report(stage: str, frac: float = 0.0):
        share = (state["done"] + frac) / max(1, total)
        lesson["export"] = {"state": "running", "stage": stage,
                            "progress": round(min(0.99, state["base"] + (1 - state["base"]) * share), 3)}
        studio.save(lesson)

    sources: dict[str, Path] = {}

    def warn(msg: str) -> None:
        log = getattr(studio, "_log", None)
        if log is not None:
            log(lesson, msg, "warn")
    if lesson["engine"] == "manim" and high:
        # Re-rendering in high quality is the slow part: prepare several parts at once, about one per CPU core.
        jobs = max(1, min(os.cpu_count() or 2, int((config.load().get("render") or {}).get("parallel_segments", 2))))
        sem = asyncio.Semaphore(jobs)
        todo = {}
        for kind, clip, _start, _end in pieces:
            todo.setdefault(f"{kind}/{clip['id']}", (kind, clip))

        async def prepare(key: str, kind: str, clip: dict) -> None:
            async with sem:
                sources[key] = await _clip_video(lesson, clip, ldir / kind / clip["id"], high, size, lambda f: None,
                                                 warn)
            lesson["export"] = {"state": "running", "stage": f"Rendering in high quality: {len(sources)} of {len(todo)}",
                                "progress": round(0.9 * len(sources) / len(todo), 3)}
            studio.save(lesson)

        await asyncio.gather(*(prepare(k, kind, clip) for k, (kind, clip) in todo.items()))
        state["base"] = 0.9
    parts: list[Path] = []
    srt: list[str] = []
    offset = 0.0
    for i, (kind, clip, start, end) in enumerate(pieces):
        report(f"Preparing {clip['id']}")
        key = f"{kind}/{clip['id']}"
        if key not in sources:
            sources[key] = await _clip_video(lesson, clip, ldir / kind / clip["id"], high, size,
                                             lambda f, cid=clip["id"]: report(f"Rendering {cid}", f), warn)
        part = work / f"{i:03d}.mp4"
        await _normalize(sources[key], part, start, end, size)
        parts.append(part)
        stop = end if end is not None else float(clip.get("duration") or 0)
        for ln in clip.get("lines") or []:
            if ln["end"] <= start or ln["start"] >= stop:
                continue
            a = offset + max(ln["start"], start) - start
            b = offset + min(ln["end"], stop) - start
            srt.append(f"{len(srt) + 1}\n{_srt_time(a)} --> {_srt_time(b)}\n{ln['text']}\n")
        offset += stop - start
        state["done"] += 1

    listing = work / "list.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    name = slug(lesson.get("title") or "lesson") or "lesson"
    out = ldir / "export" / f"{name}.mp4"
    code, _o, err = await arun([ffmpeg_exe(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                                "-c", "copy", "-movflags", "+faststart", str(out)], timeout=1800, cwd=work)
    if code != 0:
        raise RuntimeError("ffmpeg could not join the clips: " + err.decode(errors="ignore")[-400:])
    (out.with_suffix(".srt")).write_text("\n".join(srt), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return out


async def run_export(studio, lid: str, **kw) -> None:
    lesson = studio.get(lid)
    try:
        out = await export_lesson(studio, lid, **kw)
        lesson["export"] = {"state": "ready", "progress": 1, "file": f"export/{out.name}",
                            "captions": f"export/{out.with_suffix('.srt').name}", "size": out.stat().st_size}
    except asyncio.CancelledError:
        lesson["export"] = {"state": "failed", "error": "Cancelled"}
        raise
    except Exception as exc:  # noqa: BLE001
        lesson["export"] = {"state": "failed", "error": str(exc)[:1000]}
    finally:
        studio.save(lesson)
