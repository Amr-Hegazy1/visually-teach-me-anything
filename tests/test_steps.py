"""Chalkboard parts built one narration line at a time, with the screen measured after every line."""
import asyncio
import json

import pytest

from vtma.engines import manim_engine
from vtma.pipeline.lesson import Studio, clean_step, spoken_values, took_back, unshown_value
from vtma.pipeline.parse import parse_script

LINES = [{"text": "a", "start": 0.0, "end": 3.0}, {"text": "b", "start": 3.3, "end": 6.0},
         {"text": "c", "start": 6.3, "end": 9.0}]

SQUARE = '''self.at(0)
sq = shaded(Square(side_length=3.5), C.BLUE).shift(LEFT * 3)
side = M("x", "=", "3", color=C.BLUE).next_to(sq, DOWN, buff=0.2)
self.play(DrawBorderThenFill(sq), Write(side), run_time=1.5)'''

MESSY = '''self.at(1)
eq = M("A", "=", "x^2", size=56).to_edge(UP, buff=0.6).shift(RIGHT * 3)
note = T("same thing", size=34).move_to(eq.get_center() + DOWN * 0.15)
arr = Arrow(eq.get_left() + LEFT * 0.3, sq.get_right() + UP * 1.5 + RIGHT * 0.6, buff=0.1, color=C.YELLOW)
self.play(Write(eq), FadeIn(note), GrowArrow(arr), run_time=1.2)
self.play(Indicate(eq), run_time=3)'''

TIDY = '''self.at(1)
eq = M("A", "=", "x^2", size=56).move_to(RIGHT * 3 + UP * 1.5)
note = T("same thing", size=34).next_to(eq, DOWN, buff=0.3)
arr = Arrow(note.get_left() + LEFT * 0.1, sq.get_right(), buff=0.15, color=C.YELLOW)
self.play(Write(eq), FadeIn(note), GrowArrow(arr), run_time=1.2)'''


def test_clean_step_keeps_only_this_line():
    whole = ("<step>\n```python\nclass Segment(LessonScene):\n    def lesson(self):\n        self.at(0)\n        a = 1\n"
             "        self.at(1)\n        from manim import *\n        b = T('x')\n        return\n        self.at(2)\n"
             "        c = 3\n```\n</step>")
    assert clean_step(whole, 1) == "self.at(1)\nb = T('x')\n"
    assert clean_step("<step>\n    x = 1\n</step>", 4) == "self.at(4)\nx = 1\n"
    assert clean_step("```python\nself.at(2, 0.5)\nself.wait(1)\n```", 2) == "self.at(2, 0.5)\nself.wait(1)\n"
    echoed = "<step>\n# --- line 2\n        self.at(2)\n        # the formula\n        if True:\n            f = 1\n</step>"
    assert clean_step(echoed, 2) == "self.at(2)\n# the formula\nif True:\n    f = 1\n"
    # indented like the code so far: the reply is trimmed, so only the first line loses its indentation
    indented = "<step>\n        self.at(0)\n\n        a = 1\n        for i in range(2):\n            a += i\n</step>"
    assert clean_step(indented, 0) == "self.at(0)\n\na = 1\nfor i in range(2):\n    a += i\n"
    block = "<step>\nself.at(1)\nfor i in range(2):\n    self.wait(0.1)\n</step>"
    assert clean_step(block, 1) == "self.at(1)\nfor i in range(2):\n    self.wait(0.1)\n"


def test_assemble_puts_every_line_in_one_lesson():
    code = manim_engine.assemble(["self.at(0)\nx = 1", "self.at(1)\nif x:\n    y = 2"])
    assert "class Segment(LessonScene):\n    def lesson(self):\n        # --- line 0\n        self.at(0)" in code
    assert "        if x:\n            y = 2\n" in code and "locals()" not in code
    assert "self._vtma_probe_names(locals())" in manim_engine.assemble(["self.at(0)"], probe=True)


def test_parse_script_attaches_storyboard_lines():
    reply = ("<layout>\npicture left, formulas right\n</layout>\n<narration>\n- Take a square of side three.\n"
             "> a blue square on the left\n> with \"x = 3\" under it\n- Its area is nine.\n(pause 1)\n- Next.\n</narration>")
    lines, pauses, notes = parse_script(reply)
    assert lines == ["Take a square of side three.", "Its area is nine.", "Next."]
    assert pauses == [0.0, 1.0, 0.0]
    assert notes == ['a blue square on the left with "x = 3" under it', "", ""]


async def test_probe_describes_the_screen_and_its_problems(tmp_path):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    first = await manim_engine.probe([SQUARE], tmp_path / "p", LINES, 9.0)
    assert first["count"] == 0, first
    assert "A `sq` square: blue filled, x -4.8..-1.2, y -1.8..1.8, since line 0" in first["screen"]
    assert '`side` equation: "x = 3" size 48, blue' in first["screen"]
    assert "Largest free areas: x -0.8..6.6" in first["screen"] and first["image"].endswith(".png")

    messy = await manim_engine.probe([SQUARE, MESSY], tmp_path / "p", LINES, 9.0)
    # the note written over the equation moves clear by itself (the runtime repairs it), so it is not reported
    assert not any('"A = x²" overlaps "same thing"' in p for p in messy["problems"])
    boxes = {t[0]: t[1:] for t in messy["texts"]}
    a, b = boxes["A = x²"], boxes["same thing"]
    assert a[1] <= b[0] or b[1] <= a[0] or a[3] <= b[2] or b[3] <= a[2]
    assert "`arr` arrow: yellow, from" in messy["screen"]
    assert "tip in empty space (nearest is A `sq` (square)" in messy["screen"]
    assert any("ask for 4.2 s in all, but the line lasts 3.0 s" in t for t in messy["timing"])

    tidy = await manim_engine.probe([SQUARE, TIDY], tmp_path / "p", LINES, 9.0)
    assert tidy["count"] == 0, tidy
    assert "start at" in tidy["screen"] and "tip at A `sq` (square), 0.1 away" in tidy["screen"]

    broken = await manim_engine.probe([SQUARE, "self.at(1)\nself.play(Write(nothing_here))"], tmp_path / "p", LINES, 9.0)
    assert "nothing_here" in broken["error"]
    unsafe = await manim_engine.probe([SQUARE, "self.at(1)\nimport os"], tmp_path / "p", LINES, 9.0)
    assert "not allowed" in unsafe["error"]


async def test_probe_finds_a_bubble_over_the_picture(tmp_path):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    # the bubble picks a free side by itself now; moved onto the square by hand, the probe still finds it
    bubble = ("self.at(1)\ns = Student(C.PINK).to_corner(DL, buff=0.6)\nq = s.says('Why squared?')\n"
              "q.move_to(sq.get_corner(DL))\nself.play(FadeIn(s), FadeIn(q), run_time=0.8)")
    out = await manim_engine.probe([SQUARE, bubble], tmp_path / "p", LINES, 9.0)
    assert any("the speech bubble" in p and "covers part of A `sq`" in p for p in out["problems"]), out["problems"]
    idle = await manim_engine.probe([SQUARE, "self.at(1)"], tmp_path / "p", LINES, 9.0)
    assert any("nothing moves or appears" in t for t in idle["timing"])


async def test_probe_counts_only_the_problems_this_line_causes(tmp_path):
    """An old problem is shown but not counted against the new line (else deleting a label would "fix" it), and text
    running into a filled shape is measured."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    clash = SQUARE + '\nlab = T("tiny note", size=14).move_to(RIGHT * 4 + DOWN * 2)\nself.add(lab)'  # (overlaps are moved)
    calm = 'self.at(1)\ny = M("y", "=", "4", size=48).move_to(RIGHT * 3.5 + UP * 2)\nself.play(Write(y), run_time=0.8)'
    out = await manim_engine.probe([clash, calm], tmp_path / "p", LINES, 9.0)
    assert out["count"] == 0 and out["problems"] == [], out
    assert any(t[0] == "y = 4" and len(t) == 5 for t in out["texts"]), out["texts"]  # every text in full, with its box
    assert any('"tiny note"' in p and "too small" in p for p in out["inherited"]), out
    bar = ('self.at(1)\nloss = M("L", "=", "0.021632", size=44).move_to(RIGHT * 3 + UP * 2)\n'
           'bar = shaded(Rectangle(width=0.7, height=2), C.RED, fill=0.45).move_to(loss.get_right() + LEFT * 0.3)\n'
           'self.play(Write(loss), FadeIn(bar), run_time=0.8)')
    hit = await manim_engine.probe([SQUARE, bar], tmp_path / "p", LINES, 9.0)
    assert any("into a filled rectangle" in p for p in hit["problems"]), hit["problems"]


async def test_a_speech_bubble_is_kept_off_its_own_student(tmp_path):
    """says() puts the bubble beside the student even in a corner; a bubble pushed onto its student is measured."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    corner = ('self.at(1)\nstudent = Student(size=0.5).move_to(RIGHT * 5.5 + DOWN * 2.5)\n'
              'ask = student.says("Why not turn both knobs the same?", width=16)\n'
              'self.play(FadeIn(student), FadeIn(ask), run_time=0.8)')
    ok = await manim_engine.probe([SQUARE, corner], tmp_path / "p", LINES, 9.0)
    assert not any("on top of the student" in p for p in ok["problems"]), ok["problems"]
    pushed = corner.replace("self.play(", "ask.move_to(student)\nself.play(")
    hit = await manim_engine.probe([SQUARE, pushed], tmp_path / "p", LINES, 9.0)
    assert any("sits on top of the student" in p for p in hit["problems"]), hit["problems"]


async def test_a_label_written_over_another_moves_clear_by_itself(tmp_path):
    """A smaller model nudges a colliding label by a hair, or keeps the clash even when told the measured move: the
    later of two free-standing labels written over each other moves to the nearest free spot by itself."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    # clear of the square's outline (a label an outline runs through is moved by the runtime too)
    step = ('self.at(1)\neq1 = M("x", r"\\times", "0.5", "=", "1.0", size=44).move_to([1.5, -0.7, 0])\n'  # (no arithmetic on two numbers, so it stays where it is put)
            'h = M("h", "=", "1.0", size=44).move_to([3.3, -0.9, 0])\n'
            'self.play(Write(eq1), Write(h), run_time=0.8)')
    hit = await manim_engine.probe([SQUARE, step], tmp_path / "p", LINES, 9.0)
    assert not any("overlap" in p or "almost touch" in p for p in hit["problems"]), hit["problems"]
    box = {t[0]: t[1:] for t in hit["texts"]}
    a, b = box["x × 0.5 = 1.0"], box["h = 1.0"]
    assert a[1] <= b[0] or b[1] <= a[0] or a[3] <= b[2] or b[3] <= a[2]  # apart now
    assert abs((b[0] + b[1]) / 2 - 3.3) < 1.6  # moved a short way, not across the board


async def test_a_command_that_lost_its_backslash_to_a_python_escape_is_restored(tmp_path):
    """"L_\\text{before}" written without r"..." holds a tab, "\\frac" a form feed: the formula still reads right."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    step = ('self.at(1)\na = M("L_\\text{before}", "=", "0.32", size=44).move_to(UP * 2)\n'
            'b = M("\\frac{1}{2}", "\\times", "4", size=44).move_to(DOWN * 1.5)\n'
            'self.play(Write(a), Write(b), run_time=0.8)')
    assert "\t" not in step and "\\text" in step  # the code itself is fine; the escape happens when it runs
    out = await manim_engine.probe([SQUARE, step], tmp_path / "p", LINES, 9.0)
    assert not out.get("error"), out.get("error")
    texts = [t[0] for t in out["texts"]]
    assert any(t.startswith("L") and "before = 0.32" in t and "ext" not in t for t in texts), texts
    assert "1/2 × 4" in texts, texts


async def test_a_bar_off_the_frame_is_measured_and_an_arranged_equation_keeps_its_superscript(tmp_path):
    """A bar scaled to its value can run off the screen with every label inside; eq.arrange(RIGHT) would drop a
    superscript part to the baseline."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    step = ('self.at(1)\nbar = Rectangle(width=0.6, height=9, fill_opacity=0.8, color=C.RED).move_to(RIGHT * 5)\n'
            'eq = M("L", "=", "(-0.8)", "^{2}", size=44)\neq.arrange(RIGHT, buff=0.2).move_to(LEFT * 2 + DOWN)\n'
            'self.play(FadeIn(bar), Write(eq), run_time=0.8)\n'
            'assert eq[3].get_bottom()[1] > eq[2].get_bottom()[1] + 0.1, "the superscript dropped"')
    out = await manim_engine.probe([SQUARE, step], tmp_path / "p", LINES, 9.0)
    assert not out.get("error"), out.get("error")
    assert any("a rectangle runs off the frame" in p for p in out["problems"]), out["problems"]
    fits = step.replace("height=9", "height=3")
    ok = await manim_engine.probe([SQUARE, fits], tmp_path / "p", LINES, 9.0)
    assert not any("runs off the frame" in p for p in ok["problems"]), ok["problems"]
    assert "L = (-0.8)²" in [t[0] for t in ok["texts"]], ok["texts"]


async def test_an_equation_built_part_by_part_reads_in_its_own_order(tmp_path):
    """A part moved in on its own (ReplacementTransform(x.copy(), eq[3])) is still read where it sits in the equation."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    first = 'self.at(0)\na = M("-0.8", size=44).move_to(LEFT * 3 + UP * 2)\nself.play(Write(a), run_time=0.5)'
    build = ('self.at(1)\neq = M(r"\\frac{dL}{dw}", "=", "(", "-0.8", ")", r"\\times", "(", "1.0", ")", size=44).move_to(DOWN)\n'
             'self.play(Write(eq[0:3]), run_time=0.5)\n'
             'self.play(ReplacementTransform(a.copy(), eq[3]), Write(eq[4:]), run_time=0.8)')
    out = await manim_engine.probe([first, build], tmp_path / "p", LINES, 9.0)
    assert not out.get("error"), out.get("error")
    assert "dL/dw = (-0.8) × (1.0)" in [t[0] for t in out["texts"]], out["texts"]


def test_a_made_up_name_comes_back_with_the_real_ones_close_to_it():
    from vtma.engines.manim_engine import did_you_mean

    if not manim_engine.available():
        pytest.skip("manim not installed")
    hint = did_you_mean("NameError: name 'DashedArrow' is not defined")
    assert "Arrow" in hint and "arrow" in hint, hint  # the helper that draws an arrow from one object to another
    assert "get_bottom" in did_you_mean("AttributeError: Rectangle object has no attribute 'bottom'")
    assert did_you_mean("ZeroDivisionError: division by zero") == ""


def test_a_correction_the_checker_takes_back_is_not_acted_on():
    """Mid-size models think aloud: a <fix>, a second look, "it matches perfectly", then <ok/>."""
    thought = '<fix line="6">L (start) = 0.32 looks wrong.</fix>\nWait: 0.5 × (0.2 - 1)² = 0.32. It matches.\n<ok/>'
    assert took_back(thought, "</fix>")
    assert not took_back('<ok/> at first, but <fix line="2">0.5 × 4 is 2, not 3</fix>', "</fix>")
    assert not took_back('<fix line="2">0.5 × 4 is 2, not 3</fix>', "</fix>")


def test_the_value_a_line_ends_on_must_be_on_screen():
    """A learner who hears "minus zero point eight" must see it; a count ("two knobs") is not a value to show."""
    line = "Its sensitivity is output minus target, zero point two minus one, minus zero point eight."
    assert [v for _s, v, _d in spoken_values(line)] == [0.2, -1.0, -0.8]
    assert spoken_values("Two knobs and twenty-one steps.") == []
    assert spoken_values("A rate of 0.5 gives -0.16.") == [("0.5", 0.5, 1), ("-0.16", -0.16, 2)]
    missing = unshown_value(line, [["y = 0.2", 0, 1, 0, 1], ["t = 1", 0, 1, 0, 1]])
    assert missing and '"minus zero point eight"' in missing and "set_opacity(0)" in missing
    assert unshown_value(line, [["dL/dy = y - t = 0.2 - 1 = -0.8", 0, 1, 0, 1]]) is None
    assert unshown_value("It falls to about zero point zero two two.", [["L = 0.021632", 0, 1, 0, 1]]) is None
    assert unshown_value("Negative means it was too low.", []) is None
    both = "The loss falls from zero point three two to about zero point zero two two."
    half = unshown_value(both, [["L = 0.5 × (0.792 - 1)² = 0.021632", 0, 1, 0, 1]])
    assert half and '"zero point three two"' in half and "zero point zero two two" not in half
    assert unshown_value(both, [["L: 0.32 → 0.0216", 0, 1, 0, 1]]) is None
    # A working step shown while it is said may be cleared at the end; the result the line ends on stays.
    work = "Minus zero point eight squared is zero point six four, and half of that is zero point three two."
    final = [["L = 0.5 × (-0.8)² = 0.32", 0, 1, 0, 1]]
    assert unshown_value(work, final, seen=["(-0.8)² = 0.64", "L = 0.5 × (-0.8)² = 0.32"]) is None
    assert '"zero point six four"' in unshown_value(work, final, seen=[])
    cleared = unshown_value(work, [], seen=["(-0.8)² = 0.64", "0.5 × 0.64 = 0.32"])
    assert cleared.startswith('this line ends on "zero point three two"')


class _StepLLM:
    """Writes the script, then a messy first try at line 1 and a tidy second try."""

    supports_vision = False

    def __init__(self, screen_fix: str = ""):
        self.prompts = []
        self.tries = {}
        self.screen_fix = screen_fix

    def describe(self):
        return "scripted"

    async def complete(self, system, user, images=None, **kw):
        self.prompts.append(user)
        if "TASK: script" in user:
            return ("<layout>\nsquare on the left, formula top right\n</layout>\n<narration>\n"
                    "- Take a square whose side is three.\n> a blue square on the left, x = 3 below\n"
                    "- Its area is x squared, the same thing as nine.\n> A = x squared top right, an arrow to the square\n"
                    "- That is the whole idea.\n> the square flashes\n</narration>")
        if "TASK: fact_check" in user or "TASK: clarity" in user:
            return "<ok/>"
        if "TASK: screen_check" in user:
            return self.screen_fix or "<ok/>"
        k = int(user.split("## Now line ")[1].split()[0])
        self.tries[k] = self.tries.get(k, 0) + 1
        if k == 0:
            return f"<step>\n{SQUARE}\n</step>"
        if k == 1:
            return f"<step>\n{MESSY if self.tries[k] == 1 else TIDY}\n</step>"
        return "<step>\nself.at(2)\nself.play(Indicate(sq), run_time=0.8)\n</step>"


async def test_a_part_is_built_line_by_line_and_fixed_where_measured(mock_config, monkeypatch):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    fake = _StepLLM()
    st = Studio()
    try:
        lesson = st.create("areas", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "Areas", "segments": []}, status="making")
        seg = {"id": "s1", "title": "Squares", "goal": "area of a square", "sources": [], "state": "writing"}
        lesson["segments"] = [seg]
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        await st._produce_segment(lesson, seg)
        sdir = st.dir(lesson["id"]) / "segments" / "s1"
        assert seg["state"] == "ready" and not seg["fallback"]
        steps = [p for p in fake.prompts if "TASK: step" in p]
        assert len(steps) == 4 and fake.tries == {0: 1, 1: 2, 2: 1}
        # Line 1 was written knowing what line 0 left on screen, and its second try saw what went wrong.
        assert "A `sq` square: blue filled" in steps[1] and "<screen_when_line_1_starts>" in steps[1]
        assert '"A = x²" overlaps "same thing"' in steps[2] and "## Your last try for this line" in steps[2]
        assert "> a blue square on the left, x = 3 below" in steps[0]
        code = (sdir / "code.py").read_text()
        assert "# --- line 2" in code and "next_to(eq, DOWN, buff=0.3)" in code and "to_edge(UP" not in code
        assert (sdir / "clip.mp4").exists() and (sdir / "build-done.json").exists()
        assert json.loads((sdir / "steps" / "01-0.json").read_text())["count"] > 0
        assert not (sdir / "probe").exists()
    finally:
        await st.shutdown()


async def test_an_interrupted_build_continues_where_it_stopped(mock_config, monkeypatch):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    fake = _StepLLM()
    st = Studio()
    try:
        lesson = st.create("areas", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "Areas", "segments": []}, status="making")
        seg = {"id": "s1", "title": "Squares", "goal": "area of a square", "sources": [], "state": "writing"}
        lesson["segments"] = [seg]
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        real_probe = manim_engine.probe
        calls = {"n": 0}

        async def probe_then_stop(steps, *a, **kw):
            calls["n"] += 1
            if len(steps) == 2:
                raise asyncio.CancelledError  # the app closes while line 1 is checked
            return await real_probe(steps, *a, **kw)

        monkeypatch.setattr(manim_engine, "probe", probe_then_stop)
        with pytest.raises(asyncio.CancelledError):
            await st._produce_segment(lesson, seg)
        sdir = st.dir(lesson["id"]) / "segments" / "s1"
        saved = json.loads((sdir / "build.json").read_text())
        assert len(saved["steps"]) == 1 and saved["timed"]
        monkeypatch.setattr(manim_engine, "probe", real_probe)
        scripts = sum("TASK: script" in p for p in fake.prompts)
        await st._produce_segment(lesson, seg)
        assert seg["state"] == "ready"
        assert sum("TASK: script" in p for p in fake.prompts) == scripts  # narration was not written again
        assert any("continuing the animation at line 2" in e["msg"] for e in st.get(lesson["id"])["log"])
    finally:
        await st.shutdown()


def test_screen_texts_read_side_by_side_pieces_as_one_line():
    from vtma.pipeline.lesson import _screen_texts

    screen = """Objects on screen:
- A `x_lab` equation: "x = 2" size 30, white, x -5.0..-4.2, y 1.0..1.3, since line 0
- B `t1` equation: "dL/dy = -0.8" size 44, red, x -5.5..-3.0, y -1.0..-0.5, since line 2
- C `t2` equation: "× dy/dh = 0.2" size 44, yellow, x -2.8..0.1, y -1.0..-0.5, since line 3
- D `note` text: "hidden to output" size 30, grey, x -2.0..0.5, y -0.3..0.0, since line 3
"""
    assert _screen_texts(screen) == ["x = 2", "hidden to output", "dL/dy = -0.8 × dy/dh = 0.2"]
    grouped = """- O (no variable) group of 2: showing "dL/dh = -0.8 × 0.2", white filled, x -2.8..0.8, y -2.4..-1.4, since line 5
- P (no variable) group of 2: showing "= -0.16", white filled, x 1.0..2.8, y -2.1..-1.7, since line 5"""
    assert _screen_texts(grouped) == ["dL/dh = -0.8 × 0.2 = -0.16"]
    # what the probe reports now: every text in full, with its box
    assert _screen_texts([["dL/dh = -0.8 × 0.2", -2.8, 0.8, -2.4, -1.4], ["= -0.16", 1.0, 2.8, -2.1, -1.7]]) == \
        ["dL/dh = -0.8 × 0.2 = -0.16"]


def test_the_formula_check_sees_what_each_line_takes_off_the_screen():
    from vtma.pipeline import prompts as P

    rows = [(0, "Multiply them.", ["dL/dw = (-0.8) × (1.0) = -0.8"], []),
            (1, "So the blame is how wrong the output was, times what it fed through.", ["blame = -0.8"],
             ["dL/dw = (-0.8) × (1.0) = -0.8"])]
    text = P.screen_check_prompt({"id": "s3", "title": "Blame"}, "", rows)
    assert 'Line 1, spoken: "So the blame' in text and 'taken off: "dL/dw = (-0.8) × (1.0) = -0.8"' in text
    assert "not taken off during that very line" in text
    # the plan's example, checked when the lesson was planned, is what a fix has to agree with
    seg = {"id": "s1", "title": "Bowl", "example": "data (1,0)->2, (0,1)->2, (1,1)->4; at (0,1) the misses are -2, -1, -3"}
    text = P.screen_check_prompt(seg, "", rows, board="a loss bowl on the left")
    assert "This part's example: data (1,0)->2" in text and "a fix never changes them" in text


async def test_the_finished_animation_is_checked_for_wrong_formulas(mock_config, monkeypatch):
    """What the animation actually writes is checked; a wrong line is redrawn from there with the correction."""
    if not manim_engine.available():
        pytest.skip("manim not installed")
    fake = _StepLLM('<fix line="1">"A = x²" needs its value: write "A = x² = 9"</fix>')
    st = Studio()
    try:
        lesson = st.create("areas", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "Areas", "segments": []}, status="making")
        seg = {"id": "s1", "title": "Squares", "goal": "area of a square", "sources": [], "state": "writing"}
        lesson["segments"] = [seg]
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        await st._produce_segment(lesson, seg)
        assert seg["state"] == "ready"
        check = next(p for p in fake.prompts if "TASK: screen_check" in p)
        assert 'on screen: "A = x²"' in check and 'on screen: "x = 3"' in check
        checks = [p for p in fake.prompts if "TASK: screen_check" in p]
        assert len(checks) == 2  # a second round for the redrawn lines, and no more
        assert "checked already" not in checks[0] and "report only what is wrong in line 1 and later" in checks[1]
        steps = [p for p in fake.prompts if "TASK: step" in p]
        redrawn = [p for p in steps if "Correction (the first version was wrong on screen)" in p]
        assert redrawn and "## Now line 1" in redrawn[0] and 'write "A = x² = 9"' in redrawn[0]
        assert "## Now line 2" in steps[-1]  # everything after the corrected line is drawn again too
        assert any("redrawing from line 2" in e["msg"] for e in st.get(lesson["id"])["log"])
    finally:
        await st.shutdown()


async def test_redo_can_keep_the_narration_and_redraw_only_the_animation(mock_config, monkeypatch):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    fake = _StepLLM('<fix line="1">"A = x²" needs its value: write "A = x² = 9"</fix>')
    st = Studio()
    try:
        lesson = st.create("areas", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "Areas", "segments": []}, status="making")
        seg = {"id": "s1", "title": "Squares", "goal": "area of a square", "sources": [], "state": "writing"}
        lesson["segments"] = [seg]
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        await st._produce_segment(lesson, seg)
        sdir = st.dir(lesson["id"]) / "segments" / "s1"
        done = json.loads((sdir / "build-done.json").read_text())
        words = done["timed"]
        assert "Correction (the first version was wrong on screen)" in done["notes"][1]
        monkeypatch.setattr(st, "start", lambda lid: None)  # the test runs the part itself
        st.retry(lesson["id"], "s1", "make the labels bigger", keep_narration=True)
        saved = json.loads((sdir / "build.json").read_text())
        assert saved["steps"] == [] and saved["timed"] == words and not (sdir / "steps").exists()
        # the old drawing's corrections go: the new drawing is checked on its own
        assert not any("Correction" in n for n in saved["notes"]) and saved["notes"][1].startswith("A = x squared")
        fake.screen_fix = ""
        scripts, fake.tries = sum("TASK: script" in p for p in fake.prompts), {}
        await st._produce_segment(lesson, seg)
        assert seg["state"] == "ready"
        assert sum("TASK: script" in p for p in fake.prompts) == scripts  # same narration
        redo = [p for p in fake.prompts if "TASK: step" in p][-3:]
        assert all("<feedback>make the labels bigger</feedback>" in p for p in redo)
    finally:
        await st.shutdown()


async def test_a_line_that_keeps_failing_draws_nothing_new(mock_config, monkeypatch):
    if not manim_engine.available():
        pytest.skip("manim not installed")
    from vtma.llm import mock

    monkeypatch.setattr(mock, "MANIM_STEPS", [mock.MANIM_STEPS[0], "self.play(Write(undefined_thing))",
                                              *mock.MANIM_STEPS[2:]])
    st = Studio()
    try:
        lid = st.create("x", {"engine": "manim", "minutes": 1})["id"]
        st.start(lid)
        for _ in range(1500):
            if st.get(lid)["status"] in ("ready", "partial", "failed"):
                break
            await asyncio.sleep(0.2)
        segs = st.get(lid)["segments"]
        assert all(s["state"] == "ready" and not s["fallback"] for s in segs)
        assert all(any("line 2: the animation kept failing" in w for w in s.get("warnings", [])) for s in segs)
    finally:
        await st.shutdown()
