from vtma.ingest import chunks_for_digest, extract_file, pack, references


def test_text_docx_pptx(tmp_path):
    md = tmp_path / "notes.md"
    md.write_text("# Photosynthesis\n\nLight + water + CO2 -> sugar + oxygen.\n" * 3)

    import docx
    d = docx.Document()
    d.add_heading("Cells", 1)
    d.add_paragraph("Mitochondria make ATP.")
    d.save(tmp_path / "cells.docx")

    from pptx import Presentation
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Newton's second law"
    s.placeholders[1].text = "F = m a"
    s.notes_slide.notes_text_frame.text = "Mention units."
    prs.save(tmp_path / "talk.pptx")

    cfg = {"ingest": {"pdf_page_images": 2}}
    sources = [extract_file(tmp_path / n, tmp_path / "pages", cfg) for n in ("notes.md", "cells.docx", "talk.pptx")]
    text, fits = pack(sources, 100000)
    assert fits
    assert "sugar" in text and "Mitochondria" in text and "F = m a" in text and "Mention units" in text
    refs = references(sources)
    assert any("talk.pptx" in r for r in refs) and any("cells.docx" in r for r in refs)
    chunks = chunks_for_digest(sources, size=200)
    assert len(chunks) >= 2 and all(c.startswith("[") for c in chunks)


def test_pdf(tmp_path):
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.write(tmp_path / "blank.pdf")
    src = extract_file(tmp_path / "blank.pdf", tmp_path / "pages", {"ingest": {"pdf_page_images": 2}})
    # a page without text is rendered to an image so a vision model can read it
    assert src.images and src.images[0].exists()


def test_latexit_equations_are_recovered():
    import base64
    import plistlib
    import struct
    import zlib

    from vtma.ingest import clean_pdf_text

    body = zlib.compress(plistlib.dumps({"source": "W_i \\mapsto W_i + U_i V_i^\\top", "preamble": "x"}, fmt=plistlib.FMT_BINARY))
    blob = base64.b64encode(struct.pack(">I", 999) + body).decode()
    wrapped = "\n".join(blob[i:i + 70] for i in range(0, len(blob), 70))
    page = f'LoRAs:\n<latexit sha1_base64="abc=">{wrapped}</latexit>\nW i\x00 7!'
    out = clean_pdf_text(page)
    assert "$W_i \\mapsto W_i + U_i V_i^\\top$" in out
    assert "latexit" not in out and "\x00" not in out
    # A blob that cannot be decoded is dropped instead of flooding the prompt with base64.
    junk = clean_pdf_text('a <latexit sha1_base64="x">' + "QUJD" * 30 + "</latexit> b")
    assert "QUJD" not in junk and junk.startswith("a") and junk.endswith("b")


def _text_pdf(path, text):
    """A one-page PDF with a line of real text."""
    stream = f"BT /F1 18 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


def test_pdf_page_that_pypdf_cannot_read_falls_back_to_pdfium(tmp_path, monkeypatch):
    import pypdf

    _text_pdf(tmp_path / "slides.pdf", "Metrics for alignment and uniformity")
    assert "alignment" in extract_file(tmp_path / "slides.pdf", tmp_path / "p", {}).text

    def broken(self, *a, **k):
        raise pypdf.errors.LimitReachedError("Read stream length of 112 exceeds maximum allowed length of 64.")

    monkeypatch.setattr(pypdf.PageObject, "extract_text", broken)
    src = extract_file(tmp_path / "slides.pdf", tmp_path / "p", {"ingest": {"pdf_page_images": 0}})
    assert src.parts == [("slides.pdf p.1", "Metrics for alignment and uniformity")]
