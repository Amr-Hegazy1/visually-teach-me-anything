"""Chalkboard engine: render AI-written Manim scenes synced to recorded narration."""

from __future__ import annotations

import difflib
import functools
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path

from ..util import arun, ffmpeg_exe, safe_env, write_json
from .safety import check_python

RUNTIME = Path(__file__).parent / "manim_runtime" / "vtma_manim.py"
FONTS = RUNTIME.parent / "fonts"  # CMU Serif (Computer Modern), SIL Open Font License
QUALITY = {"l": ["-ql"], "m": ["-qm"], "h": ["-qh", "--fps", "30"], "k": ["-qk", "--fps", "30"]}


class RenderError(RuntimeError):
    def __init__(self, msg: str, log: str = ""):
        super().__init__(msg)
        self.log = log


def available() -> bool:
    return importlib.util.find_spec("manim") is not None


def latex_available() -> bool:
    """Real LaTeX for equations (set VTMA_NO_LATEX=1 to use the built-in Computer Modern renderer instead)."""
    if os.environ.get("VTMA_NO_LATEX", "").strip().lower() in ("1", "true", "yes"):
        return False
    return bool(shutil.which("latex") and shutil.which("dvisvgm"))


def docker_available() -> bool:
    return bool(shutil.which("docker"))


_IMPORT_LINE = re.compile(r"^\s*(from\s+(manim|vtma_manim)\s+import\s+\*|import\s+manim\b.*|import\s+numpy\s+as\s+np|import\s+math|import\s+random)\s*$")


def prepare_code(code: str) -> str:
    """Drop the model's own star-imports and put ours first, so helpers (and the LaTeX fallback) win."""
    body = "\n".join(line for line in code.splitlines() if not _IMPORT_LINE.match(line))
    return "from vtma_manim import *  # noqa\nimport numpy as np\nimport math\nimport random\n\n" + body.strip() + "\n"


CARRY_IN = "carry_in.pkl"  # the board the previous part left (written by the runtime, read only by the runtime)


def write_spec(seg_dir: Path, lines: list[dict], duration: float, style: dict | None = None,
               frame_image: str | None = None, probe: dict | None = None) -> Path:
    spec = {"lines": lines, "duration": duration, "latex": latex_available(), "style": style or {},
            "frame_image": frame_image}
    if probe:
        spec["probe"] = probe
    if (seg_dir / CARRY_IN).exists():
        spec["carry_in"] = CARRY_IN
    path = seg_dir / "spec.json"
    write_json(path, spec)
    return path


def _tail(text: str, n: int = 60) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip() and "it/s]" not in ln and "Animation " not in ln[:12]]
    return "\n".join(lines[-n:])


@functools.lru_cache(maxsize=1)
def _known_names() -> tuple[set[str], set[str]]:
    """Names a scene can use (Manim's and the runtime's), and the methods of a drawn object."""
    names: set[str] = set()
    attrs: set[str] = set()
    try:
        import manim

        names |= {n for n in dir(manim) if not n.startswith("_")}
        attrs |= {n for n in dir(manim.VMobject) if not n.startswith("_")}
    except Exception:  # noqa: BLE001 - only a hint
        pass
    try:
        src = RUNTIME.read_text(encoding="utf-8")
        names |= {a or b for a, b in re.findall(r"^(?:def|class) ([A-Za-z]\w*)|^([A-Z][A-Za-z0-9_]*) =", src, re.M)}
    except OSError:
        pass
    return names, attrs


def did_you_mean(err: str) -> str:
    """A model that makes up a name (DashedArrow, GrowLine, mob.bottom) repeats it on every try unless it is told
    what exists: the closest real names."""
    names, attrs = _known_names()
    m = re.search(r"NameError: name '(\w+)' is not defined", err)
    if m and names:
        close = difflib.get_close_matches(m.group(1), sorted(names), n=4, cutoff=0.55)
        parts = re.findall(r"[A-Z][a-z]+", m.group(1))  # DashedArrow -> also DashedLine, Arrow
        close += [n for n in sorted(names) if n in parts and n not in close]
        close += [n for n in sorted(names) if n not in close and any(len(p) > 3 and n.startswith(p) and n != p
                                                                       for p in parts[:1])][:2]
        if close:
            return f"\n{m.group(1)} does not exist here. Real names close to it: {', '.join(close[:5])}."
    m = re.search(r"object has no attribute '(\w+)'", err)
    if m and attrs:
        close = difflib.get_close_matches(m.group(1), sorted(attrs), n=3, cutoff=0.5)
        close += [a for a in sorted(attrs) if a in (f"get_{m.group(1)}", f"set_{m.group(1)}") and a not in close]
        if close:
            return f"\n.{m.group(1)} does not exist. Methods close to it: {', '.join(close[:4])}."
    return ""


def explain_error(log: str) -> str:
    """Pull the useful part out of a Manim traceback for the repair prompt."""
    tb = log[log.rfind("Traceback"):] if "Traceback" in log else log
    # Rich-formatted tracebacks are long and padded to the box's width; keep the scene.py frames and the error.
    lines = [re.sub(r"\s{2,}│$", "", ln.rstrip()) for ln in tb.splitlines()]
    keep = [ln for ln in lines if ("scene.py" in ln or "Error" in ln or "error" in ln
                                   or ln.startswith("│ ❱") or "Exception" in ln)]
    out = "\n".join(keep[-25:]) or _tail(log, 40)
    final = [ln for ln in lines if re.match(r"^[A-Za-z_.]*(Error|Exception)\b[^:]*:", ln)]
    if final and final[-1] not in out[-3400:]:  # the message itself is what the repair needs most
        out = out[-(3390 - len(final[-1])):] + "\n" + final[-1]
    hint = ""
    if "get_all_families_zipped" in tb or "zip() argument" in tb:
        hint = ("\nThis happens when `x.animate` changes how many parts `x` has (a picture method called through "
                ".animate, such as `view.animate.surface(...)`, or an add/remove inside .animate). Call such a method "
                "directly (`s = view.surface(...)`) and show what it returns with FadeIn or Create; use .animate "
                "only to move, scale or recolour.")
    return out[-3400:] + hint + did_you_mean(out)


def _manim_cmd(seg_dir: Path, args: list[str], sandbox: str, docker_image: str) -> tuple[list[str], dict]:
    env = safe_env()
    env["VTMA_SPEC"] = "spec.json"
    env["PYTHONPATH"] = str(seg_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("MPLBACKEND", "Agg")
    env["VTMA_FONTS"] = str(FONTS)
    env["COLUMNS"] = "400"  # Manim prints errors in a box as wide as the terminal and cuts the message at its edge
    if sandbox == "docker":
        if not docker_available():
            raise RenderError("Docker sandbox selected but docker is not installed.")
        user = ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
        cmd = ["docker", "run", "--rm", "--network", "none", "--memory", "4g", "--cpus", "2", "--pids-limit", "512",
               "--security-opt", "no-new-privileges", "--cap-drop", "ALL", *user,
               "-v", f"{seg_dir.resolve()}:/work", "-v", f"{FONTS.resolve()}:/vtma_fonts:ro", "-w", "/work",
               "-e", "VTMA_SPEC=spec.json", "-e", "PYTHONPATH=/work", "-e", "VTMA_FONTS=/vtma_fonts",
               "-e", "MPLCONFIGDIR=/tmp/matplotlib", "-e", "HOME=/tmp", "-e", "COLUMNS=400", docker_image, "manim", *args]
    else:
        cmd = [sys.executable, "-m", "manim", *args]
    return cmd, env


async def render(code: str, seg_dir: Path, lines: list[dict], duration: float, *, quality: str = "m",
                 timeout: float = 420, style: dict | None = None, frame_image: Path | None = None,
                 sandbox: str = "local", docker_image: str = "vtma-manim-sandbox", out_name: str = "picture") -> Path:
    """Render ``code`` (defining class Segment) into ``seg_dir/<out_name>.mp4`` (silent)."""
    check_python(code)
    seg_dir.mkdir(parents=True, exist_ok=True)
    scene_py = seg_dir / "scene.py"
    scene_py.write_text(prepare_code(code), encoding="utf-8")
    shutil.copy(RUNTIME, seg_dir / "vtma_manim.py")
    frame_rel = None
    if frame_image and Path(frame_image).exists():
        if Path(frame_image).resolve() != (seg_dir / "frame.png").resolve():
            shutil.copy(frame_image, seg_dir / "frame.png")
        frame_rel = "frame.png"
    write_spec(seg_dir, lines, duration, style, frame_rel)
    (seg_dir / "layout.json").unlink(missing_ok=True)
    media = seg_dir / "media"
    shutil.rmtree(media, ignore_errors=True)
    args = ["render", *QUALITY.get(quality, QUALITY["m"]), "--disable_caching", "--progress_bar", "none",
            "--media_dir", "media", "-o", out_name, "scene.py", "Segment"]
    cmd, env = _manim_cmd(seg_dir, args, sandbox, docker_image)
    try:
        code_, out, err = await arun(cmd, timeout=timeout, cwd=seg_dir, env=env)
    except TimeoutError:
        raise RenderError(f"Render took longer than {timeout:.0f}s. Simplify the animation (fewer objects, "
                          "no per-frame updaters over many objects, fewer points in graphs).")
    log = (out + err).decode(errors="ignore")
    (seg_dir / "render.log").write_text(log, encoding="utf-8")
    found = sorted(media.glob(f"videos/**/{out_name}.mp4"))
    if code_ != 0 or not found:
        raise RenderError("Manim failed:\n" + explain_error(log), log)
    dst = seg_dir / f"{out_name}.mp4"
    shutil.move(str(found[0]), dst)
    shutil.rmtree(media, ignore_errors=True)
    return dst


# --------------------------------------------------------------------------- building a part one line at a time

STEP_MARK = "# --- line {k}"


def carried_line(names: list[str], column: bool = False) -> str:
    """The builder's opening line of a part that starts on the previous part's board (``column``: the board has
    working in the working column, which comes back by itself)."""
    names = [n for n in names if n.isidentifier()]
    if not names:
        return "self.carried()" if column else ""
    quoted = ", ".join(json.dumps(n) for n in names)
    return f"{', '.join(names)} = self.carried({quoted})"  # one name gets the object, several a tuple


def assemble(steps: list[str], probe: bool = False, head: str = "") -> str:
    """The scene made of one code block per narration line, in order, all inside one lesson() so names carry over.
    ``head`` (the builder's line that brings back the previous part's board) comes first."""
    out = ["class Segment(LessonScene):", "    def lesson(self):"]
    if head.strip():
        out += ["        # --- the board as the previous part left it", *("        " + ln for ln in head.strip().splitlines())]
    for k, step in enumerate(steps):
        out.append("        " + STEP_MARK.format(k=k))
        out += [("        " + ln) if ln.strip() else "" for ln in step.strip("\n").splitlines()]
    if not steps and not head.strip():
        out.append("        pass")
    if probe:  # the builder's own line (not checked as model code): hands the variable names to the report
        out.append("        self._vtma_probe_names(locals())")
    return "\n".join(out) + "\n"


async def probe(steps: list[str], probe_dir: Path, lines: list[dict], duration: float, *, timeout: float = 180,
                style: dict | None = None, sandbox: str = "local", docker_image: str = "vtma-manim-sandbox",
                head: str = "", carry_in: Path | None = None, carry_out: bool = False) -> dict:
    """Run the scene up to the end of its last step without making a video, and report the screen at that moment.

    Returns the runtime's report (``screen``, ``problems``, ``during``, ``timing``, ``count``) plus ``image``: the
    last frame as a PNG. A failure returns ``{"error": ...}`` instead of raising, so the builder can ask for a fix.
    ``carry_in`` is the previous part's board (for ``head``); with ``carry_out`` the runtime saves this part's board
    at the end of the last step, and the report's ``carry`` names the file."""
    try:
        check_python(assemble(steps, head=head))
    except Exception as exc:  # noqa: BLE001 - UnsafeCode or a syntax error: the model rewrites the step
        return {"error": str(exc), "count": 10**6}
    probe_dir.mkdir(parents=True, exist_ok=True)
    (probe_dir / "scene.py").write_text(prepare_code(assemble(steps, probe=True, head=head)), encoding="utf-8")
    shutil.copy(RUNTIME, probe_dir / "vtma_manim.py")
    if carry_in and Path(carry_in).exists():
        shutil.copy(carry_in, probe_dir / CARRY_IN)
    else:
        (probe_dir / CARRY_IN).unlink(missing_ok=True)
    for name in ("carry.pkl", "carry.json"):
        (probe_dir / name).unlink(missing_ok=True)
    info = {"step": len(steps) - 1, "out": "probe.json"}
    if carry_out:
        info["carry_out"] = "carry.pkl"
    write_spec(probe_dir, lines, duration, style, None, info)
    (probe_dir / "probe.json").unlink(missing_ok=True)
    images = probe_dir / "media" / "images"
    shutil.rmtree(images, ignore_errors=True)  # the text cache under media/ is kept between steps
    args = ["render", "-qm", "-s", "--disable_caching", "--progress_bar", "none", "--media_dir", "media",
            "-o", "probe", "scene.py", "Segment"]
    cmd, env = _manim_cmd(probe_dir, args, sandbox, docker_image)
    try:
        code_, out, err = await arun(cmd, timeout=timeout, cwd=probe_dir, env=env)
    except TimeoutError:
        return {"error": f"Running the scene up to this line took longer than {timeout:.0f}s. Use fewer objects, "
                         "no updaters over many objects and fewer points in graphs.", "count": 10**6}
    log = (out + err).decode(errors="ignore")
    (probe_dir / "probe.log").write_text(log, encoding="utf-8")
    try:
        report = json.loads((probe_dir / "probe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = None
    if code_ != 0 or not isinstance(report, dict):
        return {"error": explain_error(log) or "Manim failed without an error message.", "count": 10**6}
    shots = sorted(images.glob("**/*.png"))
    if shots:
        frame = probe_dir / "frame.png"
        shutil.move(str(shots[-1]), frame)
        report["image"] = str(frame)
    if carry_out and (probe_dir / "carry.pkl").exists():
        report["carry"] = str(probe_dir / "carry.pkl")
    return report


def read_layout(seg_dir: Path) -> list[str]:
    """Layout problems the last render measured (text overlaps, tiny or cut-off text ...), if it wrote any."""
    try:
        found = json.loads((seg_dir / "layout.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(x) for x in found if isinstance(x, str)][:12] if isinstance(found, list) else []


async def mux(video: Path, audio: Path, out: Path) -> Path:
    """Combine silent picture + narration. Output lasts as long as the picture."""
    tmp = out.with_suffix(".tmp.mp4")
    code, _o, err = await arun([ffmpeg_exe(), "-v", "error", "-y", "-i", str(video), "-i", str(audio),
                                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                                "-af", "apad", "-shortest", "-movflags", "+faststart", str(tmp)], timeout=300)
    if code != 0:
        raise RenderError("ffmpeg mux failed: " + err.decode(errors="ignore")[-400:])
    tmp.replace(out)
    return out


FALLBACK_TEMPLATE = '''
class Segment(LessonScene):
    """Simple, always-renderable scene used when generated code keeps failing."""

    def lesson(self):
        title = title_card(TITLE)
        self.play(FadeIn(title, shift=UP * 0.3))
        self.wait(1.2)
        self.play(title.animate.scale(0.55).to_edge(UP, buff=0.4))
        current = None
        for i, line in enumerate(LINES):
            self.at(i)
            card = wrap(line["text"], 40, 34)
            fit(card, FW - 2, FH - 3)
            card.move_to(DOWN * 0.3)
            if current is None:
                self.play(FadeIn(card, shift=UP * 0.2), run_time=0.6)
            else:
                self.play(FadeOut(current, shift=UP * 0.2), FadeIn(card, shift=UP * 0.2), run_time=0.6)
            current = card
'''


def fallback_code(title: str) -> str:
    return f"TITLE = {json.dumps(title)}\n" + FALLBACK_TEMPLATE
