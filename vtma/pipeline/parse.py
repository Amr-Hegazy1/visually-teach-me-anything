"""Robust parsing of model replies (tags, fenced code, JSON)."""

from __future__ import annotations

import json
import re


class ParseError(ValueError):
    pass


def extract_tag(text: str, tag: str) -> str | None:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(rf"<{tag}>(.*)", text, re.S | re.I)  # unterminated (output cut short)
    if m:
        body = m.group(1)
        nxt = re.search(r"\n<(narration|code|summary)>", body)
        return (body[: nxt.start()] if nxt else body).strip()
    return None


def strip_fences(code: str) -> str:
    code = code.strip()
    m = re.match(r"^```[\w+-]*\s*\n(.*?)\n?```\s*$", code, re.S)
    if m:
        return m.group(1)
    if code.startswith("```"):
        code = re.sub(r"^```[\w+-]*\s*\n?", "", code)
        code = re.sub(r"\n?```\s*$", "", code)
    return code


def extract_code(text: str) -> str:
    code = extract_tag(text, "code")
    if code is None:
        blocks = re.findall(r"```(?:python|py|javascript|js)?\s*\n(.*?)```", text, re.S)
        if not blocks:
            raise ParseError("No <code> block in the reply.")
        code = max(blocks, key=len)
    return strip_fences(code).strip() + "\n"


def parse_narration(text: str) -> tuple[list[str], list[float]]:
    """Returns (lines, pauses) where pauses[i] is extra silence after line i."""
    lines, pauses, _notes = parse_script(text)
    return lines, pauses


_STAGE = re.compile(r"^(?:(?:in|on|to) the (?:side|working) column\b|(?:storyboard|on screen|screen|visual)\s*:)", re.I)


def _bare(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


_DASH_RANGE = re.compile(r"(?<=[0-9A-Za-z])\s*[\u2013\u2014]\s*(?=[0-9]|[A-Za-z]\d)")
_DASH = re.compile(r"\s*(?:[\u2014\u2015]|(?<=\s)\u2013(?=\s)|(?<=\w)--(?=\w)|\s--\s)\s*")
_SPACED_HYPHEN = re.compile(r"(?<=[A-Za-z]{2})\s+-\s+(?=[A-Za-z]{2})")  # "word - word": a dash; "x - y" stays


def plain_dashes(text: str, spoken: bool = True) -> str:
    """Em and en dashes out of narration and on-screen words: "four\u2014every gap wider\u2014and" reads "four, every
    gap wider, and". A range between numbers ("3\u20135") becomes "3 to 5" when spoken and "3-5" on screen."""
    if not text or not any(c in text for c in "\u2013\u2014\u2015-"):
        return text
    s = _DASH_RANGE.sub(" to " if spoken else "-", text)
    s = _DASH.sub(", ", s)
    if spoken:
        s = _SPACED_HYPHEN.sub(", ", s)
    s = s.replace("\u2013", "-")
    s = re.sub(r"^\s*,\s*|\s*,\s*$", "", s)  # a dash that started or ended the line
    s = re.sub(r",\s*([,.;:!?])", r"\1", s)  # "wider\u2014." or "\u2014, " left a doubled mark
    s = re.sub(r"([:;])\s*,", r"\1", s)
    return re.sub(r"[ \t]{2,}", " ", s).strip() if s != text else s


def plain_dashes_deep(obj):
    """plain_dashes on every string of a parsed plan (titles, goals and beats are shown and spoken)."""
    if isinstance(obj, str):
        return plain_dashes(obj)
    if isinstance(obj, list):
        return [plain_dashes_deep(x) for x in obj]
    if isinstance(obj, dict):
        return {k: plain_dashes_deep(v) for k, v in obj.items()}
    return obj


def parse_script(text: str) -> tuple[list[str], list[float], list[str]]:
    """Returns (lines, pauses, notes). A line starting with ">" under a spoken line is its storyboard note: what is
    on screen while it is spoken. It is never spoken."""
    body = extract_tag(text, "narration")
    if body is None:
        raise ParseError("No <narration> block in the reply.")
    body = strip_fences(body)
    lines: list[str] = []
    pauses: list[float] = []
    notes: list[str] = []
    shown: set[str] = set()  # the storyboard lines, to catch one written again as a spoken line
    for raw in body.splitlines():
        s = raw.strip()
        if not s:
            continue
        note = re.match(r"^(?:[-*]\s*)?>\s*(.*)$", s)
        if note:
            shown.add(_bare(note.group(1)))
            if lines and note.group(1).strip():
                notes[-1] = (notes[-1] + " " + plain_dashes(note.group(1).strip(), spoken=False)).strip()
            continue
        m = re.fullmatch(r"[-*]?\s*[\(\[]\s*pause\s*([\d.]+)?\s*s?(?:econds?)?\s*[\)\]]\.?", s, re.I)
        if m:
            sec = float(m.group(1)) if m.group(1) else 1.5
            if lines:
                pauses[-1] += min(max(sec, 0.3), 6.0)
            continue
        s = re.sub(r"^(?:[-*•]\s+|\d+[.)]\s+)", "", s)
        s = re.sub(r"^(narrator|teacher|voice)\s*:\s*", "", s, flags=re.I).strip().strip('"')
        # Inline pause markers inside a line.
        pm = re.search(r"\s*[\(\[]\s*pause\s*([\d.]+)?\s*s?\s*[\)\]]\s*$", s, re.I)
        extra = 0.0
        if pm:
            extra = float(pm.group(1)) if pm.group(1) else 1.5
            s = s[: pm.start()].strip()
        s = plain_dashes(s)
        if not s:
            continue
        lines.append(s)
        pauses.append(extra)
        notes.append("")
    # A description of the screen written as a spoken line ("In the side column: ...", a storyboard line copied
    # without its ">") would be read aloud: it goes back to being the storyboard of the line before.
    keep_l, keep_p, keep_n = [], [], []
    for line, p, n in zip(lines, pauses, notes):
        if _bare(line) in shown or _STAGE.match(line):
            if keep_l:
                keep_p[-1] += p
                keep_n[-1] = (keep_n[-1] + " " + (n or line)).strip()
            continue
        keep_l.append(line)
        keep_p.append(p)
        keep_n.append(n)
    lines, pauses, notes = keep_l, keep_p, keep_n
    if not lines:
        raise ParseError("The narration block is empty.")
    # Split very long lines at sentence boundaries so captions and cues stay tight.
    out_l, out_p, out_n = [], [], []
    for line, p, n in zip(lines, pauses, notes):
        words = line.split()
        if len(words) > 40:
            parts = re.split(r"(?<=[.!?])\s+", line)
            buf = ""
            chunks = []
            for part in parts:
                if buf and len((buf + " " + part).split()) > 28:
                    chunks.append(buf)
                    buf = part
                else:
                    buf = (buf + " " + part).strip()
            if buf:
                chunks.append(buf)
            out_l.extend(chunks)
            out_p.extend([0.0] * (len(chunks) - 1) + [p])
            out_n.extend([n] + ["(the line above continues)" if n else ""] * (len(chunks) - 1))
        else:
            out_l.append(line)
            out_p.append(p)
            out_n.append(n)
    return out_l, out_p, out_n


def extract_json(text: str):
    m = re.search(r"```json\s*\n(.*?)```", text, re.S)
    candidates = [m.group(1)] if m else []
    candidates.append(text)
    for cand in candidates:
        cand = cand.strip()
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            pass
        dec = json.JSONDecoder()
        for i, ch in enumerate(cand):
            if ch in "{[":
                try:
                    obj, _ = dec.raw_decode(cand[i:])
                    return obj
                except json.JSONDecodeError:
                    continue
    raise ParseError("Could not find valid JSON in the reply.")
