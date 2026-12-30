"""Storybook engine: AI-written 2.5D canvas scenes.

In the web player the scene code runs live in a sandboxed iframe (no network,
no access to the page). On the server, headless Chromium is used to check that
the code draws without errors, to grab a poster frame, and to export MP4.
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import os
import platform
import re
import shutil
from functools import lru_cache
from pathlib import Path

from ..util import ffmpeg_exe
from .safety import check_js

RUNTIME_DIR = Path(__file__).parent / "canvas_runtime"


_SCENE_FRAME = re.compile(r"\(eval at [^)]*\), <anonymous>:(\d+):(\d+)\)")


def clean_js_error(msg: str) -> str:
    """Keep the error and the stack frames inside the scene code, with line numbers of the scene itself.

    The code runs through new Function(), which adds two lines before it; the browser's own frames are noise."""
    out = []
    for line in (msg or "").splitlines():
        if not line.lstrip().startswith("at "):
            out.append(line)
            continue
        m = _SCENE_FRAME.search(line)
        if m and "eval at evaluate" not in line:
            fn = line.strip()[3:].split(" (", 1)[0]
            out.append(f"    at {fn} (scene line {max(1, int(m.group(1)) - 2)})")
    return "\n".join(out)


class CanvasError(RuntimeError):
    pass


SMALL = " is too small to read (under 25 px)"
WORDY = " words of text on screen at once"
FONT_WEIGHTS = {"SemiBold": 600, "Bold": 700, "ExtraBold": 800, "Black": 900}


def font_faces() -> str:
    """Montserrat (SIL Open Font License) inlined as data: URLs: the sandboxed frame may not fetch anything."""
    out = []
    for name, weight in FONT_WEIGHTS.items():
        f = RUNTIME_DIR / "fonts" / f"Montserrat-{name}.woff2"
        if f.exists():
            data = base64.b64encode(f.read_bytes()).decode("ascii")
            out.append(f"@font-face{{font-family:'Montserrat';font-weight:{weight};font-style:normal;"
                       f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    return "\n".join(out)


@lru_cache(maxsize=1)
def frame_html() -> str:
    tpl = (RUNTIME_DIR / "frame.html").read_text(encoding="utf-8")
    coast = (RUNTIME_DIR / "coastlines.js").read_text(encoding="utf-8")
    engine = (RUNTIME_DIR / "engine.js").read_text(encoding="utf-8")
    return tpl.replace("/*FONTS*/", font_faces()).replace("/*COASTLINES*/", coast).replace("/*ENGINE*/", engine)


def playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def chromium_candidates() -> list[str]:
    sysname = platform.system()
    c = []
    if sysname == "Darwin":
        c += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
              "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    elif sysname == "Windows":
        for base in filter(None, [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]):
            c += [base + r"\Google\Chrome\Application\chrome.exe", base + r"\Microsoft\Edge\Application\msedge.exe"]
    else:
        c += [shutil.which(n) or "" for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")]
        c += ["/opt/pw-browsers/chromium"]
    return [x for x in c if x and os.path.exists(x)]


class CanvasRenderer:
    """One shared headless browser. Each check/render gets its own offline page."""

    def __init__(self, chromium_path: str = ""):
        self.chromium_path = chromium_path or os.environ.get("VTMA_CHROMIUM", "")
        self._pw = None
        self._browser = None
        self._lock = asyncio.Lock()
        self._sem = asyncio.Semaphore(2)
        self.browser_name = ""

    async def _ensure(self):
        self._loop = asyncio.get_running_loop()
        async with self._lock:
            if self._browser and self._browser.is_connected():
                return self._browser
            if not playwright_available():
                raise CanvasError("Playwright is not installed: pip install playwright && playwright install chromium")
            from playwright.async_api import async_playwright

            if self._pw is None:
                self._pw = await async_playwright().start()
            args = ["--disable-gpu", "--disable-dev-shm-usage", "--mute-audio"]
            # Chromium's own sandbox stays on, except where it cannot work (running as root, e.g. in Docker).
            if (hasattr(os, "geteuid") and os.geteuid() == 0) or os.environ.get("VTMA_NO_SANDBOX"):
                args.append("--no-sandbox")
            errors = []
            tries = [self.chromium_path] if self.chromium_path else []
            tries += [""] + chromium_candidates()
            for exe in tries:
                try:
                    kw = {"headless": True, "args": args}
                    if exe:
                        kw["executable_path"] = exe
                    self._browser = await self._pw.chromium.launch(**kw)
                    self.browser_name = exe or "playwright chromium"
                    return self._browser
                except Exception as exc:  # try the next candidate
                    errors.append(f"{exe or 'playwright chromium'}: {str(exc).splitlines()[0]}")
            raise CanvasError("Could not start Chromium. Run `playwright install chromium` or set chromium_path. "
                              + " | ".join(errors))

    async def close(self):
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        finally:
            self._browser = self._pw = None

    async def _page(self):
        browser = await self._ensure()
        ctx = await browser.new_context(viewport={"width": 1920, "height": 1080}, offline=True,
                                        java_script_enabled=True)
        await ctx.route("**/*", lambda route: route.abort())
        page = await ctx.new_page()
        await page.set_content(frame_html())
        return ctx, page

    async def _eval(self, page, expr: str, arg=None, timeout: float = 8.0):
        try:
            return await asyncio.wait_for(page.evaluate(expr, arg), timeout)
        except asyncio.TimeoutError:
            raise CanvasError(f"Drawing a frame took longer than {timeout:.0f}s (endless loop or far too much work per frame).")

    async def _load(self, page, code: str, spec: dict, frame_png: Path | None):
        frame_url = None
        if frame_png and Path(frame_png).exists():
            frame_url = "data:image/png;base64," + base64.b64encode(Path(frame_png).read_bytes()).decode()
        r = await self._eval(page, "([code,spec,frame]) => VTMA.load(code,spec,frame)", [code, spec, frame_url], 15)
        if not r.get("ok"):
            raise CanvasError("Scene code failed to compile:\n" + str(r.get("error"))[:1500])

    async def check(self, code: str, spec: dict, out_dir: Path, frame_png: Path | None = None,
                    samples: int = 14) -> dict:
        """Draw sample frames; raise CanvasError with a useful message on failure. Saves poster.jpg and sheet.jpg."""
        check_js(code)
        async with self._sem:
            ctx, page = await self._page()
            try:
                await self._load(page, code, spec, frame_png)
                dur = float(spec.get("duration", 1))
                times = [min(dur - 0.02, 0.05 + i * (dur - 0.1) / max(1, samples - 1)) for i in range(samples)]
                stds, errors = [], []
                for t in times:
                    r = await self._eval(page, "t => { const r = VTMA.render(t); return {...r, ...VTMA.stats()} }", t)
                    if not r.get("ok"):
                        errors.append(f"at t={t:.2f}s: {clean_js_error(str(r.get('error')))[:900]}")
                    stds.append(r.get("std", 0))
                if errors:
                    raise CanvasError("Errors while drawing:\n" + "\n".join(errors[:3]))
                if max(stds) < 2.0:
                    raise CanvasError("Every sampled frame is blank (a single flat colour). Draw the scene inside draw(t).")
                out_dir.mkdir(parents=True, exist_ok=True)
                # Poster frame + 8-frame contact sheet for previews and optional visual review.
                poster = await self._eval(page, """t => { VTMA.render(t); const a=layer(1280,720);
                    a.getContext('2d').drawImage(movie,0,0,1280,720); return a.toDataURL('image/jpeg',0.88) }""", dur * 0.45)
                (out_dir / "poster.jpg").write_bytes(base64.b64decode(poster.split(",", 1)[1]))
                sheet = await self._eval(page, """d => { const s=layer(1920,540), g=s.getContext('2d');
                    for (let i=0;i<8;i++){ VTMA.render(0.1+i*(d-0.2)/7); g.drawImage(movie,(i%4)*480,Math.floor(i/4)*270,480,270);
                      g.fillStyle='#000a'; g.fillRect((i%4)*480,Math.floor(i/4)*270,110,34); g.fillStyle='#fff'; g.font='24px sans-serif';
                      g.fillText((0.1+i*(d-0.2)/7).toFixed(1)+'s',(i%4)*480+8,Math.floor(i/4)*270+26) }
                    return s.toDataURL('image/jpeg',0.85) }""", dur, 30)
                (out_dir / "sheet.jpg").write_bytes(base64.b64decode(sheet.split(",", 1)[1]))
                return {"ok": True, "layout": await self._layout(page, spec, times)}
            finally:
                await ctx.close()

    async def _layout(self, page, spec: dict, times: list[float]) -> list[str]:
        """Measure where text lands (once settled in each narration line and near its end, plus the sample times).

        Returns readable problems such as 'at 19.5s: "blue light" overlaps "peak"', first occurrence of each."""
        lines = spec.get("lines") or []
        probe = sorted({round(min(ln["end"] - 0.05, ln["start"] + 1.2), 2) for ln in lines if ln["end"] > ln["start"]}
                       | {round(ln["end"] - 0.3, 2) for ln in lines if ln["end"] - ln["start"] > 2}
                       | {round(t, 2) for t in times})
        try:
            found = await self._eval(page, "ts => ts.map(t => ({t, issues: VTMA.layout(t).issues}))", probe, 30)
        except Exception:  # noqa: BLE001 - the layout check is advice; never fail a render on it
            return []
        seen: dict[str, float] = {}
        small: dict[str, float] = {}
        for item in found or []:
            for issue in item.get("issues") or []:
                if issue.endswith(SMALL):
                    small.setdefault(issue[: -len(SMALL)], item["t"])
                elif WORDY in issue:  # one warning about walls of words is enough
                    if not any(WORDY in k for k in seen):
                        seen[issue] = item["t"]
                else:
                    seen.setdefault(issue, item["t"])
        if small:  # one line for all the small labels, at the first time one shows
            names = list(small)
            text = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
            seen[text + (" are" if len(names) > 1 else " is") + SMALL[3:]] = min(small.values())
        return [f"at {t:.1f}s: {issue}" for issue, t in sorted(seen.items(), key=lambda kv: kv[1])][:12]

    async def snapshot(self, code: str, spec: dict, t: float, out: Path, frame_png: Path | None = None) -> Path:
        async with self._sem:
            ctx, page = await self._page()
            try:
                await self._load(page, code, spec, frame_png)
                data = await self._eval(page, "t => { VTMA.render(t); return movie.toDataURL('image/png') }", t)
                out.write_bytes(base64.b64decode(data.split(",", 1)[1]))
                return out
            finally:
                await ctx.close()

    async def render_mp4(self, code: str, spec: dict, out: Path, audio: Path | None = None,
                         frame_png: Path | None = None, fps: int = 30, width: int = 1920, progress=None) -> Path:
        """Render every frame to an MP4 (used for export). Audio is muxed if given."""
        async with self._sem:
            ctx, page = await self._page()
            proc = None
            try:
                await self._load(page, code, spec, frame_png)
                dur = float(spec.get("duration", 1))
                n = max(1, int(round(dur * fps)))
                height = int(width * 9 / 16) // 2 * 2
                cmd = [ffmpeg_exe(), "-v", "error", "-y", "-f", "mjpeg", "-framerate", str(fps), "-i", "pipe:0"]
                if audio:
                    cmd += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "160k", "-af", "apad"]
                cmd += ["-t", f"{n / fps:.3f}", "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "18", "-movflags", "+faststart", str(out)]
                proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE,
                                                            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
                js = """([t,w,h]) => { VTMA.render(t); if (w===1920) return movie.toDataURL('image/jpeg',0.92);
                         const a=layer(w,h), g=a.getContext('2d'); g.imageSmoothingQuality='high'; g.drawImage(movie,0,0,w,h);
                         return a.toDataURL('image/jpeg',0.92) }"""
                for i in range(n):
                    data = await self._eval(page, js, [i / fps, width, height])
                    proc.stdin.write(base64.b64decode(data.split(",", 1)[1]))
                    await proc.stdin.drain()
                    if progress and i % 30 == 0:
                        progress(i / n)
                proc.stdin.close()
                err = await proc.stderr.read()
                if await proc.wait() != 0:
                    raise CanvasError("ffmpeg failed: " + err.decode(errors="ignore")[-400:])
                return out
            finally:
                if proc and proc.returncode is None:
                    proc.kill()
                await ctx.close()


_renderer: CanvasRenderer | None = None


def get_renderer(chromium_path: str = "") -> CanvasRenderer:
    global _renderer
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    stale = _renderer is not None and getattr(_renderer, "_loop", None) not in (None, loop)
    if _renderer is None or stale or (chromium_path and _renderer.chromium_path != chromium_path):
        _renderer = CanvasRenderer(chromium_path)
    return _renderer


FALLBACK_CODE = r"""
// Simple, always-working scene used when generated code keeps failing: a calm lit world, the guide,
// and the spoken line in large type.
const TITLE = __TITLE__
function draw(t){
  backdrop(t, 'dusk', {sun: [1500, 760, 120]})
  sunburst(1500, 760, 110, t, 1)
  for (let i = 0; i < 2; i++) cloud(420 + i * 900 + 20 * sin(t * .2 + i), 210 + i * 50, .8, {t, seed: 4 + i, col: '#b46aa8', lit: '#ffd2a8'})
  ridges(t, {y: 840, speed: .4, rim: '#ffd2a8'})
  particles(t, {n: 50, colors: ['#ffd6a8', '#ffb3c8'], size: 2.2})
  const k = lineAt(t)
  headline(TITLE, '', S(0, .8, t) * (1 - S(cue(0) + 2.2, cue(0) + 2.8, t)), {y: 330})
  buddy(330, 780, .85, {t, mood: 'happy', talk: (t > cue(k) && t < cueEnd(k)) ? 1 : 0, look: [960, 420]})
  const u = appear(t, k, .5) * S(cue(0) + 2.4, cue(0) + 3, t)
  const words = LINES[k] ? LINES[k].text : ''
  const n = wrapLines(words, 1100, 54, 800).length
  save(0, (1 - u) * 20); fade(u); c.shadowColor = '#0b0626cc'; c.shadowBlur = 18
  wrapText(words, 1080, 420 - (n - 1) * 34, 1100, 54, '#fff8e8', 'center', 800)
  end()
  vignette(.5)
}
"""


def fallback_code(title: str) -> str:
    import json

    return FALLBACK_CODE.replace("__TITLE__", json.dumps(title))
