"""The studio: turns a topic (and attachments) into a lesson, and answers questions mid-lesson.

A lesson lives in ``<home>/lessons/<id>/``::

    lesson.json            state, plan, segments, questions (the web app polls this)
    attachments/           what the learner uploaded
    sources.json           extracted text parts [(reference, text)]
    digest.txt             condensed notes when the sources are too long for one prompt
    segments/<sid>/        one animated shot: code, narration audio, video or canvas scene
    asides/<qid>/          one answered question, same layout as a segment

Pipeline: read attachments -> plan (JSON outline) -> for every segment, in parallel:
write narration + animation code -> speak the narration -> render the picture in sync
with the spoken lines -> (repair code with the model if it fails) -> ready.
Segments are watchable as soon as they are ready, so learning starts after the first one.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import shutil
import time
from pathlib import Path

from .. import config, research
from ..engines import canvas_engine, manim_engine
from ..engines.safety import UnsafeCode
from ..ingest import Source, chunks_for_digest, extract_file, extract_html, fetch_url, pack, references
from ..llm import LLMError, get_llm
from ..llm import base as llm_base
from ..tts import get_backend, narrate
from ..util import arun, contact_sheet, extract_frame, ffmpeg_exe, new_id, read_json, write_json
from . import prompts as P
from .parse import (
    ParseError,
    extract_code,
    extract_json,
    extract_tag,
    parse_narration,
    parse_script,
    plain_dashes_deep,
    strip_fences,
)

log = logging.getLogger("vtma")

ACTIVE = {"queued", "reading", "planning", "making"}
BUSY_SEG = {"writing", "voicing", "rendering", "reviewing"}


def available_engines() -> list[str]:
    out = []
    if manim_engine.available():
        out.append("manim")
    if canvas_engine.playwright_available():
        out.append("canvas")
    return out


def line_at(lines: list[dict], t: float) -> int:
    k = 0
    for i, ln in enumerate(lines):
        if t >= ln["start"] - 0.05:
            k = i
    return k


def friendly(exc: BaseException) -> str:
    msg = str(exc).strip() or exc.__class__.__name__
    return msg[:2000]



def headline(err: str) -> str:
    """The one line of an error message worth showing in the activity log."""
    lines = [ln.strip() for ln in (err or "").splitlines() if ln.strip()]
    raised = [ln for ln in lines if re.match(r"[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt)\b:?", ln)]
    if raised:  # the exception line itself, e.g. "AttributeError: ..." (not a code line quoted in a traceback box)
        return raised[-1][:300]
    lines = [ln for ln in lines if not ln.startswith(("│", "╭", "╰", "|"))] or lines
    useful = [ln for ln in lines if not re.match(r"(at (?!t=)|File |Traceback|Errors while)", ln)]
    named = [ln for ln in useful if re.search(r"(Error|Exception|not allowed|unsafe|timed out)", ln, re.I)]
    pick = (named or useful or lines or [""])[-1 if not named or "Traceback" in (err or "") else 0]
    return pick[:300]

_AT = re.compile(r"^self\.at\(\s*(\d+)")
_IMPORT = re.compile(r"^\s*(from\s+\S+\s+import\s+.*|import\s+\S+.*)$")


def _dedent(rows: list[str]) -> list[str]:
    """Remove the indentation the code lines share. Comments and blank lines don't count, so a comment written
    at the margin above indented code does not stop it. Nor does a first line whose indentation was trimmed off
    with the reply (``<step>\n        self.at(3)\n        x = 1`` arrives as ``self.at(3)\n        x = 1``)."""
    code = [i for i, ln in enumerate(rows) if ln.strip() and not ln.lstrip().startswith("#")]
    if not code:
        return [ln.strip() for ln in rows]
    first = code[0]
    rest = code[1:]
    opens_block = rows[first].split("#", 1)[0].rstrip().endswith(":")
    if rest and not opens_block and rows[first] == rows[first].lstrip():
        cut = min(len(rows[i]) - len(rows[i].lstrip()) for i in rest)
        skip = {first}
    else:
        cut = min(len(rows[i]) - len(rows[i].lstrip()) for i in code)
        skip = set()
    return [ln if i in skip else ln[cut:] if ln[:cut].strip() == "" else ln.lstrip() for i, ln in enumerate(rows)]


SCREEN_CHECK_ROUNDS = 2
CORRECTION = "Correction (the first version was wrong on screen):"
_SCREEN_TEXT = re.compile(r'^- \S+ (?:`[^`]*` |\(no variable\) )?(?:text|equation|number|label|group of \d+)[^:"]*: '
                          r'(?:showing )?"(.*?)"(?:,| size).*?x (-?[\d.]+)\.\.(-?[\d.]+), y (-?[\d.]+)\.\.(-?[\d.]+)', re.M)


def _screen_texts(screen) -> list[str]:
    """The text and formulas on screen at the end of a line, as a viewer reads them: pieces set side by side on one
    row ("dL/dy = -0.8" then "× dy/dh = 0.2") are joined into one line. ``screen`` is the probe's list of texts
    ([text, x0, x1, y0, y1], in full) or, from older builds, its screen description (long texts there are shortened)."""
    if isinstance(screen, list):
        found = [(str(t), float(a), float(b), float(c), float(d)) for t, a, b, c, d in screen]
    else:
        found = [(t, float(a), float(b), float(c), float(d)) for t, a, b, c, d in _SCREEN_TEXT.findall(screen or "")]
    items = sorted(found, key=lambda it: it[1])
    rows: list[list[tuple]] = []
    for it in items:
        for row in rows:
            end = row[-1]
            overlap = min(it[4], end[4]) - max(it[3], end[3])
            if 0 <= it[1] - end[2] < 0.35 and overlap >= 0.5 * min(it[4] - it[3], end[4] - end[3]):
                row.append(it)
                break
        else:
            rows.append([it])
    out = []
    for row in sorted(rows, key=lambda r: (-r[0][4], r[0][1])):
        line = " ".join(it[0] for it in row)
        if line not in out:
            out.append(line)
    return out


_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_DIGITS = {**{w: str(i) for w, i in _ONES.items() if i < 10}, "oh": "0"}


def spoken_values(text: str, words: bool = True) -> list[tuple[str, float, int]]:
    """Decimal and negative numbers a narration line says, in digits ("-0.8") or, in English, in words ("minus zero
    point eight"): (as said, value, decimals said). Whole positive numbers are left out: "two knobs" is a count."""
    found: list[tuple[int, str, float, int]] = []
    for m in re.finditer(r"(?<![\w.])([-\u2212]?)(\d+)\.(\d+)|(?<![\w.])([-\u2212])(\d+)(?![\w.])", text):
        if m.group(3) is not None:
            v = float(f"{m.group(2)}.{m.group(3)}") * (-1 if m.group(1) else 1)
            found.append((m.start(), m.group(0), v, len(m.group(3))))
        else:
            found.append((m.start(), m.group(0), -float(m.group(5)), 0))
    if words:
        toks = [(t.start(), t.group(0)) for t in re.finditer(r"[a-z]+", text.lower())]
        i = 0
        while i < len(toks):
            start, j = toks[i][0], i
            neg = toks[j][1] in ("minus", "negative")
            j += neg
            n, whole = 0, False
            if j < len(toks) and toks[j][1] in _TENS:
                n, whole, j = _TENS[toks[j][1]], True, j + 1
                if j < len(toks) and toks[j][1] in _ONES and 0 < _ONES[toks[j][1]] < 10:
                    n, j = n + _ONES[toks[j][1]], j + 1
            elif j < len(toks) and toks[j][1] in _ONES:
                n, whole, j = _ONES[toks[j][1]], True, j + 1
            digits = ""
            if j < len(toks) and toks[j][1] == "point":
                k = j + 1
                while k < len(toks) and toks[k][1] in _DIGITS:
                    digits, k = digits + _DIGITS[toks[k][1]], k + 1
                if digits:
                    j = k
            if (whole or digits) and (neg or digits):
                v = (n + (float("0." + digits) if digits else 0.0)) * (-1 if neg else 1)
                end = toks[j - 1][0] + len(toks[j - 1][1])
                found.append((start, text[start:end], v, len(digits)))
                i = j
            else:
                i += 1
    return [(said, v, d) for _pos, said, v, d in sorted(found)]


def unshown_value(narration: str, texts: list, words: bool = True, seen: list | None = None) -> str | None:
    """Every value a narration line says ("falls from zero point three two to zero point zero two two") must be on
    screen while it is said, and the value the line ends on (usually its result) still at the end of the line: a
    weaker model fades an equation in after set_opacity(0), or shows only one side of a comparison, and a learner
    hears a number they cannot see. A working step may be cleared once the line has moved past it. Values shown
    rounded to what is said count ("about zero point zero two two" and 0.021632); the sign may sit apart ("0.2 - 1").
    ``texts`` are the texts on screen at the end of the line, ``seen`` all those readable at some moment of it."""
    said = spoken_values(narration, words)
    if not said:
        return None

    def numbers(rows) -> list[float]:
        return [float(x) for t in rows or [] for x in re.findall(r"\d+(?:\.\d+)?", str(t[0] if isinstance(t, (list, tuple)) else t))]

    def hit(pool: list[float], value: float, dec: int) -> bool:
        return any(round(n, dec) == round(abs(value), dec) for n in pool)

    end, during = numbers(texts), numbers(seen)
    gone, unseen = [], []
    for i, (phrase, value, dec) in enumerate(said):
        if i == len(said) - 1 and not hit(end, value, dec):
            (gone if hit(during, value, dec) else unseen).append((phrase, value))
        elif not hit(end, value, dec) and not hit(during, value, dec):
            unseen.append((phrase, value))
    if not gone and not unseen:
        return None

    def names(rows) -> str:
        return ", ".join(f'"{phrase}" ({value:g})' for phrase, value in dict.fromkeys(rows))

    out = []
    if unseen:
        out.append(f"the narration of this line says {names(unseen)}, but no text on screen shows "
                   f"{'it' if len(unseen) == 1 else 'them'} while the line is spoken: write every value said on "
                   "screen as it is said, in its formula or beside what it belongs to (both sides of a comparison)")
    if gone:
        out.append(f"this line ends on {names(gone)}, but it is no longer on screen when the line ends: keep the "
                   "result the line ends on in view")
    return "; ".join(out) + (" (something faded in after set_opacity(0) stays invisible: FadeIn and Write keep the "
                             "opacity it already has)")


_STOP = set("""a an the and or but nor so of to in on at by for with from into onto over under up down out off as is are
was were be been being it its this that these those there here than then also just only very more most less least
not no yes all any each every some many much few one two three four five six seven eight nine ten zero we you your
our their his her him she he they them what which who whom whose when where why how can will would should could may
might must do does did done has have had get gets got let lets now new old same other another such own""".split())


def _stems(text: str) -> set[str]:
    """Content words of a text, cut to their first five letters ("training" and "trained" meet at "train")."""
    return {w[:5] for w in re.findall(r"[a-z]+", text.lower().replace("\u2019", "'")) if len(w) >= 3 and w not in _STOP}


def unsaid_label(spoken: str, before: list, after: list, notation=None, titles=()) -> str | None:
    """A label whose words the narration has not said (up to the end of this line): the viewer reads one thing and
    hears another ("zero training" over a narration that says "has learned nothing"), or a symbol appears before the
    narration has said what it stands for (a "q" chip sliding in while nobody mentions a query). Numbers are left to
    the value checks, a lesson's or part's title to itself, and a word of more than one text counts once."""
    def strings(rows) -> list[str]:
        return [str(r[0] if isinstance(r, (list, tuple)) else r).strip() for r in rows or []]

    def joined(rows) -> list[str]:
        """Lines of one wrapped paragraph (a speech bubble, a note) read as one text: each starts under the last,
        at the same left edge."""
        out, last = [], None
        for r in rows or []:
            if isinstance(r, (list, tuple)) and len(r) >= 5:
                t, x0, _x1, y0, y1 = str(r[0]).strip(), *map(float, r[1:5])
                if last is not None and abs(x0 - last[0]) < 0.25 and 0 <= last[1] - y1 < 0.45:
                    out[-1] = out[-1] + " " + t
                else:
                    out.append(t)
                last = (x0, y0)
            else:
                out.append(str(r[0] if isinstance(r, (list, tuple)) else r).strip())
                last = None
        return out
    old = strings(before)
    fresh = [r for r in after or [] if (str(r[0] if isinstance(r, (list, tuple)) else r).strip()) not in old]
    new = [t for t in joined(fresh) if t]
    if not new:
        return None
    heard = _stems(spoken)

    def met(words: set[str]) -> bool:  # "var" meets "varia(nce)": one stem starts the other
        return any(w.startswith(h) or h.startswith(w) for w in words for h in heard if min(len(w), len(h)) >= 3)
    said_lower = " " + re.sub(r"[^a-z0-9]+", " ", spoken.lower()) + " "
    meaning = {}
    for n in notation or []:
        if isinstance(n, dict) and n.get("symbol"):
            meaning[re.sub(r"[\s{}_^$\\]", "", str(n["symbol"])).lower()] = str(n.get("meaning") or "")
    skip = {t.strip().lower() for t in titles if t}
    unsaid = []
    for t in dict.fromkeys(new):
        if t.lower() in skip:
            continue
        words = _stems(t)
        if words and "=" in t and len(words) <= 1:  # a short formula ("sum = 2", "Var(s) = d"): the fact checks'
            continue
        if words:
            if not met(words):
                unsaid.append(f'"{t}"')
            continue
        sym = re.sub(r"[\s{}_^$\\]", "", t).lower()
        if re.fullmatch(r"[a-z]\d?", sym) and sym in meaning:  # a symbol from the notation, e.g. "q" or "k1"
            letter_said = f" {sym[0]} " in said_lower or f" {sym} " in said_lower
            if not letter_said and not met(_stems(meaning[sym])):
                unsaid.append(f'"{t}" ({meaning[sym]})')
    if not unsaid:
        return None
    return (f"{', '.join(unsaid[:3])} {'is' if len(unsaid) == 1 else 'are'} on screen, but the narration has not said "
            f"{'it' if len(unsaid) == 1 else 'them'} by the end of this line: a viewer reads one thing and hears "
            "another. Label things with the narration's own words as it says them, show a symbol only once the "
            "narration has said what it stands for, or leave the label out")


def took_back(reply: str, closing: str) -> bool:
    """A model that thinks aloud may write a correction, check it again, find the original right after all and end
    on <ok/>: its last word counts, so a correction followed by <ok/> is not acted on."""
    ok = max(reply.rfind("<ok/>"), reply.rfind("<ok />"))
    return ok > reply.rfind(closing)


def clean_step(reply: str, k: int) -> str:
    """The code a model wrote for narration line k, as a block for the body of lesson(): starting with self.at(k),
    without echoed earlier lines, later lines, imports, the class around it or a return that would end the scene."""
    body = extract_tag(reply, "step")
    if body is None:
        try:
            body = extract_code(reply)
        except ParseError:
            body = reply
    body = strip_fences(body).replace("\t", "    ")
    if "def lesson(" in body:  # the whole class came back: keep the method body
        body = body.split("def lesson(", 1)[1].split("\n", 1)[-1]
    rows = [ln for ln in body.splitlines() if not _IMPORT.match(ln) and not ln.lstrip().startswith("class ")
            and not re.match(r"^\s*# --- line \d+\s*$", ln)]
    rows = _dedent(rows)
    starts = [i for i, ln in enumerate(rows) if (m := _AT.match(ln)) and int(m.group(1)) == k]
    if starts:
        rows = rows[starts[-1]:]
    for i, ln in enumerate(rows[1:], 1):
        m = _AT.match(ln)
        if m and int(m.group(1)) != k:
            rows = rows[:i]
            break
    rows = [ln for ln in rows if not re.match(r"^return\b", ln)]
    code = "\n".join(rows).strip("\n")
    if not starts:
        code = f"self.at({k})\n" + code
    return code.rstrip() + "\n"


class Studio:
    def __init__(self):
        self.lessons: dict[str, dict] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.side_tasks: set[asyncio.Task] = set()
        self.closing = False  # the app is shutting down: interrupted lessons continue at the next start

    # ------------------------------------------------------------------ storage
    @staticmethod
    def dir(lid: str) -> Path:
        if not re.fullmatch(r"[\w-]+", lid or ""):
            raise KeyError(lid)
        return config.lessons_dir() / lid

    def get(self, lid: str) -> dict:
        if lid not in self.lessons:
            data = read_json(self.dir(lid) / "lesson.json")
            if not data:
                raise KeyError(lid)
            self.lessons[lid] = data
        return self.lessons[lid]

    def save(self, lesson: dict) -> None:
        lesson["updated"] = time.time()
        write_json(self.dir(lesson["id"]) / "lesson.json", lesson)

    def list(self) -> list[dict]:
        out = []
        for f in config.lessons_dir().glob("*/lesson.json"):
            try:
                lesson = self.get(f.parent.name)
            except Exception:
                continue
            out.append(self.summary(lesson))
        return sorted(out, key=lambda x: x.get("created", 0), reverse=True)

    def summary(self, lesson: dict) -> dict:
        segs = lesson.get("segments") or []
        ready = [s for s in segs if s.get("state") == "ready"]
        poster = next((f"segments/{s['id']}/poster.jpg?v={s.get('version', 0)}" for s in ready), None)
        return {"id": lesson["id"], "title": lesson.get("title") or lesson.get("topic", "")[:80],
                "topic": lesson.get("topic", "")[:200], "status": lesson.get("status"), "engine": lesson.get("engine"),
                "created": lesson.get("created"), "segments": len(segs), "ready": len(ready),
                "duration": round(sum(s.get("duration", 0) for s in ready), 1), "poster": poster,
                "questions": len(lesson.get("asides") or [])}

    def _log(self, lesson: dict, msg: str, level: str = "info") -> None:
        entries = lesson.setdefault("log", [])
        entries.append({"t": round(time.time(), 1), "level": level, "msg": msg[:1500]})
        del entries[:-200]
        getattr(log, "warning" if level in ("warn", "error") else "info")("[%s] %s", lesson["id"], msg[:300])

    def _set(self, lesson: dict, **kw) -> None:
        lesson.update(kw)
        self.save(lesson)

    def _upd(self, lesson: dict, item: dict, **kw) -> None:
        item.update(kw)
        self.save(lesson)

    # ------------------------------------------------------------------ helpers
    def _llm(self, lesson: dict, role: str):
        # Retries (a slow or rate-limited model) show up in this lesson's Activity log instead of a silent wait.
        llm_base.on_retry.set(lambda msg: self._log(lesson, msg, "warn"))
        llm_base.on_usage.set(lambda u: self._count_usage(lesson, u))
        return get_llm(config.load(), role, override=(lesson.get("options") or {}).get("provider") or None)

    @staticmethod
    def _count_usage(lesson: dict, u: dict) -> None:
        """What the models used for this lesson, per model: calls, tokens (hidden reasoning on its own) and cost
        where the provider reports it. Kept with the lesson, so a slow or costly model choice shows in numbers."""
        m = lesson.setdefault("usage", {}).setdefault(u["model"], {"calls": 0, "in": 0, "out": 0, "reasoning": 0})
        m["calls"] += 1
        for k in ("in", "out", "reasoning"):
            m[k] += u[k]
        if u.get("cost") is not None:
            m["cost"] = round(m.get("cost", 0.0) + u["cost"], 6)

    @staticmethod
    def usage_text(lesson: dict) -> str:
        """The lesson's model use in one line, e.g. "qwen/qwen4-35b-a3b: 412 calls, 3.1M tokens in, 0.9M out
        (0.6M of it hidden reasoning), $0.31"."""
        def n(x: int) -> str:
            return f"{x / 1e6:.1f}M" if x >= 1e5 else f"{x / 1e3:.0f}k" if x >= 1e3 else str(x)
        parts = []
        for model, m in (lesson.get("usage") or {}).items():
            t = f"{model}: {m['calls']} calls, {n(m['in'])} tokens in, {n(m['out'])} out"
            if m.get("reasoning"):
                t += f" ({n(m['reasoning'])} of it hidden reasoning)"
            if m.get("cost") is not None:
                t += f", ${m['cost']:.2f}"
            parts.append(t)
        return "; ".join(parts)

    def _view(self, lesson: dict) -> dict:
        """The lesson as the prompts expect it: plan with the current list of segments."""
        plan = dict(lesson.get("plan") or {})
        plan["segments"] = [{k: s.get(k) for k in ("id", "title", "goal", "beats", "visual", "example",
                                                   "student_question", "seconds", "sources")}
                            for s in lesson.get("segments") or []]
        return {"plan": plan, "options": lesson.get("options") or {}}

    def _api(self, lesson: dict) -> str:
        engine = lesson.get("engine") or "manim"
        version = ""
        if engine == "manim":
            try:
                from importlib.metadata import version as v

                version = v("manim")
            except Exception:
                version = ""
        return P.engine_api(engine, manim_engine.latex_available(), version)

    def _memory(self, lesson: dict) -> str:
        items = lesson.get("memory") or []
        return "\n".join(f"- (during {m.get('clip')} at {m.get('t', 0):.0f}s) Q: {m['q']}  A: {m.get('a', '')}"
                         for m in items[-12:])

    def _style(self, lesson: dict) -> dict:
        return (lesson.get("plan") or {}).get("style") or {}

    def _tts_cfg(self, lesson: dict) -> dict:
        cfg = config.load()
        tts = dict(cfg.get("tts") or {})
        for k, v in ((lesson.get("options") or {}).get("voice") or {}).items():
            if v not in (None, ""):
                tts[k] = v
        return {**cfg, "tts": tts}

    def _find_clip(self, lesson: dict, clip_id: str) -> tuple[dict | None, str]:
        for s in lesson.get("segments") or []:
            if s["id"] == clip_id:
                return s, "segments"
        for a in lesson.get("asides") or []:
            if a["id"] == clip_id:
                return a, "asides"
        return None, ""

    def _track(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.side_tasks.add(task)
        task.add_done_callback(self.side_tasks.discard)
        return task

    # ------------------------------------------------------------------ lifecycle
    def create(self, topic: str, options: dict, files: list[Path] | None = None, urls: list[str] | None = None) -> dict:
        cfg = config.load()
        d = cfg.get("defaults") or {}
        opts = {"engine": d.get("engine", "auto"), "minutes": d.get("minutes", 5), "level": d.get("level", ""),
                "language": d.get("language", "English")}
        opts.update({k: v for k, v in (options or {}).items() if v not in (None, "")})
        lid = new_id()  # the time, then a random part: two lessons made in the same second stay apart
        while self.dir(lid).exists():
            lid = new_id()
        ldir = self.dir(lid)
        (ldir / "attachments").mkdir(parents=True, exist_ok=True)
        att = []
        for f in files or []:
            name = re.sub(r"[^\w.\- ]+", "_", Path(f).name)[:120] or "file"
            dst = ldir / "attachments" / name
            if Path(f).parent.name.startswith("upload-"):
                shutil.move(str(f), dst)  # temp upload: take it
            else:
                shutil.copy(f, dst)
            att.append({"name": name, "size": dst.stat().st_size})
        lesson = {"id": lid, "created": time.time(), "topic": (topic or "").strip(), "options": opts,
                  "status": "queued", "stage": "Waiting to start", "error": None, "title": "",
                  "attachments": att, "urls": [u.strip() for u in (urls or []) if u.strip()],
                  "engine": None, "plan": None, "segments": [], "asides": [], "memory": [], "adaptations": [],
                  "log": [], "export": None}
        self.lessons[lid] = lesson
        self.save(lesson)
        return lesson

    def start(self, lid: str) -> None:
        task = self.tasks.get(lid)
        if task and not task.done():
            return
        self.tasks[lid] = asyncio.create_task(self._run(lid))

    def resume_all(self) -> None:
        """Called at server start: continue lessons that were interrupted."""
        for f in config.lessons_dir().glob("*/lesson.json"):
            try:
                lesson = self.get(f.parent.name)
            except Exception:
                continue
            changed = False
            for s in lesson.get("segments") or []:
                if s.get("state") in BUSY_SEG:
                    s["state"] = "planned"
                    changed = True
                if s.pop("polishing", None):  # a layout fix cut short by the restart: the part stays as it was
                    changed = True
            for a in lesson.get("asides") or []:
                if a.get("state") not in ("ready", "failed"):
                    a["state"] = "thinking"
                    self._track(self._produce_aside(lesson["id"], a["id"]))
                    changed = True
            if lesson.get("export") and lesson["export"].get("state") == "running":
                lesson["export"] = {"state": "failed", "error": "Interrupted. Start the export again."}
                changed = True
            if changed:
                self.save(lesson)
            if lesson.get("status") in ACTIVE:
                self._log(lesson, "Resuming after restart")
                self.start(lesson["id"])

    async def stop(self, lid: str) -> None:
        task = self.tasks.get(lid)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        # A task cancelled before it began never reaches its own clean-up.
        try:
            lesson = self.get(lid)
        except KeyError:
            return
        if lesson.get("status") in ACTIVE:
            for s in lesson.get("segments") or []:
                if s.get("state") in BUSY_SEG:
                    s["state"] = "planned"
            self._set(lesson, status="stopped", stage="Stopped")

    async def delete(self, lid: str) -> None:
        await self.stop(lid)
        self.lessons.pop(lid, None)
        shutil.rmtree(self.dir(lid), ignore_errors=True)

    async def shutdown(self) -> None:
        self.closing = True
        for t in list(self.tasks.values()) + list(self.side_tasks):
            t.cancel()
        await asyncio.gather(*self.tasks.values(), *self.side_tasks, return_exceptions=True)
        await canvas_engine.get_renderer().close()
        from ..tts import WorkerBackend

        await WorkerBackend({}, "English").close()

    # ------------------------------------------------------------------ main run
    async def _run(self, lid: str) -> None:
        lesson = self.get(lid)
        try:
            if not lesson.get("plan"):
                sources_text, refs, images = await self._ingest(lesson)
                await self._research(lesson, sources_text)
                await self._plan(lesson, sources_text, refs, images)
            self._set(lesson, status="making", stage="Making the parts", error=None)
            while any(s.get("state") == "planned" for s in lesson["segments"]):
                await self._produce(lesson)  # loops again if a retry or an adapted plan added work meanwhile
            failed = [s for s in lesson["segments"] if s.get("state") == "failed"]
            if failed:
                self._set(lesson, status="partial", stage=f"{len(failed)} part(s) could not be made; you can try them again")
            else:
                self._set(lesson, status="ready", stage="Ready")
            used = self.usage_text(lesson)
            self._log(lesson, "Lesson finished" + (f". Model use so far: {used}" if used else ""))
            self.save(lesson)
        except asyncio.CancelledError:
            for s in lesson.get("segments") or []:
                if s.get("state") in BUSY_SEG:
                    s["state"] = "planned"
            if self.closing:  # not the learner's Stop: keep it active so the next start carries on
                self._log(lesson, "Paused while the app closes; it continues when the app starts again")
                self.save(lesson)
            else:
                self._set(lesson, status="stopped", stage="Stopped")
            raise
        except Exception as exc:  # noqa: BLE001 - shown to the user
            log.exception("lesson %s failed", lid)
            self._log(lesson, f"Failed: {friendly(exc)}", "error")
            self._set(lesson, status="failed", stage="Failed", error=friendly(exc))

    # ------------------------------------------------------------------ 1. read attachments
    async def _ingest(self, lesson: dict) -> tuple[str, list[str], list[Path]]:
        cfg = config.load()
        ldir = self.dir(lesson["id"])
        self._set(lesson, status="reading", stage="Reading attachments")
        sources: list[Source] = []
        topic = lesson.get("topic") or ""
        if len(topic) > 3000:  # a pasted lecture/notes
            sources.append(Source("pasted text", "text", [(f"pasted p.{i // 4000 + 1}", topic[i:i + 4000])
                                                          for i in range(0, len(topic), 4000)]))
            lesson["topic"] = "Explain the pasted material."
        for a in lesson.get("attachments") or []:
            path = ldir / "attachments" / a["name"]
            self._log(lesson, f"Reading {a['name']}")
            try:
                src = await asyncio.to_thread(extract_file, path, ldir / "pages", cfg)
                sources.append(src)
                if src.note:
                    self._log(lesson, f"{a['name']}: {src.note}", "warn")
            except Exception as exc:  # noqa: BLE001
                self._log(lesson, f"Could not read {a['name']}: {friendly(exc)}", "warn")
                a["error"] = friendly(exc)
        for url in lesson.get("urls") or []:
            self._log(lesson, f"Downloading {url}")
            try:
                got = await fetch_url(url, ldir / "attachments")
                if isinstance(got, Path):
                    sources.append(await asyncio.to_thread(extract_file, got, ldir / "pages", cfg))
                else:
                    sources.append(extract_html(got, url))
            except Exception as exc:  # noqa: BLE001
                self._log(lesson, f"Could not download {url}: {friendly(exc)}", "warn")
        sources = [s for s in sources if s.parts]
        write_json(ldir / "sources.json", [[ref, txt] for s in sources for ref, txt in s.parts])
        images = [im for s in sources for im in s.images][:8]
        if not sources:
            if lesson.get("attachments") or lesson.get("urls"):
                if not topic.strip():
                    raise ValueError("None of the attachments could be read, and no topic was given.")
            return "", [], images
        refs = references(sources)
        limit = int((cfg.get("ingest") or {}).get("max_source_chars", 120000))
        text, fits = pack(sources, limit)
        if fits:
            return text, refs, images
        digest_file = ldir / "digest.txt"
        if digest_file.exists():
            return digest_file.read_text(encoding="utf-8"), refs, images
        chunks = chunks_for_digest(sources)
        self._set(lesson, stage=f"Condensing {len(chunks)} parts of the material")
        llm = self._llm(lesson, "plan")
        done = 0

        async def digest(i: int, chunk: str) -> str:
            nonlocal done
            out = await llm.complete(P.system_prompt(), P.digest_prompt(chunk, i + 1, len(chunks)))
            done += 1
            self._set(lesson, stage=f"Condensing the material ({done}/{len(chunks)})")
            return out.strip()

        notes = await asyncio.gather(*[digest(i, c) for i, c in enumerate(chunks)])
        text = "\n\n".join(notes)
        digest_file.write_text(text, encoding="utf-8")
        return text, refs, images

    # ------------------------------------------------------------------ 1b. look the topic up
    def _wants_research(self, lesson: dict) -> bool:
        """The lesson's own choice; else Settings: on, off, or auto (on for a topic with nothing attached: with
        attachments, they are what the lesson teaches, and nothing about them is sent to a search engine)."""
        opt = (lesson.get("options") or {}).get("research")
        if isinstance(opt, bool):
            return opt
        if opt in ("on", "off"):
            return opt == "on"
        mode = str((config.load().get("research") or {}).get("mode") or "auto")
        if mode in ("on", "off"):
            return mode == "on"
        return not (lesson.get("attachments") or lesson.get("urls"))

    async def _research(self, lesson: dict, sources_text: str) -> None:
        if not self._wants_research(lesson) or (self.dir(lesson["id"]) / "research.json").exists():
            return
        rc = config.load().get("research") or {}
        opts = lesson.get("options") or {}
        self._set(lesson, status="reading", stage="Looking the topic up")
        llm = self._llm(lesson, "plan")
        try:
            got = await research.run(llm, lesson.get("topic") or "", opts.get("level") or "", opts.get("language") or "",
                                     rc, material=sources_text, note=lambda m, lv="info": self._log(lesson, m, lv))
        except research.SearchError as exc:
            self._log(lesson, f"Could not look the topic up ({headline(str(exc))}): the lesson is planned from what "
                      "the AI knows", "warn")
            return
        except Exception as exc:  # noqa: BLE001 - research helps; the lesson goes on without it
            self._log(lesson, f"Looking the topic up failed ({friendly(exc)}): the lesson is planned from what the "
                      "AI knows", "warn")
            return
        write_json(self.dir(lesson["id"]) / "research.json", got)
        lesson["research"] = {k: got[k] for k in ("sources", "queries", "tools", "backend")}
        read = sum(1 for x in got["sources"] if x.get("read"))
        if got["notes"]:
            self._log(lesson, f"Looked the topic up: {len(got['queries'])} search(es), {read} page(s) read, "
                      f"{len(got['tools'])} tool call(s); the notes cite {len(got['sources'])} source(s)")
        else:
            self._log(lesson, "Looked the topic up but found nothing worth noting", "warn")
        self.save(lesson)

    def _research_notes(self, lesson: dict) -> str:
        got = read_json(self.dir(lesson["id"]) / "research.json", None)
        return research.notes_block(got) if isinstance(got, dict) else ""

    # ------------------------------------------------------------------ 2. plan
    async def _plan(self, lesson: dict, sources_text: str, refs: list[str], images: list[Path]) -> None:
        engines = available_engines()
        if not engines:
            raise RuntimeError("No animation engine is installed. Install Manim (pip install manim) or "
                               "Playwright (pip install playwright) - see the README.")
        opts = lesson["options"]
        self._set(lesson, status="planning", stage="Planning the lesson")
        llm = self._llm(lesson, "plan")
        self._log(lesson, f"Planning with {llm.describe()}")
        prompt = P.plan_prompt(lesson.get("topic") or "", opts, engines, sources_text, refs,
                               research=self._research_notes(lesson))
        plan = None
        last_err = None
        for attempt in range(2):
            with llm_base.careful_calls():  # the plan's example is worked out here
                reply = await llm.complete(P.system_prompt(), prompt, images=images or None)
            (self.dir(lesson["id"]) / f"plan-reply-{attempt}.txt").write_text(reply, encoding="utf-8")
            try:
                plan = self._clean_plan(extract_json(reply), engines, opts)
                break
            except (ParseError, ValueError) as exc:
                last_err = exc
                prompt += (f"\n\nIMPORTANT: your previous reply could not be used ({exc}). "
                           "Reply with only the JSON object in a ```json fence.")
        if plan is None:
            raise RuntimeError(f"The AI did not return a usable lesson plan: {last_err}")
        self._canon_sources(plan, refs)
        await self._check_plan(lesson, llm, plan)
        missing = self._uncovered(plan, refs)
        if missing and P.full_coverage(opts, refs):
            await self._fill_gaps(lesson, llm, plan, refs, missing, engines, opts)
            missing = self._uncovered(plan, refs)
        if missing:
            shown = ", ".join(missing[:12]) + (f" and {len(missing) - 12} more" if len(missing) > 12 else "")
            self._log(lesson, f"No part teaches {shown}", "warn")
        segments = plan.pop("segments")
        for s in segments:
            s.update(state="planned", version=0)
        lesson.update(plan=plan, engine=plan["engine"], title=plan.get("title") or lesson.get("topic", "")[:80],
                      segments=segments)
        self._log(lesson, f"Plan: {len(segments)} segments, engine {plan['engine']}")
        self.save(lesson)

    async def _check_plan(self, lesson: dict, llm, plan: dict) -> None:
        """Work the example's numbers through once. Every part is written from them, so a slip here (a gradient of
        w^2 taken as w instead of 2w) would be repeated in every part, consistently, where no later check sees it."""
        segs = plan.get("segments") or []
        fields = ("example", "beats", "visual")
        example = {"hook": str(plan.get("hook") or ""), "board": str(plan.get("board") or ""),
                   "parts": [{"id": s["id"], **{k: s[k] for k in fields if s.get(k)}} for s in segs]}
        text = example["board"] + json.dumps([[s.get(k) for k in fields] for s in segs], ensure_ascii=False)
        if not re.search(r"\d", text):
            return  # no numbers to check
        self._set(lesson, stage="Checking the example's numbers")
        try:
            with llm_base.careful_calls():
                reply = await llm.complete(P.system_prompt(), P.plan_check_prompt(plan.get("title") or "", example))
        except Exception as exc:  # the check helps; the lesson goes on without it
            self._log(lesson, f"Could not check the plan's numbers ({headline(str(exc))})", "warn")
            return
        (self.dir(lesson["id"]) / "plan-check-reply.txt").write_text(reply, encoding="utf-8")
        if "```" not in reply:
            return
        try:
            fixed = extract_json(reply)
        except ParseError:
            return
        if not isinstance(fixed, dict):
            return
        fixed = plain_dashes_deep(fixed)
        changed = []
        for key, name in (("hook", "the hook"), ("board", "the board")):
            v = fixed.get(key)
            if isinstance(v, str) and v.strip() and example[key].strip() and v.strip() != example[key].strip():
                plan[key] = v.strip()
                changed.append(name)
        by_id = {str(p.get("id")): p for p in (fixed.get("parts") or fixed.get("segments") or []) if isinstance(p, dict)}
        for s in segs:
            new = by_id.get(s["id"]) or {}
            done = False
            for k in fields:
                v = new.get(k)
                ok = isinstance(v, str) if k != "beats" else (isinstance(v, list) and all(isinstance(b, str) for b in v))
                if ok and v and v != s.get(k):
                    s[k] = v.strip() if isinstance(v, str) else [b.strip() for b in v]
                    done = True
            if done:
                changed.append(s["id"])
        if changed:
            mistakes = re.search(r"<mistakes>(.*?)</mistakes>", reply, re.S)
            self._log(lesson, f"The plan's example was corrected ({', '.join(changed)})"
                      + (f": {headline(mistakes.group(1).strip().lstrip('-•* ').strip())}" if mistakes else ""))

    @staticmethod
    def _clean_plan(plan, engines: list[str], opts: dict) -> dict:
        if not isinstance(plan, dict):
            raise ValueError("the plan is not a JSON object")
        plan = plain_dashes_deep(plan)
        raw = plan.get("segments")
        if not isinstance(raw, list) or not raw:
            raise ValueError("the plan has no segments")
        forced = opts.get("engine")
        engine = forced if forced in engines else plan.get("engine")
        if engine not in engines:
            engine = engines[0]
        plan["engine"] = engine
        seen, segs = set(), []
        for i, s in enumerate(raw):
            if not isinstance(s, dict):
                continue
            sid = re.sub(r"[^\w-]", "", str(s.get("id") or f"s{i + 1}"))[:12] or f"s{i + 1}"
            while sid in seen or not sid[0].isalpha() or sid.startswith("q"):
                sid = f"s{i + 1}" if f"s{i + 1}" not in seen else f"s{i + 1}x{len(seen)}"
            seen.add(sid)
            try:
                secs = int(float(s.get("seconds") or 45))
            except (TypeError, ValueError):
                secs = 45
            beats = s.get("beats") or []
            srcs = s.get("sources") or []
            srcs = [srcs] if isinstance(srcs, str) else srcs if isinstance(srcs, list) else []
            segs.append({"id": sid, "title": str(s.get("title") or f"Part {i + 1}")[:120],
                         "goal": str(s.get("goal") or ""), "beats": [str(b) for b in beats] if isinstance(beats, list) else [str(beats)],
                         "visual": str(s.get("visual") or ""), "example": str(s.get("example") or ""),
                         "student_question": str(s.get("student_question") or ""),
                         "seconds": max(15, min(120, secs)),
                         "sources": [str(x) for x in srcs if x]})
        if not segs:
            raise ValueError("the plan has no usable segments")
        plan["segments"] = segs
        style = plan.get("style") if isinstance(plan.get("style"), dict) else {}
        colors = style.get("colors") if isinstance(style.get("colors"), dict) else {}
        style["colors"] = {str(k): v for k, v in colors.items() if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v)}
        for key in ("background", "ink"):
            if not (isinstance(style.get(key), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", style[key])):
                style.pop(key, None)
        plan["style"] = style
        if not isinstance(plan.get("notation"), list):
            plan["notation"] = []
        plan["board"] = str(plan.get("board") or "")[:600]
        terms = plan.get("terms") if isinstance(plan.get("terms"), list) else []
        plan["terms"] = [{"term": str(t.get("term", ""))[:60], "meaning": str(t.get("meaning", ""))[:200],
                          "explained_in": str(t.get("explained_in", ""))[:12]} for t in terms if isinstance(t, dict)][:40]
        return plan

    @staticmethod
    def _ref_resolver(refs: list[str]):
        """Map a reference tag as the AI wrote it ("[slides.pdf p.12]", "p.12", "Slides.pdf p. 12") to the real one."""
        def key(tag: str) -> str:
            return re.sub(r"[\[\]\s]", "", str(tag)).lower()

        exact = {key(r): r for r in refs}
        by_page: dict[str, list[str]] = {}
        for r in refs:
            m = re.search(r"p\.(\d+)$", key(r))
            if m:
                by_page.setdefault(m.group(1), []).append(r)

        def resolve(tag) -> str | None:
            k = key(tag)
            if k in exact:
                return exact[k]
            m = re.search(r"p(?:age)?\.?(\d+)$", k)
            hits = by_page.get(m.group(1), []) if m else []
            if len(hits) == 1:
                return hits[0]
            hits = [r for r in hits if key(r).endswith(k) or k.endswith(key(r))]
            return hits[0] if len(hits) == 1 else None

        return resolve

    def _canon_sources(self, plan: dict, refs: list[str]) -> None:
        """Write every segment's source tags exactly as the attachments name them, so excerpts can be found."""
        resolve = self._ref_resolver(refs)
        for s in plan.get("segments") or []:
            s["sources"] = list(dict.fromkeys(resolve(t) or t for t in s.get("sources") or []))

    def _uncovered(self, plan: dict, refs: list[str]) -> list[str]:
        """Source pages that no segment teaches (by its sources, or by the plan's coverage list)."""
        resolve = self._ref_resolver(refs)
        ids = {s["id"] for s in plan.get("segments") or []}
        covered = {resolve(t) for s in plan.get("segments") or [] for t in s.get("sources") or []}
        for c in plan.get("coverage") or []:
            if isinstance(c, dict) and str(c.get("segment")) in ids:
                covered.add(resolve(c.get("source", "")))
        return [r for r in refs if r not in covered]

    async def _fill_gaps(self, lesson: dict, llm, plan: dict, refs: list[str], missing: list[str], engines: list[str],
                         opts: dict) -> None:
        """Ask for extra segments that teach the source pages the plan skipped, and put them in story order."""
        self._log(lesson, f"The plan skips {len(missing)} source page(s); asking for parts that teach them")
        parts = {r: t for r, t in read_json(self.dir(lesson["id"]) / "sources.json", []) or []}
        text = "\n\n".join(f"[{r}]\n{(parts.get(r) or '').strip()}" for r in missing)[:40000]
        try:
            reply = await llm.complete(P.system_prompt(), P.plan_gaps_prompt(plan, text, opts))
            (self.dir(lesson["id"]) / "plan-gaps-reply.txt").write_text(reply, encoding="utf-8")
            data = extract_json(reply)
            raw = [s for s in (data.get("segments") or []) if isinstance(s, dict)] if isinstance(data, dict) else []
            new = self._clean_plan({"segments": raw}, engines, opts)["segments"] if raw else []
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the plan still works without the extra parts
            self._log(lesson, f"Could not add parts for the skipped pages: {friendly(exc)}", "warn")
            return
        resolve = self._ref_resolver(refs)
        segs = plan["segments"]
        ids = {s["id"] for s in segs}
        last_after: dict[str, str] = {}
        added = []
        for raw_seg, seg in zip(raw, new):
            seg["sources"] = list(dict.fromkeys(resolve(t) or t for t in seg["sources"]))
            if not any(resolve(t) in missing for t in seg["sources"]):
                continue  # only parts that teach something the plan skipped
            sid, n = seg["id"], 2  # already a valid id: only clashes with existing ones need fixing
            while sid in ids:
                sid, n = f"{seg['id']}-{n}", n + 1
            seg["id"] = sid
            ids.add(sid)
            anchor = str(raw_seg.get("after") or "")
            order = [s["id"] for s in segs]
            if anchor in order:
                idx = order.index(last_after.get(anchor, anchor)) + 1
                last_after[anchor] = sid
            else:
                idx = max(len(segs) - 1, 0)  # unknown place: before the closing segment
            segs.insert(idx, seg)
            added.append(sid)
        cov = plan.get("coverage") if isinstance(plan.get("coverage"), list) else []
        for c in (data.get("covered_by_existing") or []) if isinstance(data, dict) else []:
            if isinstance(c, dict) and str(c.get("segment")) in ids and resolve(c.get("source", "")) in missing:
                cov.append({"source": resolve(c["source"]), "segment": str(c["segment"])})
        plan["coverage"] = cov
        if added:
            self._log(lesson, f"Added {len(added)} part(s) for the skipped pages: {', '.join(added)}")

    # ------------------------------------------------------------------ 3. produce segments
    async def _produce(self, lesson: dict) -> None:
        cfg = config.load()
        n = max(1, int((cfg.get("render") or {}).get("parallel_segments", 2)))

        async def worker():
            while True:
                seg = next((s for s in lesson["segments"] if s.get("state") == "planned"), None)
                if seg is None:
                    if any(s.get("state") in BUSY_SEG for s in lesson["segments"]):
                        await asyncio.sleep(1)  # stay ready: a part retried meanwhile starts at once
                        continue
                    return
                seg["state"] = "writing"  # claim it before any await
                try:
                    await self._produce_segment(lesson, seg)
                except asyncio.CancelledError:
                    seg["state"] = "planned"
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.exception("segment %s failed", seg["id"])
                    self._log(lesson, f"Segment {seg['id']} failed: {friendly(exc)}", "error")
                    self._upd(lesson, seg, state="failed", error=friendly(exc), stage="")
                    if isinstance(exc, LLMError) and all(s.get("state") in ("failed", "planned") for s in lesson["segments"]):
                        # The model itself is unreachable (not logged in, no credit...). Stop early with its message.
                        raise

        tasks = [asyncio.create_task(worker()) for _ in range(n)]
        try:
            done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for t in done:
                if t.exception():
                    raise t.exception()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def _neighbours(self, lesson: dict, seg: dict) -> tuple[str, str]:
        segs = lesson["segments"]
        i = next(i for i, s in enumerate(segs) if s["id"] == seg["id"])

        def describe(s: dict) -> str:
            if s.get("lines"):
                return f"{s['title']}:\n" + " ".join(ln["text"] for ln in s["lines"])
            return f"{s['title']} (planned): {s.get('goal', '')}. Beats: " + "; ".join(s.get("beats") or [])

        prev = describe(segs[i - 1]) if i > 0 else ""
        nxt = describe(segs[i + 1]) if i + 1 < len(segs) else ""
        return prev, nxt

    def _excerpt(self, lesson: dict, seg: dict, limit: int = 14000) -> str:
        """The attachments' text this part teaches, and the notes from looking the topic up (kept apart by
        P.RESEARCH_SEP: the prompts show them as different things)."""
        refs = set(seg.get("sources") or [])
        out = ""
        if refs:
            parts = read_json(self.dir(lesson["id"]) / "sources.json", []) or []
            out = "\n\n".join(f"[{r}]\n{t}" for r, t in parts if r in refs)[:limit]
        notes = self._research_notes(lesson)
        return out + (P.RESEARCH_SEP + notes if notes else "")

    async def _write(self, lesson: dict, role: str, prompt: str, engine: str, images=None, urgent=False,
                     out_dir: Path | None = None) -> tuple[list[str], list[float], str, str]:
        llm = self._llm(lesson, role)
        last = None
        for attempt in range(2):
            reply = await llm.complete(P.system_prompt(), prompt, images=images, urgent=urgent)
            if out_dir:
                (out_dir / f"reply-{attempt}.txt").write_text(reply, encoding="utf-8")
            try:
                lines, pauses = parse_narration(reply)
                code = extract_code(reply)
                if engine == "manim" and "class Segment" not in code:
                    raise ParseError("the code must define class Segment(LessonScene)")
                if engine == "canvas" and not re.search(r"function\s+draw\s*\(|draw\s*=", code):
                    raise ParseError("the code must define function draw(t)")
                return lines, pauses, code, reply
            except ParseError as exc:
                last = exc
                prompt += (f"\n\nIMPORTANT: your previous reply could not be used ({exc}). Reply again with "
                           "exactly the requested blocks: <narration>...</narration> and <code>...</code>.")
        raise RuntimeError(f"The AI reply had the wrong format: {last}")

    async def _voice(self, lesson: dict, item: dict, lines: list[str], pauses: list[float], out_dir: Path):
        cfg = self._tts_cfg(lesson)
        language = (lesson.get("options") or {}).get("language") or "English"
        gap = float((cfg.get("tts") or {}).get("line_gap", 0.28))
        backend = get_backend(cfg, language)
        try:
            return await narrate(lines, out_dir, backend, gap, pauses)
        except Exception as exc:  # noqa: BLE001
            warn = f"Voice '{backend.name}' failed: {friendly(exc)}"
            self._log(lesson, warn, "warn")
            item.setdefault("warnings", []).append(warn)
        for name in ("edge", "silent"):
            if name == backend.name:
                continue
            try:
                fb = get_backend({**cfg, "tts": {**cfg["tts"], "backend": name, "voice": "", "reference": ""}}, language)
                result = await narrate(lines, out_dir, fb, gap, pauses)
                item.setdefault("warnings", []).append(f"Used the '{name}' voice instead.")
                return result
            except Exception as exc:  # noqa: BLE001
                self._log(lesson, f"Fallback voice '{name}' failed: {friendly(exc)}", "warn")
        raise RuntimeError("No voice backend worked. Check Settings > Voice.")

    async def _render(self, lesson: dict, item: dict, kind: str, code: str, lines: list[dict], duration: float,
                      out_dir: Path, audio: Path, frame: Path | None, urgent: bool = False) -> dict:
        """Render with up to ``max_repairs`` model fixes, then a plain fallback. Returns info about the result."""
        cfg = config.load()
        rcfg = cfg.get("render") or {}
        engine = lesson["engine"]
        max_repairs = int(rcfg.get("max_repairs", 2))
        attempts_dir = out_dir / "attempts"
        attempts_dir.mkdir(exist_ok=True)
        ext = "py" if engine == "manim" else "js"
        errors = []
        for attempt in range(max_repairs + 2):
            fallback = attempt == max_repairs + 1
            if fallback:
                title = item.get("title") or item.get("question") or (lesson.get("plan") or {}).get("title", "")
                code = (manim_engine.fallback_code(title) if engine == "manim" else canvas_engine.fallback_code(title))
                self._log(lesson, f"{item['id']}: using a simple fallback picture after {len(errors)} failed attempts", "warn")
            (attempts_dir / f"{attempt}.{ext}").write_text(code, encoding="utf-8")
            try:
                layout = await self._render_once(lesson, code, lines, duration, out_dir, audio, frame)
                (out_dir / f"code.{ext}").write_text(code, encoding="utf-8")
                return {"fallback": fallback, "attempts": attempt + 1, "errors": errors[-3:], "layout": layout}
            except (manim_engine.RenderError, canvas_engine.CanvasError, UnsafeCode, TimeoutError) as exc:
                err = friendly(exc)
                errors.append(err)
                (attempts_dir / f"{attempt}.error.txt").write_text(err, encoding="utf-8")
                self._log(lesson, f"{item['id']}: render attempt {attempt + 1} failed: {headline(err)}",
                          "warn")
                if fallback:
                    raise RuntimeError(f"Even the fallback scene failed to render: {err}") from exc
                if attempt >= max_repairs:
                    continue
                self._upd(lesson, item, stage=f"Fixing the animation (try {attempt + 2})")
                try:
                    reply = await self._llm(lesson, "fix").complete(
                        P.system_prompt(), P.repair_prompt(code, err, [ln["text"] for ln in lines], self._api(lesson)),
                        urgent=urgent)
                    code = extract_code(reply)
                except (ParseError, LLMError) as exc2:
                    errors.append(f"repair failed: {exc2}")
        raise RuntimeError("unreachable")

    async def _render_once(self, lesson: dict, code: str, lines: list[dict], duration: float, out_dir: Path,
                           audio: Path, frame: Path | None) -> list[str]:
        """Render (or check) the scene. Returns the layout problems the renderer measured."""
        cfg = config.load()
        rcfg = cfg.get("render") or {}
        style = self._style(lesson)
        if lesson["engine"] == "manim":
            picture = await manim_engine.render(code, out_dir, lines, duration, quality=rcfg.get("manim_quality", "m"),
                                                timeout=float(rcfg.get("timeout", 420)), style=style, frame_image=frame,
                                                sandbox=rcfg.get("sandbox", "local"),
                                                docker_image=rcfg.get("docker_image", "vtma-manim-sandbox"))
            await manim_engine.mux(picture, audio, out_dir / "clip.mp4")
            await asyncio.to_thread(extract_frame, out_dir / "clip.mp4", duration * 0.45, out_dir / "poster.jpg", 960)
            picture.unlink(missing_ok=True)
            return manim_engine.read_layout(out_dir)
        spec = {"lines": lines, "duration": duration, "style": style}
        renderer = canvas_engine.get_renderer(cfg.get("chromium_path") or "")
        result = await renderer.check(code, spec, out_dir, frame_png=frame)
        write_json(out_dir / "spec.json", spec)
        return list(result.get("layout") or [])

    async def _encode_audio(self, wav: Path, out: Path) -> None:
        code, _o, err = await arun([ffmpeg_exe(), "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a", "128k",
                                    "-movflags", "+faststart", str(out)], timeout=300)
        if code != 0:
            raise RuntimeError("ffmpeg could not encode audio: " + err.decode(errors="ignore")[-300:])

    async def _polish(self, lesson: dict, item: dict, code: str, lines: list[dict], duration: float, out_dir: Path,
                      audio: Path, layout: list[str] | None = None) -> None:
        """Layout review, run once the part is already playable: fix overlapping, cut-off or hidden text.

        Any model gets the problems the renderer measured; a vision model also sees a contact sheet.
        The fix renders in a staging folder and replaces the part only if it is no worse and the part was not
        redone or deleted meanwhile."""
        layout = list(layout or [])
        version, ext = item.get("version"), ("py" if lesson["engine"] == "manim" else "js")
        stage_dir = out_dir / "polish"

        def current() -> bool:
            return (self.lessons.get(lesson["id"]) is lesson and out_dir.exists()
                    and item.get("state") == "ready" and item.get("version") == version)

        try:
            llm = self._llm(lesson, "fix")
            sheet = out_dir / "sheet.jpg"
            if llm.supports_vision and lesson["engine"] == "manim":
                await asyncio.to_thread(contact_sheet, out_dir / "clip.mp4", sheet, 8, duration)
            image = llm.supports_vision and sheet.exists()
            if not (image or layout) or not current():
                return
            self._upd(lesson, item, polishing=True)
            reply = await llm.complete(P.system_prompt(), P.review_prompt(code, [ln["text"] for ln in lines], layout, image),
                                       images=[sheet] if image else None)
            if "<ok" in reply and "<code" not in reply:
                return
            new = extract_code(reply)
            shutil.rmtree(stage_dir, ignore_errors=True)
            stage_dir.mkdir(parents=True)
            after = await self._render_once(lesson, new, lines, duration, stage_dir, audio, None)
            if len(after) > len(layout):
                raise RuntimeError(f"the fix made the layout worse ({len(layout)} → {len(after)} measured problems)")
            if not current():
                return
            for name in ("clip.mp4", "poster.jpg", "sheet.jpg", "spec.json", "layout.json"):
                if (stage_dir / name).exists():
                    (stage_dir / name).replace(out_dir / name)
            (out_dir / f"code.{ext}").write_text(new, encoding="utf-8")
            item["version"] = int(version or 0) + 1
            self._log(lesson, f"{item['id']}: layout tidied" + (f" ({len(layout)} → {len(after)} measured problems)" if layout else ""))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the playable version stays
            if self.lessons.get(lesson["id"]) is lesson and out_dir.exists():
                self._log(lesson, f"{item['id']}: layout fix not kept ({friendly(exc)[:200]})", "warn")
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
            if item.pop("polishing", None) and self.lessons.get(lesson["id"]) is lesson and out_dir.exists():
                self.save(lesson)

    def _by_lines(self, lesson: dict) -> bool:
        """Build Chalkboard parts one narration line at a time (the default), not in one go."""
        return lesson.get("engine") == "manim" and (config.load().get("render") or {}).get("build", "lines") != "whole"

    async def _produce_segment(self, lesson: dict, seg: dict) -> None:
        engine = lesson["engine"]
        sdir = self.dir(lesson["id"]) / "segments" / seg["id"]
        sdir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        seg.pop("warnings", None)
        if self._by_lines(lesson):
            return await self._produce_by_lines(lesson, seg, sdir, t0)
        self._upd(lesson, seg, state="writing", stage="Writing narration and animation", error=None)
        prev, nxt = self._neighbours(lesson, seg)
        prompt = P.segment_prompt(self._view(lesson), seg, prev, nxt, self._memory(lesson), self._excerpt(lesson, seg),
                                  self._api(lesson))
        if seg.get("feedback"):
            prompt += ("\n\nThe learner watched an earlier version of this segment and asked for this change:\n"
                       f"<feedback>{seg['feedback']}</feedback>\nApply it.")
        lines, pauses, code, reply = await self._write(lesson, "write", prompt, engine, out_dir=sdir)
        lines, pauses, code, _notes = await self._check_facts(lesson, seg, lines, pauses, code, reply, sdir)
        self._upd(lesson, seg, state="voicing", stage=f"Recording {len(lines)} lines of narration")
        wav, timed, duration = await self._voice(lesson, seg, lines, pauses, sdir)
        if engine == "canvas":
            await self._encode_audio(wav, sdir / "audio.m4a")
        self._upd(lesson, seg, state="rendering", stage="Animating", lines=timed, duration=round(duration, 3))
        info = await self._render(lesson, seg, "segment", code, timed, duration, sdir, wav, None)
        self._upd(lesson, seg, state="ready", stage="", version=int(seg.get("version", 0)) + 1, fallback=info["fallback"],
                  attempts=info["attempts"], seconds_taken=round(time.time() - t0, 1))
        self._log(lesson, f"Segment {seg['id']} ready ({duration:.0f}s of video, took {time.time() - t0:.0f}s)")
        if (config.load().get("render") or {}).get("visual_review") and not info["fallback"]:
            final = (sdir / f"code.{'py' if engine == 'manim' else 'js'}").read_text(encoding="utf-8")
            self._track(self._polish(lesson, seg, final, timed, duration, sdir, wav, info.get("layout")))

    # ------------------------------------------------------------------ building a part one line at a time
    async def _produce_by_lines(self, lesson: dict, seg: dict, sdir: Path, t0: float) -> None:
        """Narration and storyboard first (checked and recorded), then the animation one narration line at a time:
        before each line the model sees the code so far and the measured screen, and every line is run and
        measured before the next one is written. A part interrupted half way continues where it stopped."""
        state = read_json(sdir / "build.json", {}) or {}
        wav = sdir / "narration.wav"
        if not (state.get("timed") and wav.exists()):
            for name in ("carry.pkl", "carry.json"):  # this part's board is being redone
                (sdir / name).unlink(missing_ok=True)
            self._upd(lesson, seg, state="writing", stage="Writing the narration and storyboard", error=None)
            board_start = await self._board_before(lesson, seg)
            self._upd(lesson, seg, stage="Writing the narration and storyboard")
            prev, nxt = self._neighbours(lesson, seg)
            prompt = P.script_prompt(self._view(lesson), seg, prev, nxt, self._memory(lesson),
                                     self._excerpt(lesson, seg), self._api(lesson), board_start)
            if seg.get("feedback"):
                prompt += ("\n\nThe learner watched an earlier version of this segment and asked for this change:\n"
                           f"<feedback>{seg['feedback']}</feedback>\nApply it.")
            lines, pauses, notes, layout, reply = await self._write_script(lesson, prompt, sdir)
            lines, pauses, notes = await self._check_clarity(lesson, seg, lines, pauses, notes, sdir)
            reply = f"<narration>\n{P.script_text(lines, pauses, notes)}\n</narration>"
            lines, pauses, _none, notes = await self._check_facts(lesson, seg, lines, pauses, None, reply, sdir, notes)
            self._upd(lesson, seg, state="voicing", stage=f"Recording {len(lines)} lines of narration")
            wav, timed, duration = await self._voice(lesson, seg, lines, pauses, sdir)
            state = {"timed": timed, "duration": duration, "notes": notes, "layout": layout, "steps": []}
            write_json(sdir / "build.json", state)
        elif state.get("steps"):
            self._log(lesson, f"{seg['id']}: continuing the animation at line {len(state['steps']) + 1}")
        timed, duration = state["timed"], float(state["duration"])
        self._upd(lesson, seg, state="rendering", stage="Animating line by line", lines=timed, duration=round(duration, 3))
        if "head" not in state:  # the board the previous part leaves: this part starts on it
            state["head"] = await self._board_in(lesson, seg, sdir, state)
            write_json(sdir / "build.json", state)
        code = await self._build_lines(lesson, seg, sdir, state)
        if (config.load().get("render") or {}).get("fact_check", True):
            # Two rounds at most: the second looks only at the lines redrawn after the first (they are new drawings
            # and can bring new mistakes); more could loop on a disputed point.
            while (done := int(state.get("screen_checks", 1 if state.get("screen_checked") else 0))) < SCREEN_CHECK_ROUNDS:
                redo = await self._check_screen(lesson, seg, sdir, state, since=int(state.get("screen_from", 0)))
                state["screen_checks"] = done + 1
                write_json(sdir / "build.json", state)
                if not redo:
                    break
                code = await self._build_lines(lesson, seg, sdir, state)
        await self._board_out(lesson, seg, sdir, state)
        self._upd(lesson, seg, stage="Rendering the finished part")
        info = await self._render(lesson, seg, "segment", code, timed, duration, sdir, wav, None)
        self._upd(lesson, seg, state="ready", stage="", version=int(seg.get("version", 0)) + 1, fallback=info["fallback"],
                  attempts=info["attempts"], seconds_taken=round(time.time() - t0, 1))
        (sdir / "build.json").replace(sdir / "build-done.json")
        left = len(info.get("layout") or [])
        self._log(lesson, f"Segment {seg['id']} ready ({duration:.0f}s of video, {len(timed)} lines built one by one, "
                          f"took {time.time() - t0:.0f}s" + (f", {left} layout problem(s) left" if left else "") + ")")
        # No whole-part layout pass afterwards: each line was already measured and fixed on its own, and rewriting
        # the whole part in one call could undo that (or drop an animation) without the measurements noticing.

    async def _write_script(self, lesson: dict, prompt: str, out_dir: Path
                            ) -> tuple[list[str], list[float], list[str], str, str]:
        llm = self._llm(lesson, "write")
        last = None
        for attempt in range(2):
            reply = await llm.complete(P.system_prompt(), prompt)
            (out_dir / f"script-{attempt}.txt").write_text(reply, encoding="utf-8")
            try:
                lines, pauses, notes = parse_script(reply)
                if sum(1 for n in notes if n) < max(1, len(lines) // 2):
                    raise ParseError('most spoken lines have no "> " storyboard line under them')
                return lines, pauses, notes, extract_tag(reply, "layout") or "", reply
            except ParseError as exc:
                last = exc
                prompt += (f"\n\nIMPORTANT: your previous reply could not be used ({exc}). Reply again with exactly "
                           "the requested blocks: <layout>...</layout> and <narration>...</narration>, with a \"> \" "
                           "storyboard line under every spoken line.")
        raise RuntimeError(f"The AI reply had the wrong format: {last}")

    def _probe_kw(self, lesson: dict, sdir: Path | None = None, state: dict | None = None) -> dict:
        rcfg = config.load().get("render") or {}
        kw = dict(timeout=min(240.0, float(rcfg.get("timeout", 420))), style=self._style(lesson),
                  sandbox=rcfg.get("sandbox", "local"), docker_image=rcfg.get("docker_image", "vtma-manim-sandbox"))
        if sdir is not None and state and state.get("head"):
            kw.update(head=state["head"], carry_in=sdir / manim_engine.CARRY_IN)
        return kw

    # ------------------------------------------------------------------ one board for the whole lesson
    def _prev_seg(self, lesson: dict, seg: dict) -> dict | None:
        segs = lesson.get("segments") or []
        i = next((i for i, s in enumerate(segs) if s["id"] == seg["id"]), 0)
        return segs[i - 1] if i > 0 else None

    async def _board_before(self, lesson: dict, seg: dict) -> str:
        """How the previous part ends, for this part's script: parts are scripted in order, so each one starts where
        the one before stops (the same picture, in the same place), instead of on a board of its own."""
        prev = self._prev_seg(lesson, seg)
        if prev is None:
            return "An empty board: this is the first part."
        pdir = self.dir(lesson["id"]) / "segments" / prev["id"]
        st: dict = {}
        for waited in range(0, 3600, 2):
            st = read_json(pdir / "build.json", None) or read_json(pdir / "build-done.json", None) or {}
            if st.get("timed") or prev.get("state") not in BUSY_SEG:
                break
            if waited == 0:
                self._upd(lesson, seg, stage=f"Waiting for part {prev['id']}'s script (each part starts where the last one ends)")
            await asyncio.sleep(2)
        timed, notes = st.get("timed") or prev.get("lines") or [], st.get("notes") or []
        if not timed:
            return ("Not known: the previous part has no script yet. Start on an empty board and bring in the lesson's "
                    "main picture as the board plan describes it.")
        tail = []
        for k in range(max(0, len(timed) - 3), len(timed)):
            tail.append(f"- {timed[k].get('text', '')}" + (f"\n> {notes[k]}" if k < len(notes) and notes[k] else ""))
        return ("The previous part ends with these lines. What their storyboard leaves on screen is on the board when "
                "this part starts (the named objects keep their names in the code):\n" + "\n".join(tail))

    async def _board_in(self, lesson: dict, seg: dict, sdir: Path, state: dict) -> str:
        """Bring in the board the previous part left (once it is animated). Returns the opening line that brings it
        back, or "" to start on an empty board."""
        dst = sdir / manim_engine.CARRY_IN
        dst.unlink(missing_ok=True)
        prev = self._prev_seg(lesson, seg)
        if prev is None or lesson.get("engine") != "manim":
            return ""
        pdir = self.dir(lesson["id"]) / "segments" / prev["id"]
        for waited in range(0, 4 * 3600, 3):
            if (pdir / "carry.pkl").exists() or prev.get("state") not in BUSY_SEG:
                break
            if waited == 0:
                self._upd(lesson, seg, stage=f"Waiting for part {prev['id']} to finish its board (this part starts on it)")
            await asyncio.sleep(3)
        if not (pdir / "carry.pkl").exists():
            return ""
        shutil.copy(pdir / "carry.pkl", dst)
        board = [e for e in read_json(pdir / "carry.json", []) or [] if isinstance(e, dict)]
        names, column = [e["name"] for e in board if e.get("name")], any(e.get("column") for e in board)
        head = manim_engine.carried_line(names, column)
        if not head:
            dst.unlink(missing_ok=True)
            return ""
        test = await manim_engine.probe(["self.at(0)"], sdir / "probe", state["timed"], float(state["duration"]),
                                        **{**self._probe_kw(lesson), "head": head, "carry_in": dst})
        if test.get("error"):
            self._log(lesson, f"{seg['id']}: could not start on the previous part's board ({headline(str(test['error']))}); "
                              "starting on an empty board", "warn")
            dst.unlink(missing_ok=True)
            return ""
        self._log(lesson, f"{seg['id']}: starts on the board part {prev['id']} left ({', '.join(names[:8] + (['the working column'] if column else []))})")
        return head

    async def _board_out(self, lesson: dict, seg: dict, sdir: Path, state: dict) -> None:
        """Keep this part's final board for the next part (only Chalkboard parts built line by line have one)."""
        segs = lesson.get("segments") or []
        if not segs or segs[-1]["id"] == seg["id"] or not state.get("steps"):
            return
        self._upd(lesson, seg, stage="Keeping the board for the next part")
        got = await manim_engine.probe(list(state["steps"]), sdir / "probe", state["timed"], float(state["duration"]),
                                       carry_out=True, **self._probe_kw(lesson, sdir, state))
        if got.get("carry"):
            shutil.copy(got["carry"], sdir / "carry.pkl")
            src = Path(got["carry"]).with_suffix(".json")
            if src.exists():
                shutil.copy(src, sdir / "carry.json")
        else:
            self._log(lesson, f"{seg['id']}: the board could not be kept for the next part"
                              + (f" ({headline(str(got['error']))})" if got.get("error") else ""), "warn")
        shutil.rmtree(sdir / "probe", ignore_errors=True)

    async def _check_clarity(self, lesson: dict, seg: dict, lines: list[str], pauses: list[float], notes: list[str],
                             sdir: Path) -> tuple[list[str], list[float], list[str]]:
        """The script read by a beginner before it is recorded: a word used before it is explained, a skipped step,
        an "it" with nothing on screen to point at. Rewritten where they would get lost; anything unusable keeps it."""
        if not (config.load().get("render") or {}).get("clarity_check", True):
            return lines, pauses, notes
        self._upd(lesson, seg, stage="Reading the script as a beginner")
        prev, _nxt = self._neighbours(lesson, seg)

        def words(ls: list[str]) -> int:
            return sum(len(x.split()) for x in ls)

        def parse(out: str):
            new = parse_script(out)
            if not (max(1, len(lines) // 2) <= len(new[0]) <= int(len(lines) * 1.6) + 2):
                raise ParseError(f"the rewrite has {len(new[0])} lines for {len(lines)}")
            if sum(1 for x in new[2] if x) < sum(1 for x in notes if x) / 2:
                raise ParseError("the rewrite dropped the storyboard")
            return new

        limit = int(1.35 * words(lines) + 20)
        try:
            llm = self._llm(lesson, "write")
            ask = P.clarity_prompt(self._view(lesson), seg, prev, P.script_text(lines, pauses, notes))
            out = await llm.complete(P.system_prompt(), ask)
            (sdir / "clarity-reply.txt").write_text(out, encoding="utf-8")
            if "<narration" not in out or took_back(out, "</narration>"):
                return lines, pauses, notes
            new_lines, new_pauses, new_notes = parse(out)
            if words(new_lines) > limit:
                # A model that explains well often explains at length (Qwen does): once more, within the room.
                out = await llm.complete(P.system_prompt(), ask + P.clarity_shorter(words(new_lines), limit,
                                                                                    words(lines)))
                (sdir / "clarity-reply-2.txt").write_text(out, encoding="utf-8")
                if "<narration" not in out or took_back(out, "</narration>"):
                    return lines, pauses, notes
                new_lines, new_pauses, new_notes = parse(out)
                if words(new_lines) > limit:
                    raise ParseError("the rewrite is much longer than the script")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the script is kept
            self._log(lesson, f"{seg['id']}: beginner's read skipped ({friendly(exc)[:160]})", "warn")
            return lines, pauses, notes
        found = [m.strip(" -*") for m in (extract_tag(out, "problems") or "").splitlines() if m.strip(" -*")]
        self._log(lesson, f"{seg['id']}: the beginner's read made {len(found) or 'some'} place(s) clearer"
                  + (f": {found[0][:160]}" if found else ""))
        return new_lines, new_pauses, new_notes

    async def _check_screen(self, lesson: dict, seg: dict, sdir: Path, state: dict, since: int = 0) -> bool:
        """Accuracy check of what the finished animation actually writes on screen (the storyboard was checked
        before, but the animation can still chain facts into a false equation or drop a sign). A wrong line goes
        back into the storyboard as a correction and the part is redrawn from that line. True if it must be.
        Lines before ``since`` were checked in an earlier round and are not judged again."""
        timed, steps = state["timed"], list(state.get("steps") or [])
        if len(steps) < len(timed):
            return False
        screens = (list(state.get("screens") or []) + [""] * len(timed))[:len(timed)]
        for k, screen in enumerate(screens):  # lines built by an older version kept no (or only a shortened) list
            if not isinstance(screen, list):
                got = await manim_engine.probe(steps[:k + 1], sdir / "probe", timed,
                                               float(state["duration"]), **self._probe_kw(lesson, sdir, state))
                if not got.get("error"):
                    screens[k] = got.get("texts") or str(got.get("screen") or "")
        state["screens"] = screens
        rows, seen, before = [], set(), []
        for k, (ln, screen) in enumerate(zip(timed, screens)):
            now = _screen_texts(screen)
            texts = [t for t in now if t not in seen]
            seen.update(now)
            rows.append((k, ln.get("text", ""), texts, [t for t in before if t not in now]))
            before = now
        if not any(r[2] for r in rows):
            return False
        self._upd(lesson, seg, stage="Checking the formulas on screen")
        try:
            with llm_base.careful_calls():
                out = await self._llm(lesson, "write").complete(
                    P.system_prompt(), P.screen_check_prompt(seg, self._excerpt(lesson, seg), rows, since,
                                                              str((lesson.get("plan") or {}).get("board") or "")))
            (sdir / ("screen-check-reply.txt" if not since else f"screen-check-reply-from-{since}.txt")).write_text(
                out, encoding="utf-8")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the animation stays as built
            self._log(lesson, f"{seg['id']}: on-screen accuracy check skipped ({friendly(exc)[:160]})", "warn")
            return False
        fixes: dict[int, str] = {}
        if "</fix>" in out and took_back(out, "</fix>"):
            self._log(lesson, f"{seg['id']}: the on-screen check took its corrections back (it ended on <ok/>)")
            return False
        for num, text in re.findall(r'<fix\s+line="?(\d+)"?\s*>(.*?)</fix>', out, re.S):
            if since <= int(num) < len(timed) and text.strip():
                fixes.setdefault(int(num), " ".join(text.split())[:600])
        if not fixes:
            return False
        notes = list(state.get("notes") or [])
        notes += [""] * (len(timed) - len(notes))
        for k, text in fixes.items():
            notes[k] = (notes[k] + " " if notes[k] else "") + f"{CORRECTION} {text}"
        first = min(fixes)
        steps = list(state["steps"])[:first]
        last = {"screen": "The board is empty: this is the first line.", "problems": []}
        if steps:
            last = await manim_engine.probe(steps, sdir / "probe", timed, float(state["duration"]),
                                            **self._probe_kw(lesson, sdir, state))
            if last.get("error"):
                return False
        state.update(notes=notes, steps=steps, screens=screens[:first], last=last, screen_from=first)
        write_json(sdir / "build.json", state)
        self._log(lesson, f"{seg['id']}: the on-screen check found {len(fixes)} wrong line(s) "
                          f"({fixes[first][:140]}); redrawing from line {first + 1}", "warn")
        return True

    async def _build_lines(self, lesson: dict, seg: dict, sdir: Path, state: dict) -> str:
        """Write, run and measure the scene one narration line at a time. Returns the whole scene's code."""
        rcfg = config.load().get("render") or {}
        tries = 1 + max(0, int(rcfg.get("step_fixes", 2)))
        timed, notes, layout = state["timed"], list(state.get("notes") or []), str(state.get("layout") or "")
        duration = float(state["duration"])
        steps: list[str] = list(state.get("steps") or [])
        last: dict = state.get("last") or {"screen": "The board is empty: this is the first line.", "problems": []}
        view, api = self._view(lesson), self._api(lesson)
        step_dir = sdir / "steps"
        step_dir.mkdir(exist_ok=True)
        probe_kw = self._probe_kw(lesson, sdir, state)
        head = str(state.get("head") or "")
        if head and not steps and not state.get("last"):  # line 0 starts on the previous part's board: show it
            first = await manim_engine.probe([], sdir / "probe", timed, duration, **probe_kw)
            if not first.get("error"):
                last = {"screen": first.get("screen", ""), "problems": [], "image": first.get("image")}
        screens: list = list(state.get("screens") or [])
        screens = (screens + [""] * len(steps))[:len(steps)]  # one per built line (older builds kept none)
        n = len(timed)
        english = str((lesson.get("options") or {}).get("language") or "English").lower().startswith("english")
        for k in range(len(steps), n):
            self._upd(lesson, seg, stage=f"Animating line {k + 1} of {n}")
            before = Path(last["image"]) if last.get("image") and Path(last["image"]).exists() else None
            best: tuple[str, dict] | None = None
            attempt, shown = "", before
            for t in range(tries):
                llm = self._llm(lesson, "write" if t == 0 else "fix")
                image = shown if llm.supports_vision and shown else None
                prompt = P.step_prompt(view, seg, k, timed, notes, layout, manim_engine.assemble(steps, head=head),
                                       last.get("screen", ""), (last.get("problems") or []) + (last.get("inherited") or []),
                                       api, image is not None, attempt)
                reply = await llm.complete(P.system_prompt(), prompt, images=[image] if image else None)
                (step_dir / f"{k:02d}-{t}.txt").write_text(reply, encoding="utf-8")
                chunk = clean_step(reply, k)
                result = await manim_engine.probe([*steps, chunk], sdir / "probe", timed, duration, **probe_kw)
                miss = None if result.get("error") else unshown_value(timed[k]["text"], result.get("texts") or [], english,
                                                                        result.get("seen"))
                if miss:
                    result = {**result, "problems": [*(result.get("problems") or []), miss],
                              "count": int(result.get("count") or 0) + 1}
                odd = None if result.get("error") or not english else unsaid_label(
                    " ".join(str(x.get("text") or "") for x in timed[:k + 1]), last.get("texts") or [],
                    result.get("texts") or [], (lesson.get("plan") or {}).get("notation"), (lesson.get("title"), seg.get("title")))
                if odd:
                    result = {**result, "problems": [*(result.get("problems") or []), odd],
                              "count": int(result.get("count") or 0) + 1}
                if result.get("image"):
                    keep = step_dir / f"{k:02d}-{t}.png"
                    shutil.move(result["image"], keep)
                    result["image"] = str(keep)
                (step_dir / f"{k:02d}-{t}.json").write_text(
                    json.dumps({"code": chunk, **result}, ensure_ascii=False, indent=1), encoding="utf-8")
                if best is None or result.get("count", 10**6) < best[1].get("count", 10**6):
                    best = (chunk, result)
                if not result.get("count"):
                    break
                attempt = P.step_attempt(chunk, result, bool(result.get("image")) and llm.supports_vision, last=t == tries - 2)
                shown = Path(result["image"]) if result.get("image") else before
            chunk, result = best
            if result.get("error"):
                warn = f"line {k + 1}: the animation kept failing ({headline(str(result['error']))}), so nothing new is drawn on it"
                self._log(lesson, f"{seg['id']}: {warn}", "warn")
                seg.setdefault("warnings", []).append(warn)
                chunk = f"self.at({k})"
                result = await manim_engine.probe([*steps, chunk], sdir / "probe", timed, duration, **probe_kw)
                if result.get("error"):
                    raise RuntimeError(f"The animation broke at line {k + 1}: {result['error']}")
            elif result.get("count"):
                problems = (result.get("problems") or []) + (result.get("during") or []) + (result.get("timing") or [])
                self._log(lesson, f"{seg['id']}: line {k + 1} kept with {len(problems)} measured problem(s) after {tries} "
                                  f"tries: {problems[0][:160] if problems else ''}", "warn")
            steps.append(chunk)
            screens.append(result.get("texts") or str(result.get("screen") or ""))  # what the on-screen check reads
            last = result
            state.update(steps=steps, last=result, screens=screens)
            write_json(sdir / "build.json", state)
        shutil.rmtree(sdir / "probe", ignore_errors=True)
        return manim_engine.assemble(steps, head=head)

    async def _check_facts(self, lesson: dict, seg: dict, lines: list[str], pauses: list[float], code: str | None,
                           reply: str, sdir: Path, notes: list[str] | None = None
                           ) -> tuple[list[str], list[float], str | None, list[str]]:
        """Accuracy check before recording: the model recomputes its numbers and checks formulas and claims
        against the source. A corrected version replaces the draft; anything unusable keeps the draft. A correction
        is checked once more (``render.fact_check_rounds``, 2 by default): a mid-size model's fix of a broken example
        is often broken itself. ``code`` is None when the part is built line by line: then the storyboard notes are
        checked instead."""
        notes = list(notes or [])
        if not (config.load().get("render") or {}).get("fact_check", True):
            return lines, pauses, code, notes
        rounds = max(1, int((config.load().get("render") or {}).get("fact_check_rounds", 2)))
        for k in range(rounds):
            changed, lines, pauses, code, notes, reply = await self._check_facts_once(
                lesson, seg, lines, pauses, code, reply, sdir, notes, k)
            if not changed:
                break
        return lines, pauses, code, notes

    async def _check_facts_once(self, lesson: dict, seg: dict, lines: list[str], pauses: list[float], code: str | None,
                                reply: str, sdir: Path, notes: list[str], k: int):
        self._upd(lesson, seg, stage="Checking facts and numbers" + (" again" if k else ""))
        narration = extract_tag(reply, "narration") or "\n".join(f"- {ln}" for ln in lines)
        prompt = P.fact_check_prompt(seg, self._excerpt(lesson, seg), narration, code,
                                     str((lesson.get("plan") or {}).get("board") or ""))
        same = (False, lines, pauses, code, notes, reply)
        try:
            with llm_base.careful_calls():
                out = await self._llm(lesson, "write").complete(P.system_prompt(), prompt)
            (sdir / ("check-reply.txt" if not k else f"check-reply-{k + 1}.txt")).write_text(out, encoding="utf-8")
            if ("<narration" not in out or (code is not None and "<code" not in out)
                    or took_back(out, "</code>" if code is not None else "</narration>")):
                return same  # <ok/> (perhaps after second thoughts), or nothing usable
            new_lines, new_pauses, new_notes = parse_script(out)
            if len(new_lines) < max(1, len(lines) // 2):
                raise ParseError("the corrected narration is cut short")
            if code is None:
                new_code = None
                if sum(1 for x in new_notes if x) < sum(1 for x in notes if x) / 2:  # the storyboard was dropped
                    new_notes = notes if len(new_lines) == len(lines) else [""] * len(new_lines)
            else:
                new_notes = notes
                new_code = extract_code(out)
                if lesson["engine"] == "manim" and "class Segment" not in new_code:
                    raise ParseError("the corrected code has no class Segment")
                if lesson["engine"] == "canvas" and not re.search(r"function\s+draw\s*\(|draw\s*=", new_code):
                    raise ParseError("the corrected code has no draw function")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the draft is kept
            self._log(lesson, f"{seg['id']}: accuracy check skipped ({friendly(exc)[:160]})", "warn")
            return same
        found = [m.strip(" -*") for m in (extract_tag(out, "mistakes") or "").splitlines() if m.strip(" -*")]
        self._log(lesson, f"{seg['id']}: accuracy check{' (again)' if k else ''} corrected {len(found) or 'some'} "
                  "mistake(s)" + (f": {found[0][:160]}" if found else ""))
        return True, new_lines, new_pauses, new_code, new_notes, out

    # ------------------------------------------------------------------ retry / feedback
    def retry(self, lid: str, sid: str, feedback: str = "", keep_narration: bool = False) -> dict:
        lesson = self.get(lid)
        seg, kind = self._find_clip(lesson, sid)
        if not seg:
            raise KeyError(sid)
        if kind == "asides":
            if seg.get("state") not in ("ready", "failed"):
                raise ValueError("This answer is still being made.")
            self._upd(lesson, seg, state="thinking", stage="Starting again", error=None)
            self._track(self._produce_aside(lid, sid))
            return seg
        if seg.get("state") in BUSY_SEG:
            raise ValueError("This segment is being made right now.")
        if feedback:
            seg["feedback"] = feedback.strip()[:1000]
        sdir = self.dir(lid) / "segments" / sid
        done = sdir / "build-done.json"
        if keep_narration and self._by_lines(lesson) and done.exists() and (sdir / "narration.wav").exists():
            # Same words and recording, new animation: the line-by-line build starts again from its first line.
            state = json.loads(done.read_text(encoding="utf-8"))
            state["steps"] = []
            for key in ("last", "screens", "screen_checked", "screen_checks", "screen_from", "head"):
                state.pop(key, None)  # "head": it starts again on the board the part before it leaves now
            for name in ("carry.pkl", "carry.json", manim_engine.CARRY_IN):
                (sdir / name).unlink(missing_ok=True)
            # Corrections from the old drawing's on-screen check described that drawing: the new one is checked anew.
            state["notes"] = [re.sub(r"\s*" + re.escape(CORRECTION) + r".*", "", n or "", flags=re.S)
                              for n in state.get("notes") or []]
            shutil.rmtree(sdir / "steps", ignore_errors=True)
            write_json(sdir / "build.json", state)
            self._log(lesson, f"{sid}: redoing the animation with the same narration")
        elif feedback or seg.get("state") != "failed":  # a part that failed half way continues; anything else starts over
            (sdir / "build.json").unlink(missing_ok=True)
        self._upd(lesson, seg, state="planned", error=None, stage="Waiting")
        if lesson.get("plan"):
            if lesson.get("status") not in ACTIVE:
                self._set(lesson, status="making", stage="Making the parts")
            self.start(lid)
        return seg

    # ------------------------------------------------------------------ 4. questions (asides)
    async def ask(self, lid: str, clip_id: str, t: float, question: str, frame: bytes | None = None) -> dict:
        lesson = self.get(lid)
        clip, kind = self._find_clip(lesson, clip_id)
        if not clip or clip.get("state") != "ready":
            raise ValueError("You can only ask about a part that has finished rendering.")
        question = (question or "").strip()
        if not question:
            raise ValueError("Type or say a question first.")
        n = len(lesson.get("asides") or []) + 1
        existing = {a["id"] for a in lesson.get("asides") or []}
        while f"q{n}" in existing:
            n += 1
        aid = f"q{n}"
        lines = clip.get("lines") or []
        t = max(0.0, min(float(t), float(clip.get("duration") or 0)))
        idx = line_at(lines, t) if lines else 0
        if lines and t <= lines[idx]["end"] + 0.05:
            resume_t = max(0.0, lines[idx]["start"] - 0.15)  # replay the sentence that was interrupted
        else:
            resume_t = t
        adir = self.dir(lid) / "asides" / aid
        adir.mkdir(parents=True, exist_ok=True)
        if frame:
            try:
                await asyncio.to_thread(self._save_frame, frame, adir / "frame.png")
            except Exception as exc:  # noqa: BLE001
                log.warning("could not decode the paused frame: %s", exc)
        segment_id = clip.get("segment", clip_id) if kind == "asides" else clip_id
        aside = {"id": aid, "clip": clip_id, "segment": segment_id, "parent": clip_id if kind == "asides" else None,
                 "t": round(t, 3), "line": idx, "resume_t": round(resume_t, 3), "question": question[:2000],
                 "state": "thinking", "stage": "Thinking about your question", "created": time.time(), "version": 0,
                 "title": question[:80]}
        lesson.setdefault("asides", []).append(aside)
        self._log(lesson, f"Question at {clip_id} {t:.1f}s: {question[:200]}")
        self.save(lesson)
        self._track(self._produce_aside(lid, aid))
        return aside

    @staticmethod
    def _save_frame(data: bytes, out: Path) -> None:
        from PIL import Image

        im = Image.open(io.BytesIO(data)).convert("RGB")
        if im.size != (1920, 1080):
            im = im.resize((1920, 1080))
        im.save(out)

    async def _server_frame(self, lesson: dict, clip: dict, kind: str, t: float, out: Path) -> Path | None:
        cdir = self.dir(lesson["id"]) / kind / clip["id"]
        t = max(0.0, min(t, float(clip.get("duration") or 0) - 0.1))
        try:
            if lesson["engine"] == "manim":
                await asyncio.to_thread(extract_frame, cdir / "clip.mp4", t, out, 1920)
            else:
                code = (cdir / "code.js").read_text(encoding="utf-8")
                spec = read_json(cdir / "spec.json", {})
                parent_frame = cdir / "frame.png"
                await canvas_engine.get_renderer(config.load().get("chromium_path") or "").snapshot(
                    code, spec, t, out, parent_frame if parent_frame.exists() else None)
            return out
        except Exception as exc:  # noqa: BLE001
            log.warning("could not grab the paused frame: %s", exc)
            return None

    async def _produce_aside(self, lid: str, aid: str) -> None:
        lesson = self.get(lid)
        aside = next(a for a in lesson["asides"] if a["id"] == aid)
        adir = self.dir(lid) / "asides" / aid
        adir.mkdir(parents=True, exist_ok=True)
        engine = lesson["engine"]
        try:
            clip, kind = self._find_clip(lesson, aside["clip"])
            if not clip:
                raise RuntimeError("The part of the lesson this question was about no longer exists.")
            frame = adir / "frame.png"
            if not frame.exists():
                await self._server_frame(lesson, clip, kind, aside["t"], frame)
            frame_ok = frame.exists()
            cdir = self.dir(lid) / kind / clip["id"]
            code_file = cdir / f"code.{'py' if engine == 'manim' else 'js'}"
            clip_code = code_file.read_text(encoding="utf-8") if code_file.exists() else ""
            llm = self._llm(lesson, "ask")
            self._upd(lesson, aside, state="writing", stage="Thinking about your question", error=None)
            prompt = P.aside_prompt(self._view(lesson), clip, aside["t"], aside["line"], aside["question"], clip_code,
                                    self._memory(lesson), self._api(lesson), engine,
                                    has_frame_image=frame_ok and llm.supports_vision)
            lines, pauses, code, reply = await self._write(lesson, "ask", prompt, engine,
                                                           images=[frame] if frame_ok else None, urgent=True,
                                                           out_dir=adir)
            summary = (extract_tag(reply, "summary") or "").strip()[:600]
            self._upd(lesson, aside, state="voicing", stage="Recording the answer", summary=summary)
            wav, timed, duration = await self._voice(lesson, aside, lines, pauses, adir)
            if engine == "canvas":
                await self._encode_audio(wav, adir / "audio.m4a")
            self._upd(lesson, aside, state="rendering", stage="Drawing the answer", lines=timed, duration=round(duration, 3))
            info = await self._render(lesson, aside, "aside", code, timed, duration, adir, wav,
                                      frame if frame_ok else None, urgent=True)
            self._upd(lesson, aside, state="ready", stage="", version=int(aside.get("version", 0)) + 1,
                      fallback=info["fallback"], has_frame=frame_ok)
            lesson.setdefault("memory", []).append({"q": aside["question"], "a": summary, "clip": aside["clip"],
                                                    "t": aside["t"], "aside": aid})
            self._log(lesson, f"Answer {aid} ready ({duration:.0f}s)")
            self.save(lesson)
            if (config.load().get("render") or {}).get("adapt_plan", True):
                self._track(self._adapt(lid, aid))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("aside %s failed", aid)
            self._log(lesson, f"Answer {aid} failed: {friendly(exc)}", "error")
            self._upd(lesson, aside, state="failed", stage="", error=friendly(exc))

    # ------------------------------------------------------------------ 5. adapt the rest of the lesson
    async def _adapt(self, lid: str, aid: str) -> None:
        lesson = self.get(lid)
        segs = lesson.get("segments") or []
        k = len(segs)
        while k > 0 and segs[k - 1].get("state") == "planned":
            k -= 1
        remaining = segs[k:]
        if not remaining:
            return
        aside = next(a for a in lesson["asides"] if a["id"] == aid)
        view = self._view(lesson)["plan"]["segments"][k:]
        try:
            reply = await self._llm(lesson, "plan").complete(
                P.system_prompt(), P.adapt_prompt(lesson, aside["question"], aside.get("summary", ""),
                                                  self._memory(lesson), view))
            data = extract_json(reply)
        except Exception as exc:  # noqa: BLE001 - adapting is optional
            self._log(lesson, f"Could not adapt the plan: {friendly(exc)[:200]}", "warn")
            return
        if not isinstance(data, dict) or not data.get("changed") or not data.get("segments"):
            return
        # Segments may have started while the model was thinking: only replace those still untouched.
        segs = lesson["segments"]
        k = len(segs)
        while k > 0 and segs[k - 1].get("state") == "planned":
            k -= 1
        try:
            clean = self._clean_plan({"segments": data["segments"], "engine": lesson["engine"]}, [lesson["engine"]], {})
        except ValueError:
            return
        taken = {s["id"] for s in segs[:k]}
        new = []
        for s in clean["segments"]:
            if s["id"] in taken:
                continue
            old = next((o for o in segs[k:] if o["id"] == s["id"]), None)
            s.update(state="planned", version=0)
            if old and old.get("feedback"):
                s["feedback"] = old["feedback"]
            new.append(s)
        if not new:
            return
        lesson["segments"] = segs[:k] + new
        note = str(data.get("note") or "The rest of the lesson was adjusted to your question.")[:400]
        lesson.setdefault("adaptations", []).append({"after": aid, "note": note, "t": time.time()})
        self._log(lesson, f"Adapted the plan after {aid}: {note}")
        self.save(lesson)
        if lesson.get("status") not in ACTIVE:
            self._set(lesson, status="making", stage="Making the parts")
        self.start(lid)
