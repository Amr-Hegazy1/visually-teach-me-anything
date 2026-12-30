"""End-to-end with the offline demo model and the silent voice: plan, segments, a question, export."""
import asyncio

import pytest

from vtma.engines import canvas_engine, manim_engine
from vtma.pipeline.lesson import Studio, line_at


async def _wait(cond, timeout=300):
    t0 = asyncio.get_event_loop().time()
    while not cond():
        if asyncio.get_event_loop().time() - t0 > timeout:
            raise TimeoutError
        await asyncio.sleep(0.2)


async def _browser_ok():
    if not canvas_engine.playwright_available():
        return False
    try:
        await canvas_engine.get_renderer()._ensure()
        return True
    except Exception:
        return False


def test_line_at():
    lines = [{"start": 0.3, "end": 2}, {"start": 2.3, "end": 4}, {"start": 4.4, "end": 6}]
    assert line_at(lines, 0) == 0 and line_at(lines, 3) == 1 and line_at(lines, 9) == 2


@pytest.mark.parametrize("engine", ["manim", "canvas"])
async def test_full_lesson(engine, mock_config):
    if engine == "manim" and not manim_engine.available():
        pytest.skip("manim not installed")
    if engine == "canvas" and not await _browser_ok():
        pytest.skip("no headless browser")
    from vtma.export import run_export

    st = Studio()
    try:
        lesson = st.create("why bars grow", {"engine": engine, "minutes": 1})
        lid = lesson["id"]
        st.start(lid)
        await _wait(lambda: st.get(lid)["status"] in ("ready", "partial", "failed"))
        L = st.get(lid)
        assert L["status"] == "ready", L.get("error")
        assert L["engine"] == engine
        assert all(s["state"] == "ready" and s["duration"] > 5 for s in L["segments"])
        clip = "clip.mp4" if engine == "manim" else "code.js"
        assert (st.dir(lid) / "segments" / "s1" / clip).exists()

        aside = await st.ask(lid, "s2", 4.0, "Why is the third bar taller?")
        assert aside["resume_t"] <= 4.0
        await _wait(lambda: st.get(lid)["asides"][0]["state"] in ("ready", "failed"))
        a = st.get(lid)["asides"][0]
        assert a["state"] == "ready", a.get("error")
        assert a["has_frame"] and st.get(lid)["memory"]

        await run_export(st, lid, include_asides=True, high=False, resolution="720p")
        ex = st.get(lid)["export"]
        assert ex["state"] == "ready", ex
        assert (st.dir(lid) / ex["file"]).stat().st_size > 10_000
        assert "-->" in (st.dir(lid) / ex["captions"]).read_text()
    finally:
        await st.shutdown()


async def test_high_quality_export_renders_parts_in_parallel(mock_config):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    from vtma import config
    from vtma.export import run_export

    cfg = config.load()
    cfg["render"]["export_quality"] = "m"  # above the "l" preview, so every part is rendered again
    config.save(cfg)
    st = Studio()
    try:
        lid = st.create("x", {"engine": "manim", "minutes": 1})["id"]
        st.start(lid)
        await _wait(lambda: st.get(lid)["status"] in ("ready", "partial", "failed"))
        await run_export(st, lid, include_asides=False, high=True, resolution="720p")
        ex = st.get(lid)["export"]
        assert ex["state"] == "ready", ex
        segs = st.get(lid)["segments"]
        assert all((st.dir(lid) / "segments" / s["id"] / "export-m.mp4").exists() for s in segs)
        # a part that starts on the board the part before left is rendered on that board too
        assert any((st.dir(lid) / "segments" / s["id"] / manim_engine.CARRY_IN).exists() for s in segs[1:])
        assert not any("could not be rendered again" in e["msg"] for e in st.get(lid)["log"]), st.get(lid)["log"]
    finally:
        await st.shutdown()


async def test_closing_the_app_does_not_stop_a_lesson(mock_config):
    """Shutting the app down mid-lesson keeps the lesson active, so the next start carries on; Stop stops it."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    st = Studio()
    lid = st.create("x", {"engine": "manim", "minutes": 1})["id"]
    st.start(lid)
    await _wait(lambda: st.get(lid)["status"] == "making")
    await st.shutdown()
    assert Studio().get(lid)["status"] == "making"

    st2 = Studio()
    try:
        st2.resume_all()
        await _wait(lambda: st2.get(lid)["status"] == "making")
        await st2.stop(lid)
        assert st2.get(lid)["status"] == "stopped"
    finally:
        await st2.shutdown()


async def test_bad_code_falls_back(mock_config, monkeypatch):
    """Writing a part in one go: code that keeps failing ends in the plain fallback picture."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    from vtma import config
    from vtma.llm import mock

    cfg = config.load()
    cfg["render"]["build"] = "whole"
    config.save(cfg)
    monkeypatch.setattr(mock, "MANIM_SEGMENT", "class Segment(LessonScene):\n    def lesson(self):\n        import os\n")
    st = Studio()
    try:
        lid = st.create("x", {"engine": "manim", "minutes": 1})["id"]
        st.start(lid)
        await _wait(lambda: st.get(lid)["status"] in ("ready", "partial", "failed"))
        segs = st.get(lid)["segments"]
        assert all(s["state"] == "ready" and s["fallback"] for s in segs)
    finally:
        await st.shutdown()


async def test_visual_review_path(mock_config):
    """With a vision model and visual review on, segments are still produced (mock replies <ok/>)."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    from vtma import config

    cfg = config.load()
    cfg["providers"]["demo"]["vision"] = True
    cfg["render"]["visual_review"] = True
    cfg["render"]["build"] = "whole"  # parts built line by line are only reviewed when problems are left
    config.save(cfg)
    st = Studio()
    try:
        lid = st.create("x", {"engine": "manim", "minutes": 1})["id"]
        st.start(lid)
        await _wait(lambda: st.get(lid)["status"] in ("ready", "partial", "failed") and not st.side_tasks)
        assert st.get(lid)["status"] == "ready"
        assert (st.dir(lid) / "segments" / "s1" / "sheet.jpg").exists()
        assert not any(s.get("polishing") for s in st.get(lid)["segments"])
    finally:
        await st.shutdown()


async def test_canvas_layout_check(tmp_path):
    """The renderer measures where text lands and reports collisions, text off the frame and text under the captions."""
    if not await _browser_ok():
        pytest.skip("no browser for the canvas engine")
    spec = {"lines": [{"text": "One.", "start": 0.2, "end": 1.8}, {"text": "Two.", "start": 2.0, "end": 3.8}], "duration": 4.0}
    messy = """function draw(t) {
  sky('#0b1a3a', '#1d3b6e')
  text('blue light', 700, 400, 48, ice)
  text('peak to peak', 760, 404, 40, sun)
  text('far away label', 1900, 300, 48, coral)
  if (t > cue(1)) text('down in the captions', 960, 1050, 44, leaf)
}"""
    clean = """function draw(t) {
  sky('#0b1a3a', '#1d3b6e')
  text('blue light', 500, 400, 48, ice)
  text('peak to peak', 1300, 400, 40, sun)
}"""
    renderer = canvas_engine.get_renderer()
    try:
        issues = (await renderer.check(messy, spec, tmp_path / "a"))["layout"]
        text = "\n".join(issues)
        assert '"blue light" overlaps "peak to peak"' in text
        assert '"far away label" runs off the frame' in text
        assert '"down in the captions" sits in the caption strip' in text
        assert all(x.startswith("at ") for x in issues)
        assert (await renderer.check(clean, spec, tmp_path / "b"))["layout"] == []
    finally:
        await renderer.close()


async def test_manim_layout_check(tmp_path):
    """Chalkboard scenes are measured too: overlaps, tiny labels, small equations, off-frame and caption-strip text."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    lines = [{"text": "One.", "start": 0.2, "end": 1.4}, {"text": "Two.", "start": 1.5, "end": 2.6}]
    messy = """class Segment(LessonScene):
    def lesson(self):
        self.at(0)
        self.add(VGroup(T("blue light", size=40).move_to(LEFT), T("peak to peak", size=40).move_to(LEFT * 0.6 + UP * 0.05)))
        self.add(M("dx", size=48).scale(0.4).move_to(UP * 2), M("a", "+", "b", "=", "c", "+", "d").scale(0.6).move_to(UP * 3))
        self.add(T("far away label", size=36).move_to(RIGHT * 7.5))
        lab = T("network", size=36).move_to(LEFT * 4 + DOWN * 1.5)
        self.add(lab, Arrow(lab.get_center() + UP * 2, lab.get_center() + DOWN * 0.05, buff=0))
        box = Rectangle(width=3, height=2).move_to(RIGHT * 3 + DOWN * 1)
        self.add(box, T("parameters", size=32).move_to(box.get_bottom()))
        node = Circle(radius=0.5).move_to(LEFT * 5 + UP * 2.5)
        self.add(node, M("x", "=", "2", size=40).move_to(node))
        h = M("h", "=", "1.0", size=36).move_to(RIGHT * 2.5 + UP * 1.8)
        badge = M("-0.8", size=36).next_to(h, RIGHT, buff=0.1)
        self.add(h, badge, M("y", "=", "0.2", size=36).next_to(badge, RIGHT, buff=0.1))
        y5 = M("y", "=", "5", size=36).move_to(LEFT * 1.5 + DOWN * 1.2)
        self.add(y5, M("2", r"\\times", "0.5", size=36).next_to(y5, DOWN, buff=0.02))
        self.add(T("edge note", size=32).move_to(RIGHT * 6.1 + UP * 1.2))
        self.at(1)
        eq = M("x", "=", "1", size=40).move_to(DOWN * 3.6)
        self.play(Write(eq[0:2]), run_time=0.3)
        self.wait(0.5)
"""
    clean = """class Segment(LessonScene):
    def lesson(self):
        self.at(0)
        sq = shaded(Square(3), C.BLUE)
        self.play(DrawBorderThenFill(sq), Write(M("x", "=", "3", color=C.BLUE).next_to(sq, DOWN)), run_time=0.5)
        self.at(1)
        self.play(Write(M("x^2", "=", "9", size=60).next_to(sq, RIGHT, buff=0.8)), run_time=0.4)
        lab = T("side", size=40).next_to(sq, LEFT, buff=1.2)
        self.add(lab, Arrow(lab.get_right(), sq.get_left()), Line(sq.get_corner(UL), sq.get_corner(DR)))
        cell = Square(1.2).to_corner(UL, buff=0.8)
        self.add(cell, M("1", size=48).move_to(cell), T("inside", size=32).next_to(cell, DOWN, buff=0.2))
        d = M(r"\\frac{dL}{dy}", size=44).move_to(RIGHT * 3.5 + UP * 2.6)
        self.add(d, M("=", "-0.8", size=44).next_to(d, RIGHT, buff=0.1))  # one expression set in two pieces
"""
    for name, code in (("a", messy), ("b", clean)):
        await manim_engine.render(code, tmp_path / name, lines, 3.0, quality="l")
    text = "\n".join(manim_engine.read_layout(tmp_path / "a"))
    # two labels in one group overlap: moving the group would not part them, so it is reported (two separate
    # labels written over each other are moved apart by the runtime: tests/test_board.py)
    assert '"blue light" overlaps "peak to peak"' in text
    assert '"dx" (font size 19) is too small to read' in text
    assert "the equation \"a + b = c + d\" (font size 29) is small" in text
    assert '"far away label" runs off the frame' in text
    assert '"x =" sits in the caption strip' in text
    # an arrow through a label is reported (the arrow should end before it); a label a box outline runs through
    # is moved clear of it by the runtime, so nothing is left to report
    assert 'a line, arrow or shape outline runs through "network"' in text and '"parameters"' not in text
    assert '"x = 2" (in a circle) does not fit inside the shape' in text
    assert '"h = 1.0", "-0.8" and "y = 0.2" sit side by side with almost no room between them' in text
    assert '"y = 5"' in text and '"2 × 0.5"' in text and "almost touch" in text
    assert '"edge note" touches the edge of the frame' in text
    assert all(x.startswith("at ") for x in manim_engine.read_layout(tmp_path / "a"))
    assert manim_engine.read_layout(tmp_path / "b") == []


def test_review_prompt_lists_measured_problems():
    from vtma.pipeline import prompts as P

    with_image = P.review_prompt("CODE", ["a"], [], True)
    assert "contact sheet" in with_image and "Measured" not in with_image
    text_only = P.review_prompt("CODE", ["a"], ['at 1.0s: "x" overlaps "y"'], False)
    assert "No image is attached" in text_only and '- at 1.0s: "x" overlaps "y"' in text_only and "CODE" in text_only


class _ScriptedLLM:
    """Stands in for the model during a layout fix: replies with the code it was given."""

    supports_vision = False

    def __init__(self, reply: str):
        self.reply, self.prompts = reply, []

    async def complete(self, system, user, images=None, **kw):
        self.prompts.append(user)
        return self.reply


@pytest.mark.parametrize("better", [True, False])
async def test_layout_fix_runs_after_the_part_is_playable(better, mock_config, monkeypatch):
    """A measured layout problem is sent to the model; its fix replaces the part only if it is no worse."""
    if not await _browser_ok():
        pytest.skip("no headless browser")
    st = Studio()
    try:
        lid = st.create("why bars grow", {"engine": "canvas", "minutes": 1})["id"]
        st.start(lid)
        await _wait(lambda: st.get(lid)["status"] in ("ready", "partial", "failed") and not st.side_tasks)
        lesson = st.get(lid)
        seg = lesson["segments"][0]
        sdir = st.dir(lid) / "segments" / seg["id"]
        code = (sdir / "code.js").read_text()
        extra = ("\n// tidied\n" if better else
                 "\nconst _draw = draw\ndraw = t => { _draw(t); for (let i = 0; i < 4; i++) text('label ' + i, 900 + i * 9, 500, 48, sun) }\n")
        fake = _ScriptedLLM(f"<code>{code}{extra}</code>")
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        before = seg["version"]
        await st._polish(lesson, seg, code, seg["lines"], seg["duration"], sdir, sdir / "narration.wav",
                         ['at 1.0s: "a" overlaps "b"'])
        assert '- at 1.0s: "a" overlaps "b"' in fake.prompts[0]
        assert "polishing" not in seg and not (sdir / "polish").exists()
        now = (sdir / "code.js").read_text()
        if better:
            assert now.endswith("// tidied\n") and seg["version"] == before + 1
            assert "layout tidied (1 → 0 measured problems)" in st.get(lid)["log"][-1]["msg"]
        else:
            assert now == code and seg["version"] == before
            assert "layout fix not kept (the fix made the layout worse (1 →" in st.get(lid)["log"][-1]["msg"]
    finally:
        await st.shutdown()


class _SequenceLLM(_ScriptedLLM):
    """Replies with each scripted answer in turn."""

    def __init__(self, *replies: str):
        super().__init__("")
        self.replies = list(replies)

    def describe(self):
        return "scripted"

    async def complete(self, system, user, images=None, **kw):
        self.prompts.append(user)
        return self.replies.pop(0)


async def test_skipped_source_pages_get_their_own_parts(mock_config, monkeypatch):
    """In full-coverage mode, pages the plan leaves out are added as new parts in story order."""
    import json

    from vtma.util import write_json

    def seg(sid, pages):
        return {"id": sid, "title": sid, "goal": "g", "beats": ["b"], "visual": "v", "example": "e",
                "seconds": 40, "sources": [f"[notes.pdf p.{p}]" for p in pages]}

    plan = {"title": "T", "engine": "manim", "hook": "h", "segments": [seg("s1", [1]), seg("s2", [2]), seg("s3", [5])],
            "coverage": []}
    gaps = {"segments": [{**seg("s2", []), "after": "s2", "title": "metrics", "sources": ["p.3"]}],
            "covered_by_existing": [{"source": "notes.pdf p.4", "segment": "s3"}]}
    fake = _SequenceLLM(f"```json\n{json.dumps(plan)}\n```", f"```json\n{json.dumps(gaps)}\n```")
    st = Studio()
    try:
        lesson = st.create("", {"engine": "manim", "minutes": "full"})
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        refs = [f"notes.pdf p.{i}" for i in range(1, 6)]
        write_json(st.dir(lesson["id"]) / "sources.json", [[r, f"text of {r}"] for r in refs])
        await st._plan(lesson, "sources", refs, [])
        segs = lesson["segments"]
        assert [s["id"] for s in segs] == ["s1", "s2", "s2-2", "s3"]
        assert segs[2]["sources"] == ["notes.pdf p.3"] and segs[0]["sources"] == ["notes.pdf p.1"]
        assert "[notes.pdf p.3]\ntext of notes.pdf p.3" in fake.prompts[1] and "p.1]" not in fake.prompts[1]
        assert {"source": "notes.pdf p.4", "segment": "s3"} in lesson["plan"]["coverage"]
        msgs = [e["msg"] for e in st.get(lesson["id"])["log"]]
        assert any("skips 2 source page(s)" in m for m in msgs) and not any("No part teaches" in m for m in msgs)
        # Text from the source page reaches the writer of the new part.
        assert "text of notes.pdf p.3" in st._excerpt(lesson, segs[2])
    finally:
        await st.shutdown()


async def test_accuracy_check_corrects_the_draft_before_recording(mock_config, monkeypatch):
    draft = ("<narration>\n- With three bits, alpha is eight over seven.\n- That is about one point one four.\n</narration>\n"
             "<code>\nclass Segment(LessonScene):\n    def lesson(self):\n        self.add(M(r'\\alpha = 8/7'))\n</code>")
    fixed = ("<mistakes>\n- symmetric 3-bit scale is 8 / (2^2 - 1) = 8/3, not 8/7\n</mistakes>\n"
             "<narration>\n- With three bits, alpha is eight over three.\n- That is about two point six seven.\n</narration>\n"
             "<code>\nclass Segment(LessonScene):\n    def lesson(self):\n        self.add(M(r'\\alpha = 8/3'))\n</code>")
    st = Studio()
    try:
        lesson = st.create("quantization", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "T", "segments": []})
        seg = {"id": "s1", "title": "Scales", "goal": "choose alpha", "sources": []}
        lesson["segments"] = [seg]
        sdir = st.dir(lesson["id"]) / "segments" / "s1"
        sdir.mkdir(parents=True)
        lines, pauses = ["With three bits, alpha is eight over seven.", "That is about one point one four."], [0.0, 0.0]
        fake = _SequenceLLM(fixed, "<ok/>")
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        out = await st._check_facts(lesson, seg, lines, pauses, "class Segment: pass", draft, sdir)
        assert out[0] == ["With three bits, alpha is eight over three.", "That is about two point six seven."]
        assert "8/3" in out[2] and "TASK: fact_check" in fake.prompts[0] and "eight over seven" in fake.prompts[0]
        assert "corrected 1 mistake(s): symmetric 3-bit scale" in st.get(lesson["id"])["log"][-1]["msg"]
        # Nothing wrong: the draft is kept as it was.
        assert await st._check_facts(lesson, seg, lines, pauses, "code", draft, sdir) == (lines, pauses, "code", [])
    finally:
        await st.shutdown()


def test_error_headline_names_the_exception():
    from vtma.pipeline.lesson import headline

    boxed = ("Manim failed:\n│ ❱ 122 │   │   scene.render()  │\n│   123 │   except Exception:   │\n"
             "│ ❱  20 │   Line(a, b, color=C.MUTED) │\nAttributeError: type object 'Colors' has no attribute 'MUTED'")
    assert headline(boxed) == "AttributeError: type object 'Colors' has no attribute 'MUTED'"
    assert headline("Traceback (most recent call last):\n  File \"x\", line 1\nValueError: bad") == "ValueError: bad"
    assert headline("render timed out after 420s") == "render timed out after 420s"


def test_palette_tolerates_names_it_lacks(tmp_path, monkeypatch):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    import importlib.util

    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    monkeypatch.chdir(tmp_path)  # Manim caches rendered text under ./media
    spec = importlib.util.spec_from_file_location("vtma_manim_under_test", manim_engine.RUNTIME)
    vm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vm)
    assert vm.C.BLUE == "#58C4DD" and vm.C.MUTED == vm.MUTED and vm.C.INK == vm.INK
    assert vm.C.SOMETHING_ELSE == vm.INK
    assert len(vm.wrap("Why not just ignore the outlier?", 3.8, 30)) == 2  # a width in scene units, not characters

    # Arguments a Manim method doesn't take are dropped instead of failing the render; real mistakes still raise.
    a, b = vm.Dot(), vm.Dot()
    a.next_to(b, vm.RIGHT, font_size=30)
    assert a.get_center()[0] > b.get_center()[0]
    sq = vm.Square().scale(2, scale_tips=True)
    assert abs(sq.width - 4) < 1e-6
    vm.Write(vm.Square(), scale=2)
    with pytest.raises(TypeError):
        vm.Dot().next_to()

    # A bubble moved after says() gets its tail pointed back at the speaker when it is shown.
    student = vm.Student(vm.C.BLUE).move_to(vm.RIGHT * 5 + vm.DOWN * 2.5)
    talk = student.says("Why not turn both knobs the same?", width=20).next_to(student, vm.LEFT, buff=0.1)
    vm._aim_tails([talk])
    tip = talk[1].get_anchors()[1]
    assert talk[0].get_right()[0] - 0.01 <= tip[0] < student.get_left()[0] + 0.05


async def test_the_plans_example_is_worked_through_once(mock_config, monkeypatch):
    """A slip in the plan's numbers would be repeated by every part: it is corrected before any part is written."""
    import json

    def seg(sid, example, beats):
        return {"id": sid, "title": sid, "goal": "g", "beats": beats, "visual": "the ball rolls", "example": example,
                "seconds": 40, "sources": []}

    plan = {"title": "Downhill", "engine": "manim", "hook": "h", "board": "L = w_1^2 + w_2^2, the ball at (2, 2)",
            "segments": [seg("s1", "(2, 2): L = 8", ["the loss is 8"]),
                         seg("s2", "eta = 0.1: (2, 2) -> (1.8, 1.8), L = 6.48", ["the ball moves to (1.8, 1.8)"])]}
    check = ("<mistakes>\n- the gradient of w^2 is 2w: (4, 4) at (2, 2), so the step lands at (1.6, 1.6)\n</mistakes>\n"
             "```json\n" + json.dumps({"board": plan["board"], "parts": [
                 {"id": "s1", "example": "(2, 2): L = 8", "beats": ["the loss is 8"]},
                 {"id": "s2", "example": "eta = 0.1: (2, 2) -> (1.6, 1.6), L = 5.12",
                  "beats": ["the ball moves to (1.6, 1.6)"], "visual": "the ball rolls"}]}) + "\n```")
    fake = _SequenceLLM(f"```json\n{json.dumps(plan)}\n```", check)
    st = Studio()
    try:
        lesson = st.create("gradient descent", {"engine": "manim", "minutes": 2})
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        await st._plan(lesson, "", [], [])
        segs = lesson["segments"]
        assert segs[1]["example"] == "eta = 0.1: (2, 2) -> (1.6, 1.6), L = 5.12"
        assert segs[1]["beats"] == ["the ball moves to (1.6, 1.6)"] and segs[0]["example"] == "(2, 2): L = 8"
        assert '"example": "eta = 0.1: (2, 2) -> (1.8, 1.8), L = 6.48"' in fake.prompts[1]  # it was shown the plan
        msgs = [e["msg"] for e in st.get(lesson["id"])["log"]]
        assert any(m.startswith("The plan's example was corrected (s2): the gradient of w^2 is 2w") for m in msgs), msgs
    finally:
        await st.shutdown()


async def test_export_renders_a_part_on_the_board_the_part_before_left(mock_config, tmp_path):
    """A part that uses something from the part before (``net = self.carried("net")``) is rendered again on that
    board, not dropped back to its preview."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    import os
    import wave

    from vtma import config
    from vtma.export import _clip_video

    cfg = config.load()
    cfg["render"]["export_quality"] = "m"
    config.save(cfg)
    lines = [{"text": "a", "start": 0.0, "end": 1.0}]
    first = await manim_engine.probe(['self.at(0)\nnet = Network([["x"], ["y"]], values={"x": 2})\n'
                                      'self.place(net, "main")\nself.play(FadeIn(net), run_time=0.3)'],
                                     tmp_path / "a", lines, 1.0, carry_out=True)
    assert first.get("carry"), first.get("error")
    cdir = tmp_path / "s2"
    cdir.mkdir()
    (cdir / manim_engine.CARRY_IN).write_bytes(open(first["carry"], "rb").read())
    head = manim_engine.carried_line(["net"])
    (cdir / "code.py").write_text(manim_engine.assemble(['self.at(0)\nself.play(net.set_value("x", 3), run_time=0.3)'],
                                                        head=head), encoding="utf-8")
    with wave.open(str(cdir / "narration.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(b"\0\0" * 16000)
    (cdir / "clip.mp4").write_bytes(b"")
    os.utime(cdir / "clip.mp4", (1, 1))
    said = []
    out = await _clip_video({"engine": "manim", "plan": {}}, {"id": "s2", "lines": lines, "duration": 1.0}, cdir,
                            True, (1280, 720), lambda f: None, said.append)
    assert out.name == "export-m.mp4" and out.stat().st_size > 0 and not said, said
