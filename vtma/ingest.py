"""Turn attachments (lecture slides, papers, notes, web pages, recordings) into teachable text.

Every chunk keeps a reference like ``[slides.pdf p.12]`` so the planner can map
each part of the source to a segment and nothing gets skipped.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import httpx

TEXT_EXT = {".txt", ".md", ".markdown", ".tex", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".py", ".js", ".ts",
            ".java", ".c", ".cpp", ".h", ".rs", ".go", ".rb", ".m", ".r", ".jl", ".sql", ".ipynb", ".bib", ".srt", ".vtt"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".mp4", ".mov", ".mkv", ".webm", ".avi"}


@dataclass
class Source:
    name: str
    kind: str
    parts: list[tuple[str, str]] = field(default_factory=list)  # (reference, text)
    images: list[Path] = field(default_factory=list)  # page renders / attached pictures for vision models
    note: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join(f"[{ref}]\n{txt.strip()}" for ref, txt in self.parts if txt.strip())


class _TextFromHTML(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "footer", "header", "svg", "form", "aside"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "pre", "blockquote"}

    def __init__(self):
        super().__init__()
        self.out: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "img":
            alt = dict(attrs).get("alt")
            if alt and not self.skip:
                self.out.append(f" [figure: {alt}] ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)

    def text(self) -> str:
        t = html.unescape("".join(self.out))
        t = re.sub(r"[ \t]+", " ", t)
        return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def html_to_text(raw: str) -> tuple[str, str]:
    p = _TextFromHTML()
    p.feed(raw)
    return p.title.strip(), p.text()


_LATEXIT = re.compile(r"<latexit\b[^>]*>([A-Za-z0-9+/=\s]*)</latexit>")
_LATEXIT_TAG = re.compile(r"</?latexit\b[^>]*>")
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/]{60,}={0,2}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _latexit_source(blob: str) -> str:
    """The LaTeX of one LaTeXiT equation, or "".

    Slides made in Keynote or PowerPoint with LaTeXiT carry each equation's source in the PDF text:
    base64 of a 4-byte length followed by a zlib-compressed property list whose "source" key is the LaTeX.
    """
    import base64
    import plistlib
    import zlib

    data = re.sub(r"\s", "", blob)
    try:
        raw = base64.b64decode(data + "=" * (-len(data) % 4))
        for body in (raw[4:], raw):
            try:
                info = plistlib.loads(zlib.decompress(body))
                break
            except Exception:
                info = None
        source = info.get("source") if isinstance(info, dict) else None
    except Exception:
        return ""
    if not isinstance(source, str) or not source.strip():
        return ""
    return " $" + " ".join(source.split()) + "$ "


def clean_pdf_text(txt: str) -> str:
    """Drop control characters, turn embedded equation blobs into readable $LaTeX$ and drop any that cannot be read."""
    txt = _CONTROL.sub("", txt)
    if "latexit" not in txt:
        return txt
    txt = _LATEXIT.sub(lambda m: _latexit_source(m.group(1)), txt)
    txt = _LATEXIT_TAG.sub("", txt)
    return _BASE64_RUN.sub("", txt)


def extract_pdf(path: Path, image_dir: Path | None, max_images: int) -> Source:
    from pypdf import PdfReader

    src = Source(path.name, "pdf")
    reader = PdfReader(str(path))
    pdfium_doc = None
    for i, page in enumerate(reader.pages, 1):
        try:
            txt = clean_pdf_text(page.extract_text() or "")
        except Exception:
            txt = ""
        if len(txt.strip()) < 20:
            # pypdf gives up on some pages (e.g. Keynote exports); pdfium often still reads them.
            try:
                if pdfium_doc is None:
                    import pypdfium2 as pdfium

                    pdfium_doc = pdfium.PdfDocument(str(path))
                other = clean_pdf_text(pdfium_doc[i - 1].get_textpage().get_text_range() or "")
                if len(other.strip()) > len(txt.strip()):
                    txt = other
            except Exception:
                pass
        src.parts.append((f"{path.name} p.{i}", txt))
    if image_dir and max_images > 0:
        try:
            import pypdfium2 as pdfium

            doc = pdfium.PdfDocument(str(path))
            n = len(doc)
            # Prefer pages with little extractable text (figures, equations, handwriting).
            order = sorted(range(n), key=lambda k: len(src.parts[k][1]) if k < len(src.parts) else 0)
            chosen = sorted(order[:max_images])
            image_dir.mkdir(parents=True, exist_ok=True)
            for k in chosen:
                img = doc[k].render(scale=1.1).to_pil()
                img.thumbnail((1280, 1280))
                out = image_dir / f"{path.stem}-p{k + 1:03d}.png"
                img.save(out)
                src.images.append(out)
        except Exception as exc:  # rendering is a bonus, never fatal
            src.note = f"page images unavailable: {exc}"
    empty = sum(1 for _, t in src.parts if len(t.strip()) < 20)
    if src.parts and empty > len(src.parts) * 0.6:
        src.note += " Most pages have no text layer (scanned?). Use a vision-capable model so page images are read."
    return src


def extract_pptx(path: Path) -> Source:
    from pptx import Presentation

    src = Source(path.name, "slides")
    prs = Presentation(str(path))
    for i, slide in enumerate(prs.slides, 1):
        lines = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    t = "".join(r.text for r in para.runs).strip()
                    if t:
                        lines.append(("  " * para.level) + "- " + t)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    lines.append(" | ".join(c.text.strip() for c in row.cells))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append("Speaker notes: " + notes)
        src.parts.append((f"{path.name} slide {i}", "\n".join(lines)))
    return src


def extract_docx(path: Path) -> Source:
    import docx

    src = Source(path.name, "document")
    d = docx.Document(str(path))
    buf, section, n = [], "start", 0
    for para in d.paragraphs:
        style = (para.style.name or "").lower() if para.style is not None else ""
        if style.startswith("heading") and buf:
            src.parts.append((f"{path.name} § {section}", "\n".join(buf)))
            buf, n = [], n + 1
        if style.startswith("heading"):
            section = para.text.strip()[:60] or f"part {n + 1}"
        if para.text.strip():
            buf.append(para.text)
    for t_i, table in enumerate(d.tables, 1):
        rows = [" | ".join(c.text.strip() for c in row.cells) for row in table.rows]
        src.parts.append((f"{path.name} table {t_i}", "\n".join(rows)))
    if buf:
        src.parts.append((f"{path.name} § {section}", "\n".join(buf)))
    return src


def extract_text_file(path: Path) -> Source:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix.lower() == ".ipynb":
        import json

        try:
            nb = json.loads(raw)
            raw = "\n\n".join("".join(c.get("source", [])) for c in nb.get("cells", []))
        except Exception:
            pass
    src = Source(path.name, "text")
    # Split long text into ~4000 character parts at blank lines so references stay useful.
    chunk, size, k = [], 0, 1
    for block in re.split(r"\n\s*\n", raw):
        chunk.append(block)
        size += len(block)
        if size > 4000:
            src.parts.append((f"{path.name} part {k}", "\n\n".join(chunk)))
            chunk, size, k = [], 0, k + 1
    if chunk:
        src.parts.append((f"{path.name} part {k}", "\n\n".join(chunk)))
    return src


def extract_html(path_or_text, name: str) -> Source:
    raw = path_or_text.read_text(encoding="utf-8", errors="ignore") if isinstance(path_or_text, Path) else path_or_text
    title, text = html_to_text(raw)
    src = Source(title or name, "web page")
    paras = text.split("\n\n")
    chunk, size, k = [], 0, 1
    for p in paras:
        chunk.append(p)
        size += len(p)
        if size > 4000:
            src.parts.append((f"{name} part {k}", "\n\n".join(chunk)))
            chunk, size, k = [], 0, k + 1
    if chunk:
        src.parts.append((f"{name} part {k}", "\n\n".join(chunk)))
    return src


def extract_audio(path: Path, cfg: dict) -> Source:
    from .stt import transcribe_file

    segments = transcribe_file(path, cfg, timestamps=True)
    src = Source(path.name, "recording")
    chunk, start = [], None
    for seg in segments:
        if start is None:
            start = seg["start"]
        chunk.append(seg["text"].strip())
        if seg["end"] - start > 120:
            src.parts.append((f"{path.name} {_mmss(start)}–{_mmss(seg['end'])}", " ".join(chunk)))
            chunk, start = [], None
    if chunk:
        src.parts.append((f"{path.name} {_mmss(start or 0)}–end", " ".join(chunk)))
    return src


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def extract_file(path: Path, image_dir: Path, cfg: dict) -> Source:
    ext = path.suffix.lower()
    max_images = int((cfg.get("ingest") or {}).get("pdf_page_images", 24))
    if ext == ".pdf":
        return extract_pdf(path, image_dir, max_images)
    if ext == ".pptx":
        return extract_pptx(path)
    if ext == ".docx":
        return extract_docx(path)
    if ext in {".html", ".htm"}:
        return extract_html(path, path.name)
    if ext in IMAGE_EXT:
        image_dir.mkdir(parents=True, exist_ok=True)
        from PIL import Image

        out = image_dir / (path.stem + ".png")
        im = Image.open(path)
        im.thumbnail((1600, 1600))
        im.convert("RGB").save(out)
        s = Source(path.name, "image", [(path.name, f"(picture attached: {path.name})")], [out])
        return s
    if ext in AUDIO_EXT:
        return extract_audio(path, cfg)
    if ext in TEXT_EXT or ext == "":
        return extract_text_file(path)
    if ext in {".ppt", ".doc", ".key", ".pages", ".odp", ".odt"}:
        raise ValueError(f"{path.name}: please export it as PDF (or .pptx/.docx) first.")
    # Last resort: try it as text.
    return extract_text_file(path)


async def fetch_url(url: str, dest_dir: Path) -> Path | str:
    """Download a URL. Returns a saved file path (pdf, images...) or the raw HTML text."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; visually-teach-me-anything)"}
    if re.match(r"https?://arxiv\.org/abs/", url):
        url = url.replace("/abs/", "/pdf/")
    async with httpx.AsyncClient(timeout=60, follow_redirects=True, headers=headers) as client:
        r = await client.get(url)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    dest_dir.mkdir(parents=True, exist_ok=True)
    if "pdf" in ctype or url.lower().endswith(".pdf"):
        name = re.sub(r"[^\w.-]+", "_", url.rstrip("/").split("/")[-1])[:60] or "download"
        out = dest_dir / (name if name.endswith(".pdf") else name + ".pdf")
        out.write_bytes(r.content)
        return out
    if ctype.startswith("image/"):
        out = dest_dir / ("image" + (".png" if "png" in ctype else ".jpg"))
        out.write_bytes(r.content)
        return out
    return r.text


def pack(sources: list[Source], limit: int) -> tuple[str, bool]:
    """Concatenate sources. Returns (text, fits_in_limit)."""
    text = "\n\n".join(f"===== SOURCE: {s.name} ({s.kind}) =====\n{s.text}" for s in sources)
    return text, len(text) <= limit


def chunks_for_digest(sources: list[Source], size: int = 28000) -> list[str]:
    out, buf, n = [], [], 0
    for s in sources:
        for ref, txt in s.parts:
            piece = f"[{ref}]\n{txt.strip()}"
            if n + len(piece) > size and buf:
                out.append("\n\n".join(buf))
                buf, n = [], 0
            buf.append(piece)
            n += len(piece)
    if buf:
        out.append("\n\n".join(buf))
    return out


def references(sources: list[Source]) -> list[str]:
    return [ref for s in sources for ref, txt in s.parts if txt.strip()]

