"""Placing things by construction, the ready-made teaching pictures, one board for the whole lesson, and the
beginner's read of a script."""
import json
from pathlib import Path

import pytest

from vtma.engines import manim_engine
from vtma.engines.safety import UnsafeCode, check_python
from vtma.pipeline import prompts as P
from vtma.pipeline.lesson import Studio

ROOT = Path(__file__).resolve().parents[1]
LINES = [{"text": "a", "start": 0.0, "end": 3.0}, {"text": "b", "start": 3.3, "end": 6.0}]

NET = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")},
              values={"x": 2, "h": 1.0, "y": 0.2, "w_1": 0.5, "w_2": 0.2},
              colors={"x": C.BLUE, "h": C.TEAL, "y": C.YELLOW, "w_1": C.GOLD, "w_2": C.GOLD})
self.place(net, "main")
self.play(FadeIn(net), run_time=1)
t = net.tag("y", "t = 1", color=C.GREEN)
g2 = net.tag("w_2", "\\\\partial L / \\\\partial w_2 = -0.8", color=C.RED)
gh = net.tag("h", "\\\\partial L / \\\\partial h = -0.16", color=C.RED)
self.play(Write(t), Write(g2), Write(gh), run_time=1)'''

WORK = '''self.at(1)
work = self.steps("side")
self.play(work.add(M("L", "=", "(y - t)^2")), run_time=0.5)
self.play(work.add(M("L", "=", "(0.2 - 1)^2")), run_time=0.5)
self.play(work.add(M("L", "=", "0.64")), run_time=0.5)
note = T("how wrong we are", size=30, color=MUTED)
self.beside(note, work.items[-1], DOWN)
self.play(FadeIn(note), net.set_value("w_2", 0.6), run_time=0.8)'''


def _needs_manim():
    if not manim_engine.available():
        pytest.skip("manim not installed")


async def test_pictures_and_placed_labels_come_out_clean(tmp_path):
    _needs_manim()
    got = await manim_engine.probe([NET, WORK], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert got["count"] == 0, got["problems"] + got["during"]
    assert "`net` network" in got["screen"] and "w₂ = 0.6" in got["screen"]


async def test_labels_placed_beside_one_object_never_pile_up(tmp_path):
    _needs_manim()
    step = '''self.at(0)
sq = shaded(Square(side_length=3), C.BLUE)
self.place(sq, "main")
labels = [T(w, size=34) for w in ("side 3", "area 9", "corner", "blue", "square")]
for lab in labels:
    self.beside(lab, sq, UP)
self.play(FadeIn(sq), *[Write(lab) for lab in labels], run_time=1)
eq = M("A = 3^2 = 9")
self.place(eq, "free")
self.play(Write(eq), run_time=0.5)'''
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    kinds = " ".join(got["problems"] + got["during"])
    assert "overlap" not in kinds and "almost touch" not in kinds, kinds


async def test_a_3d_view_and_a_plot_render_and_turn(tmp_path):
    _needs_manim()
    step = '''self.at(0)
v = View3D([-2, 2, 1], [-2, 2, 1], [0, 8, 2], labels=("w_1", "w_2", "L"))
self.place(v, "main")
surf = v.surface(lambda x, y: x**2 + y**2, colors=[C.BLUE, C.YELLOW])
d = v.dot(1.5, 1.2, color=C.RED)
lab = v.label("start", 1.5, 1.2, color=C.RED)
self.play(Create(v), FadeIn(surf), FadeIn(d), Write(lab), run_time=1)
p = Plot(lambda x: x**2, x_range=[-2, 2, 1], y_range=[0, 4, 1], x_label="e", y_label="L", width=4.4, height=3.6)
self.place(p, "side")
m = p.dot(1.5, label="(1.5, 2.25)", color=C.GREEN)
self.play(Create(p), FadeIn(m), run_time=1)
self.play(v.rotate_view(50), p.move_dot(m, 0.5), run_time=1.5)'''
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert "`v` View3D" in got["screen"] or "`v` " in got["screen"]


async def test_the_board_carries_over_to_the_next_part(tmp_path):
    _needs_manim()
    plot_step = WORK + '''
curve = Plot(lambda x: x**2, x_range=[-2, 2, 1], y_range=[0, 4, 1])
self.play(FadeOut(note), run_time=0.3)'''
    first = await manim_engine.probe([NET, plot_step], tmp_path / "a", LINES, 6.0, carry_out=True)
    assert not first.get("error") and first.get("carry"), first.get("error")
    board = json.loads((tmp_path / "a" / "carry.json").read_text())
    kept = {e["name"]: e for e in board if "name" in e}
    assert {"column": True, "lines": 3} in board  # the working column goes on in the next part
    assert kept["net"]["shown"] and kept["net"]["top"]
    assert not kept["curve"]["shown"]  # a picture made but not shown can still come back later
    assert "note" not in kept and "work" not in kept  # gone from the screen, or not a drawing
    head = manim_engine.carried_line(list(kept))
    assert head.startswith("net, ") and 'self.carried("net"' in head
    nxt = '''self.at(0)
self.play(net.set_value("h", 1.32), FadeIn(curve.shift(RIGHT * 0)), run_time=1)'''
    got = await manim_engine.probe([nxt], tmp_path / "b", LINES, 6.0, head=head, carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    assert "`net` network" in got["screen"] and "1.32" in got["screen"]
    # the same network, in the same place it was left
    before = json.loads((tmp_path / "a" / "probe.json").read_text())["screen"]
    where = [ln.split("x ")[1].split(",")[0] for ln in before.splitlines() if "`net` network" in ln]
    assert where and where[0] in got["screen"]


def test_defining_special_methods_is_refused():
    with pytest.raises(UnsafeCode):
        check_python("class X(VGroup):\n    def __reduce__(self):\n        return (print, ('hi',))\n"
                     "class Segment(LessonScene):\n    def lesson(self):\n        pass\n")
    check_python("class X(VGroup):\n    def grow(self):\n        return self.scale(2)\n"
                 "class Segment(LessonScene):\n    def lesson(self):\n        pass\n")


def test_the_script_prompt_knows_how_the_previous_part_ends():
    lesson = {"plan": {"title": "Blame", "segments": [{"id": "s1"}, {"id": "s2"}], "board": "the network on the left"},
              "options": {"level": "beginner"}}
    seg = {"id": "s2", "title": "Back", "seconds": 40}
    text = P.script_prompt(lesson, seg, "", "", "", "", "API", "The previous part ends with these lines: - hi")
    assert "<board_when_this_part_starts>\nThe previous part ends with these lines" in text
    assert "The board (one main picture for the whole lesson" in text and "the network on the left" in text
    first = P.script_prompt(lesson, {"id": "s1", "title": "Start"}, "", "", "", "", "API")
    assert "An empty board: this is the first part." in first
    assert P.script_text(["One.", "Two."], [1.5, 0.0], ["a dot", ""]) == "- One.\n> a dot\n(pause 1.5)\n- Two."


async def _now(x):
    return x


class _Reader:
    supports_vision = False

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def describe(self):
        return "reader"

    async def complete(self, system, user, images=None, **kw):
        self.prompts.append(user)
        return self.reply


async def test_the_beginners_read_explains_a_word_used_before_it_is_taught(mock_config, monkeypatch, tmp_path):
    rewrite = ("<problems>\n- \"new link\" is never explained\n</problems>\n<narration>\n"
               "- Each connection between two neurons has a weight: the number it multiplies its input by.\n"
               "> the line from x to h lights up, w_1 = 0.5 above it\n- The miss goes back along that connection.\n"
               "> a red pulse runs from y back to x\n</narration>")
    reader = _Reader(rewrite)
    st = Studio()
    try:
        lesson = st.create("blame", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "Blame", "segments": []})
        seg = {"id": "s1", "title": "Weights"}
        lesson["segments"] = [seg]
        monkeypatch.setattr(st, "_llm", lambda lesson, role: reader)
        lines, pauses, notes = await st._check_clarity(
            lesson, seg, ["Each new link has a weight.", "The miss goes back along it."], [0.0, 0.0],
            ["the line from x to h lights up", "a red pulse runs back"], tmp_path)
        assert "TASK: clarity" in reader.prompts[0] and "- Each new link has a weight." in reader.prompts[0]
        assert lines[0].startswith("Each connection between two neurons has a weight")
        assert notes[1] == "a red pulse runs from y back to x"
        # a rewrite that throws the storyboard away, or balloons, keeps the script as it was
        reader.reply = "<problems>\n- x\n</problems>\n<narration>\n- One.\n- Two.\n</narration>"
        kept = await st._check_clarity(lesson, seg, ["A.", "B."], [0.0, 0.0], ["a", "b"], tmp_path)
        assert kept[0] == ["A.", "B."]
        reader.reply = "<ok/>"
        assert (await st._check_clarity(lesson, seg, ["A."], [0.0], ["a"], tmp_path))[0] == ["A."]
        # a rewrite that runs long is asked for once more within the room, not thrown away
        long = ("<problems>\n- x\n</problems>\n<narration>\n- " + "word " * 60
                + "\n> a\n- The miss goes back along it.\n> b\n</narration>")
        fits = ("<problems>\n- x\n</problems>\n<narration>\n- A weight is the number a wire multiplies by.\n> a\n"
                "- The miss goes back along it.\n> b\n</narration>")
        replies = iter([long, fits])
        reader.prompts.clear()
        monkeypatch.setattr(reader, "complete", lambda system, user, **kw: (reader.prompts.append(user),
                                                                            _now(next(replies)))[1])
        got = await st._check_clarity(lesson, seg, ["A weight is a number.", "The miss goes back along it."],
                                      [0.0, 0.0], ["a", "b"], tmp_path)
        assert got[0] == ["A weight is the number a wire multiplies by.", "The miss goes back along it."], got
        assert "<too_long>" in reader.prompts[1] and "at most 34" in reader.prompts[1]
    finally:
        await st.shutdown()


class _TwoParts:
    """Part s1 draws the network; part s2 changes it where it is."""

    supports_vision = False

    def __init__(self):
        self.prompts = []

    def describe(self):
        return "two parts"

    async def complete(self, system, user, images=None, **kw):
        self.prompts.append(user)
        if "TASK: script" in user:
            if "segment s1 " in user or 'segment s1 of' in user:
                return ("<layout>\nthe network in main\n</layout>\n<narration>\n- Here is a tiny network.\n"
                        "> the network x, h, y in main\n- It guesses zero point two.\n> y shows 0.2\n</narration>")
            return ("<layout>\nthe same network\n</layout>\n<narration>\n- Now we nudge the second weight.\n"
                    "> w_2 becomes 0.6 on the network\n- And the hidden value grows.\n> h shows 1.32\n</narration>")
        if "TASK: clarity" in user or "TASK: fact_check" in user or "TASK: screen_check" in user:
            return "<ok/>"
        k = int(user.split("## Now line ")[1].split()[0])
        if "segment s1 " in user:
            if k == 0:
                return "<step>\n" + NET.split("t = net.tag")[0] + "</step>"
            return "<step>\nself.at(1)\nself.play(net.highlight(\"y\"), run_time=0.8)\n</step>"
        if k == 0:
            return "<step>\nself.at(0)\nself.play(net.set_value(\"w_2\", 0.6), run_time=0.8)\n</step>"
        return "<step>\nself.at(1)\nself.play(net.set_value(\"h\", 1.32), run_time=0.8)\n</step>"


async def test_each_part_starts_on_the_board_the_part_before_left(mock_config, monkeypatch):
    _needs_manim()
    fake = _TwoParts()
    st = Studio()
    try:
        lesson = st.create("blame", {"engine": "manim", "minutes": 1})
        lesson.update(engine="manim", plan={"title": "Blame", "segments": [], "board": "the network in main"},
                      status="making")
        s1 = {"id": "s1", "title": "Guess", "goal": "a guess", "sources": [], "state": "writing"}
        s2 = {"id": "s2", "title": "Nudge", "goal": "a nudge", "sources": [], "state": "planned"}
        lesson["segments"] = [s1, s2]
        monkeypatch.setattr(st, "_llm", lambda lesson, role: fake)
        await st._produce_segment(lesson, s1)
        d1 = st.dir(lesson["id"]) / "segments" / "s1"
        assert s1["state"] == "ready" and (d1 / "carry.pkl").exists()
        s2["state"] = "writing"
        await st._produce_segment(lesson, s2)
        assert s2["state"] == "ready" and not s2.get("fallback"), s2
        script2 = next(p for p in fake.prompts if "TASK: script" in p and "Write segment s2 " in p)
        assert "It guesses zero point two." in script2.split("<board_when_this_part_starts>")[1]
        step0 = next(p for p in fake.prompts if "TASK: step" in p and "animating segment s2 " in p)
        assert 'net = self.carried("net")' in step0
        assert "`net` network" in step0.split("<screen_when_line_0_starts>")[1]
        code = (st.dir(lesson["id"]) / "segments" / "s2" / "code.py").read_text()
        assert 'self.carried("net"' in code and (st.dir(lesson["id"]) / "segments" / "s2" / "clip.mp4").exists()
        assert any("starts on the board part s1 left" in e["msg"] for e in st.get(lesson["id"])["log"])
    finally:
        await st.shutdown()


async def test_animating_or_removing_some_parts_keeps_the_object_whole(tmp_path):
    _needs_manim()
    step = '''self.at(0)
eq = M("a", "+", "b", "=", "c", size=60)
self.place(eq, "center")
self.play(Write(eq), run_time=0.5)
self.play(Indicate(VGroup(eq[0], eq[2])), run_time=0.5)
extra = T("new", size=34)
grp = VGroup(eq[4], extra)
self.beside(extra, eq, DOWN)
self.play(FadeIn(grp), run_time=0.5)
self.play(FadeOut(eq[1]), run_time=0.5)
self.play(Indicate(eq[2]), run_time=0.5)'''
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0, carry_out=True)
    assert not got.get("error"), got.get("error")
    kept = {e["name"]: e for e in json.loads((tmp_path / "p" / "carry.json").read_text()) if "name" in e}
    assert kept["eq"]["shown"] and kept["eq"]["top"]  # still one equation on screen, not loose letters
    assert "`eq` equation" in got["screen"] and "(no variable)" not in got["screen"].split("Map of the board")[0]


def test_two_lessons_made_in_the_same_second_get_their_own_folders(mock_config):
    st = Studio()
    a, b = st.create("one", {"engine": "manim"}), st.create("two", {"engine": "manim"})
    assert a["id"] != b["id"] and st.get(a["id"])["topic"] == "one" and st.get(b["id"])["topic"] == "two"


async def test_two_animations_on_one_object_in_one_play_are_flagged(tmp_path):
    _needs_manim()
    base = '''self.at(0)
net = Network([["x"], ["h"]], edges={"w_1": ("x", "h")})
self.place(net, "main")
self.play(FadeIn(net), run_time=0.5)
eq = M("a = 1")
self.place(eq, "side")
'''
    cases = {"value": ('self.play(net.set_value("x", 2), net.highlight("x"), run_time=1)', False),
             "lost": ("self.play(Write(eq), Indicate(eq), run_time=1)", True),
             "in_order": ("self.play(Succession(Write(eq), Indicate(eq)), run_time=1)", False),
             "both_in": ("self.play(FadeIn(eq), Write(eq[0]), run_time=1)", False),
             "nested_in": ("self.play(FadeIn(net), Create(net.edge('w_1')), run_time=1)", False)}
    for name, (line, flagged) in cases.items():
        got = await manim_engine.probe([base + line], tmp_path / name, LINES[:1], 3.0)
        assert not got.get("error"), (name, got.get("error"))
        assert any("two animations at once" in t for t in got["timing"]) == flagged, (name, got["timing"])
        if name == "value":  # the value written while its circle is indicated is visible
            assert '"2"' in [ln for ln in got["screen"].splitlines() if "`net`" in ln][0]
        if name == "both_in":  # the part brought in twice is there: the outer animation brought it in
            assert "a = 1" in [t[0] for t in got["texts"]]


async def test_a_board_with_parts_taken_away_still_comes_back(tmp_path):
    _needs_manim()
    step = NET.split("t = net.tag")[0] + '''self.play(FadeOut(net.value("h")), run_time=0.5)
self.play(net.set_value("w_2", 0.6), run_time=0.5)
eq = M("y", "=", "0.2", size=48)
self.place(eq, "side", at="top")
self.play(Write(eq), run_time=0.5)'''
    first = await manim_engine.probe([step], tmp_path / "a", LINES, 6.0, carry_out=True)
    assert not first.get("error") and first.get("carry"), first.get("error")
    nxt = 'self.at(0)\nnet = self.carried("net")\nself.play(net.highlight("w2"), net.set_value("h", 1.32), run_time=1)'
    got = await manim_engine.probe([nxt], tmp_path / "b", LINES, 6.0, head='net, eq = self.carried("net", "eq")',
                                   carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    assert got["screen"].count("`net` network") == 1  # asking for it again gives the same network, not a copy
    shown = " | ".join(t[0] for t in got["texts"])
    assert "1.32" in shown and "0.6" in shown and "`eq` equation" in got["screen"], shown


async def test_a_board_that_cannot_be_restored_says_so(tmp_path):
    _needs_manim()
    (tmp_path / "bad.pkl").write_bytes(b"not a board")
    got = await manim_engine.probe(["self.at(0)"], tmp_path / "p", LINES, 6.0, head='net = self.carried("net")',
                                   carry_in=tmp_path / "bad.pkl")
    assert "could not be restored" in (got.get("error") or "")


async def test_common_model_habits_draw_what_they_mean_and_read_as_drawn(tmp_path):
    """Code mid-size models wrote in a real run: a replacement never placed, picture methods called through
    .animate, a network brightened with set_opacity, a term faded out of an equation."""
    _needs_manim()
    code = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")},
              colors={"x": C.BLUE, "h": C.GREEN, "y": C.PURPLE})
self.place(net, "main")
net.set_opacity(0.3)
self.play(FadeIn(net), run_time=0.5)
self.play(net.animate.set_opacity(1.0), run_time=0.5)
calc = M("2", "\\\\cdot", "3", "=", "6", size=60)
self.place(calc, "side", at="top")
self.play(Write(calc), run_time=0.5)
self.play(net.animate.set_value("w_1", 0), Transform(calc[2], M("0", color=C.YELLOW, size=60)),
          Transform(calc[4], M("0", color=C.YELLOW, size=60)), run_time=0.5)
self.play(net.animate.highlight("w_2"), net.animate.set_value("w_2", 0.5), run_time=0.5)
eq = M("a", "+", "b", "=", "c", size=60)
self.place(eq, "side")
self.play(Write(eq), run_time=0.5)
self.play(FadeOut(eq[2]), run_time=0.5)
pq = M("p", "=", "q", size=60)
self.place(pq, "side", at="bottom")
self.play(Write(pq[0]), run_time=0.5)
v = View3D([-2, 2, 1], [-2, 2, 1], [0, 8, 2], labels=("w_1", "w_2", "L"))
v.surface(lambda x, y: x * x + y * y)
p = v.c2p(1, 1)
lab = v.label("w_1")'''
    got = await manim_engine.probe([code], tmp_path / "p", [{"text": "a", "start": 0.0, "end": 9.0}], 9.0)
    assert not got.get("error"), got.get("error")
    texts = [t[0] for t in got["texts"]]
    assert "w₁ = 0" in texts and "w₂ = 0.5" in texts  # set through .animate: the labels changed in place
    assert {"x", "h", "y"} <= set(texts)  # still readable after the network was brightened
    assert "2 · 0 = 0" in texts  # the unplaced "0"s took the places of the 3 and the 6
    assert "a + b = c" in texts  # a term taken out of a step of the working stays: no broken step on screen
    assert any('"b" is part of the step "a + b = c"' in t for t in got["timing"]), got["timing"]
    assert "p" in texts  # one part drawn on its own reads as itself
    others = [t for t in got["timing"] if "is part of the step" not in t]
    assert not got["problems"] and not others, got["problems"] + others


async def test_a_3d_point_outside_the_view_is_refused_with_its_range(tmp_path):
    _needs_manim()
    base = '''self.at(0)
v = View3D([-3, 3, 1], [-3, 3, 1], [0, 10, 2], labels=("w_1", "w_2", "L"))
self.place(v, "main")
v.surface(lambda x, y: x * x + y * y)
'''
    got = await manim_engine.probe([base + "p = v.path([(2, 2), (6, 6)])"], tmp_path / "out", LINES[:1], 3.0)
    assert "outside this view" in got["error"] and "w_1 -3..3" in got["error"], got["error"]
    got = await manim_engine.probe([base + "d = v.drop(2.9, 2.9)"], tmp_path / "high", LINES[:1], 3.0)
    assert "taller" in got["error"], got["error"]
    got = await manim_engine.probe([base + "d = v.drop(2, 2)\nself.play(FadeIn(v), run_time=1)"],
                                   tmp_path / "ok", LINES[:1], 3.0)
    assert not got.get("error"), got["error"]


async def test_a_number_line_reads_as_one_and_keeps_its_marks_on_the_board(tmp_path):
    _needs_manim()
    code = '''self.at(0)
w1 = ValueLine([0, 10, 1], length=4, color=C.BLUE)
self.place(w1, "side", at="top")
lab = M("w_1", color=C.BLUE)
self.beside(lab, w1, LEFT)
self.play(Create(w1), Write(lab), run_time=1)
self.play(FadeIn(w1.mark("w_1", 2)), run_time=1)'''
    got = await manim_engine.probe([code], tmp_path / "p", LINES[:1], 3.0)
    assert not got.get("error"), got.get("error")
    texts = [t[0] for t in got["texts"]]
    assert "(a number line numbered 0 to 10)" in texts and "7" not in texts, texts
    mark = [t for t in got["texts"] if t[0] == "w₁ = 2"][0]
    assert mark[4] <= 3.65, mark  # inside the content area, not cut by the top of the frame
    assert not got["problems"], got["problems"]


async def test_a_speech_bubble_goes_where_it_hides_nothing(tmp_path):
    _needs_manim()
    code = '''self.at(0)
eq = M("L = (t - y)^2", size=56)
self.place(eq, "bottom right")
s = Student()
self.beside(s, eq, LEFT)
note = M("y = 0.2", size=48)
self.beside(note, s, UR)
self.play(Write(eq), FadeIn(s), Write(note), run_time=1)
q = s.says("Why square it?")
self.play(FadeIn(q), run_time=1)'''
    got = await manim_engine.probe([code], tmp_path / "p", LINES[:1], 3.0)
    assert not got.get("error"), got.get("error")
    assert not [p for p in got["problems"] if "bubble" in p], got["problems"]
    assert not [p for p in got["problems"] if "y = 0.2" in p or "L = (t" in p], got["problems"]


async def test_sliders_values_and_unplayed_picture_animations(tmp_path):
    _needs_manim()
    base = '''self.at(0)
w = ValueLine([0, 10, 1], length=4, color=C.BLUE)
self.place(w, "side", at="top")
lab = M("w_1 = 2", color=C.BLUE)
self.beside(lab, w, LEFT)
self.play(Create(w), Write(lab), run_time=0.5)
'''
    # a picture method called on its own changes nothing: say so
    got = await manim_engine.probe([base + "w.set_value(5)\nself.wait(1)"], tmp_path / "unplayed", LINES[:1], 3.0)
    assert not got.get("error"), got.get("error")
    assert any("never played" in t and "set_value(5)" in t for t in got["timing"]), got["timing"]
    # played, the slider shows the value; the new "w_1 = 5" takes the old label's place
    step = base + '''new = M("w_1 = 5", color=C.BLUE)
self.place(new, "side", at="top")
self.play(w.set_value(5), Transform(lab, new), run_time=1)'''
    got = await manim_engine.probe([step], tmp_path / "played", LINES[:1], 3.0)
    assert not got.get("error"), got.get("error")
    assert not any("never played" in t for t in got["timing"]), got["timing"]
    texts = {t[0]: t for t in got["texts"]}
    assert "5" in texts and "w₁ = 5" in texts, texts
    before = await manim_engine.probe([base], tmp_path / "before", LINES[:1], 3.0)
    old = {t[0]: t for t in before["texts"]}["w₁ = 2"]
    assert abs(texts["w₁ = 5"][1] - old[1]) < 0.05 and abs(texts["w₁ = 5"][3] - old[3]) < 0.05


def test_axis_numbers_keep_to_the_axis_decimals(tmp_path, monkeypatch):
    import importlib.util
    _needs_manim()
    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    spec = importlib.util.spec_from_file_location("vtma_manim_t", ROOT / "vtma/engines/manim_runtime/vtma_manim.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._axis_numbers(0, 10, 1, 4, False) == [0, 5, 10]  # not 0, 2.5, 5, 7.5, 10 (drawn as "2" and "8")
    assert all(float(v).is_integer() for v in mod._axis_numbers(-7, 13, 1, 5, False))


async def test_working_stays_in_one_column_and_every_step_stays(tmp_path):
    """The working always goes in one place, each step under the last, and no step is taken away by the next one
    (the habits a model has: placing steps "at the bottom", turning each step into the next, an unplaced result)."""
    _needs_manim()
    lines = [{"text": t, "start": 3.0 * i, "end": 3.0 * i + 2.7} for i, t in enumerate("abcde")]
    net = NET.split("t = net.tag")[0]
    steps = [net, '''self.at(1)
full = M("L", "=", "(t", "-", "y)^2", size=48)
self.place(full, "side", at="top")
self.play(Write(full), run_time=1)
c1 = M("L", "=", "(1.0", "-", "0.2)^2", size=48)
self.place(c1, "side", at="bottom")
self.play(ReplacementTransform(full, c1), run_time=0.8)''', '''self.at(2)
c2 = M("L", "=", "0.8^2", size=48)
self.place(c2, "free")
self.play(TransformMatchingTex(c1, c2), run_time=0.8)
self.play(Transform(c2, M("L", "=", "0.64", size=48)), run_time=0.8)
w = M("w_2", "=", "0.2", size=44)
self.place(w, "side")
self.play(Write(w), run_time=0.5)''', '''self.at(3)
w_new = M("w_2", "=", "0.6", size=44)
self.place(w_new, "side")
self.play(ReplacementTransform(w, w_new), run_time=0.6)
far = M("y", "=", "0.2", size=44)
self.place(far, "bottom left")
self.play(Write(far), run_time=0.5)''']
    got = await manim_engine.probe(steps, tmp_path / "a", lines, 15.0, carry_out=True)
    assert not got.get("error"), got.get("error")
    col = [t for t in got["texts"] if t[1] > 1.5]  # [text, x0, x1, y0, y1] on the right of the board
    assert [t[0] for t in col] == ["L = (t - y)²", "L = (1.0 - 0.2)²", "L = 0.8²", "L = 0.64", "w₂ = 0.6"], col
    xs, tops = {t[1] for t in col}, [t[4] for t in col]
    assert max(xs) - min(xs) < 0.05 and tops == sorted(tops, reverse=True), col  # one column, top to bottom
    assert col[0][4] > 3.0 and min(xs) > 1.5  # from the top of the right part of the board
    assert any('"y = 0.2" is a step of working written away' in t for t in got["timing"]), got["timing"]
    assert got["problems"] == [], got["problems"]
    # the next part starts with the last part's working on screen; its first step takes the old working away and
    # starts at the top, and so does a new calculation after clear()
    nxt = '''self.at(0)
work = self.steps()
self.play(work.add(M("y", "=", "0.79", size=44)), run_time=0.8)'''
    again = '''self.at(1)
self.play(work.clear(), run_time=0.5)
self.play(work.add(M("a", "=", "1", size=44)), run_time=0.5)'''
    b = await manim_engine.probe([nxt, again], tmp_path / "b", lines, 15.0, head="self.carried()",
                                 carry_in=tmp_path / "a" / "carry.pkl")
    assert not b.get("error"), b.get("error")
    texts = {t[0]: t for t in b["texts"]}
    assert "a = 1" in texts and "L = 0.64" not in texts and abs(texts["a = 1"][4] - col[0][4]) < 0.05, b["texts"]
    first = await manim_engine.probe([nxt], tmp_path / "c", lines, 15.0, head="self.carried()",
                                     carry_in=tmp_path / "a" / "carry.pkl")
    texts = {t[0]: t for t in first["texts"]}
    assert "L = 0.64" not in texts and abs(texts["y = 0.79"][4] - col[0][4]) < 0.05, first["texts"]


async def test_a_note_or_arrow_placed_again_stays_where_it_belongs(tmp_path):
    """``self.place`` on a picture's note or on an arrow would carry it away from what it belongs to (a note over
    another label, an arrow pointing at nothing): it stays. Labels that touch are reported."""
    _needs_manim()
    step = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")}, values={"x": 2})
self.place(net, "main")
self.play(FadeIn(net), run_time=0.5)
goal = net.tag("y", "Target: 10", color=C.TEAL)
self.place(goal, "main")
self.play(Write(goal), net.set_value("h", 6), net.set_value("y", 12), run_time=0.5)
gap = arrow(net.value("y"), goal, color=C.RED)
self.place(gap, "main")
self.play(GrowArrow(gap), run_time=0.5)
work = self.steps()
for k in range(5):
    self.play(work.add(M("a_" + str(k), "=", str(k), size=48)), run_time=0.2)'''
    got = await manim_engine.probe([step], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert got["problems"] == [], got["problems"]
    texts = {t[0]: t for t in got["texts"]}
    y_node = [t for t in got["texts"] if t[0] == "12"][0]
    assert texts["Target: 10"][1] > y_node[2] and abs(texts["Target: 10"][3] - y_node[3]) < 0.4  # right of the output
    lines = sorted((t for t in got["texts"] if t[0].startswith("a")), key=lambda t: -t[4])
    assert len(lines) == 5 and all(a[3] > b[4] for a, b in zip(lines, lines[1:]))  # under each other, none on the note


def test_letters_that_just_touch_are_reported(tmp_path, monkeypatch):
    import importlib.util
    _needs_manim()
    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    spec = importlib.util.spec_from_file_location("vtma_manim_t", ROOT / "vtma/engines/manim_runtime/vtma_manim.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    a = {"desc": "h", "box": (0, 0, 0.2, 0.3), "glyphs": [(0, 0, 0.2, 0.3)]}
    b = {"desc": "Target: 10", "box": (-0.5, 0.295, 1.0, 0.6), "glyphs": [(-0.05, 0.295, 0.25, 0.6)]}
    assert rt._too_close([a, b]), "letters within 0.01 of each other were neither an overlap nor too close"


def test_words_in_a_formula_are_upright_and_read_back_plainly(tmp_path, monkeypatch):
    import importlib.util
    _needs_manim()
    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    spec = importlib.util.spec_from_file_location("vtma_manim_t", ROOT / "vtma/engines/manim_runtime/vtma_manim.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    u = rt._upright_words
    assert u("Target : 0") == "\\text{Target} : 0"  # not the italic product T*a*r*g*e*t
    assert u("Loss L = 2") == "\\text{Loss } L = 2" and u("x is positive") == "x \\text{ is positive}"
    assert u("w_{old} = 3") == "w_{\\text{old}} = 3" and u("max") == "\\max "
    for same in ("L = (t - y)^2", "\\frac{\\partial L}{\\partial w_1}", "\\text{Loss} = 0.64", "dL/dw", "\\sigma(z)"):
        assert u(same) == same
    assert rt.tex_to_unicode("L_{\\text{total}} = 4") == "L_(total) = 4"  # once crashed the screen check
    assert rt.tex_to_unicode("a_{}") == "a"


async def test_labels_and_arrows_leave_with_their_object_and_column_lines_stay_put(tmp_path):
    _needs_manim()
    step = '''self.at(0)
curve = Plot(lambda x: x**2, x_range=[-1, 1, 1], y_range=[0, 1, 1])
self.place(curve, "main")
name = T("slope", size=34)
self.beside(name, curve, DOWN)
sq = shaded(Square(1), C.BLUE)
self.beside(sq, curve, RIGHT)
link = arrow(sq, curve)
mark = curve.dot(0.5, label="half")
self.play(Create(curve), FadeIn(name), FadeIn(sq), GrowArrow(link), FadeIn(mark), run_time=0.5)
work = self.steps()
a = M("w_1", "=", "2", size=44)
b = M("\\text{slope}_x", "=", "4", size=44)
self.play(work.add(a), run_time=0.3)
self.play(work.add(b), run_time=0.3)
self.place(a, "side")
self.beside(b, sq, DOWN)
self.play(FadeOut(curve), run_time=0.5)'''
    got = await manim_engine.probe([step], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    shown = [t[0] for t in got["texts"]]
    assert "slope" not in shown and "half" not in shown, shown  # its name and its dots went with the plot
    assert "→" not in got["screen"] and "arrow" not in got["screen"].split("Map of the board")[0].lower(), got["screen"]
    col = sorted((t for t in got["texts"] if t[0] in ("w₁ = 2", "slopeₓ = 4", "slope_x = 4", "slope_(x) = 4")),
                 key=lambda t: -t[4])
    assert [t[0] for t in col][:1] == ["w₁ = 2"] and len(col) == 2, got["texts"]  # still in order, "\\t" kept
    assert abs(col[0][1] - col[1][1]) < 0.05 and col[0][3] > col[1][4]


async def test_lines_of_the_working_column_stay_where_it_wrote_them(tmp_path):
    _needs_manim()
    first = '''self.at(0)
work = self.steps()
a = M("y", "=", "6 \\\\cdot 2.1", size=44)
b = M("y", "=", "12.6", size=44)
c = M("L", "=", "(12.6 - 10)^2", size=44)
self.play(work.add(a), run_time=0.3)
self.play(work.add(b), run_time=0.3)
self.play(work.add(c), run_time=0.3)'''
    moves = '''self.at(1)
self.play(a.animate.shift(RIGHT * 1.5), b.animate.shift(LEFT * 0.6).set_color(C.RED), run_time=0.5)
c.shift(DOWN * 1.7)
self.play(Indicate(c), run_time=0.5)'''
    before = await manim_engine.probe([first], tmp_path / "a", LINES, 6.0)
    after = await manim_engine.probe([first, moves], tmp_path / "b", LINES, 6.0)
    assert not before.get("error") and not after.get("error"), (before.get("error"), after.get("error"))
    where = {t[0]: (round(t[1], 2), round(t[3], 2)) for t in before["texts"]}
    assert {t[0]: (round(t[1], 2), round(t[3], 2)) for t in after["texts"]} == where, after["texts"]
    held = [t for t in after["timing"] if "was moved by hand, so the move was undone" in t]
    assert len(held) == 3 and '"y = 12.6"' in " ".join(held), after["timing"]


async def test_a_ball_on_a_3d_surface_moves_with_its_labels_and_nothing_piles_up(tmp_path):
    _needs_manim()
    first = '''self.at(0)
view = View3D([-3, 3, 1], [-3, 3, 1], [0, 18, 3], labels=("w_1", "w_2", "L"))
self.place(view, "main")
bowl = view.surface(lambda x, y: x**2 + y**2, colors=[C.BLUE, C.YELLOW])
ball = view.dot(2, 2, color=C.PURPLE)
l1 = view.label("w_1 = 2", 2, 2, color=C.BLUE)
l2 = view.label("w_2 = 2", 2, 2, color=C.BLUE)
self.place(l1, "main")
self.place(l2, "main")
self.play(FadeIn(view), run_time=0.5)'''
    move = '''self.at(1)
self.play(ball.animate.move_to(view.dot(1, 2)), run_time=1.0)
l1_new = M("w_1 = 1", color=C.BLUE)
self.beside(l1_new, ball, RIGHT)
self.play(ReplacementTransform(l1, l1_new), run_time=0.5)'''
    turn = '''self.at(2)
self.play(view.rotate_view(45), run_time=1.0)'''
    got = await manim_engine.probe([first, move, turn], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    texts = {t[0]: t for t in got["texts"]}
    assert "w₁ = 1" in texts and "w₂ = 2" in texts and "w₁ = 2" not in texts, got["texts"]
    a, b = texts["w₁ = 1"], texts["w₂ = 2"]
    apart = a[2] < b[1] or b[2] < a[1] or a[4] < b[3] or b[4] < a[3]
    assert apart, (a, b)  # the old label is gone from the view: nothing lands on "w_2 = 2"
    assert not [p for p in got["problems"] if "w₁" in p or "w₂" in p], got["problems"]
    # The second dot was only a place: the view has one dot, and it is at (1, 2) after the turn.
    assert got["screen"].count("dot") <= got["screen"].count("ball") + 2, got["screen"]


async def test_a_second_picture_finds_free_room_or_is_reported_over_the_first(tmp_path):
    _needs_manim()
    net = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")}, values={"x": 2, "h": 6, "y": 24})
self.place(net, "main")
self.play(Create(net), run_time=0.5)'''
    placed = '''self.at(1)
plot = Plot(lambda w: (6 * w - 10) ** 2, x_range=[1, 6, 1], y_range=[0, 400, 100], x_label="w_2", y_label="L",
            width=4, height=3)
self.place(plot, "main", at="right")
self.play(Create(plot), run_time=0.5)'''
    got = await manim_engine.probe([net, placed], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert not [p for p in got["problems"] if "drawn over each other" in p], got["problems"]
    by_hand = placed.replace('self.place(plot, "main", at="right")', 'plot.move_to(net.get_center())')
    got = await manim_engine.probe([net, by_hand], tmp_path / "b", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert any("a Plot and a Network are drawn over each other" in p or "a Network and a Plot are drawn over each other" in p
               for p in got["problems"]), got["problems"]


async def test_working_written_by_hand_during_a_calculation_joins_the_column(tmp_path):
    _needs_manim()
    first = '''self.at(0)
work = self.steps()
d1 = M("2 \\\\cdot (24 - 10)", "=", "28", size=44)
self.play(work.add(d1), run_time=0.3)'''
    by_hand = '''self.at(1)
prod = M("28 \\\\cdot 4 \\\\cdot 2", "=", "224", size=44).to_edge(DOWN, buff=0.8).shift(RIGHT * 3)
link = arrow(d1, prod)
self.play(Write(prod), GrowArrow(link), run_time=0.5)'''
    got = await manim_engine.probe([first, by_hand], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    col = {t[0]: t for t in got["texts"] if "=" in t[0]}
    a, b = col["2 · (24 - 10) = 28"], col["28 · 4 · 2 = 224"]
    assert 0 < a[3] - b[4] < 0.8, (a, b)  # right under the step before, not at the bottom of the board
    assert not got["problems"], got["problems"]


async def test_a_network_keeps_its_layout_and_a_step_is_not_faded_mid_calculation(tmp_path):
    _needs_manim()
    first = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w1": ("x", "h"), "w2": ("h", "y")})
self.place(net, "main")
self.play(Create(net), run_time=0.3)
self.play(net.set_value("x", "x = 2"), run_time=0.3)
again = net.tag("x", "x_{} = 2")
self.play(FadeIn(again), run_time=0.2)
self.play(Indicate(again), run_time=0.2)
work = self.steps()
a = M("L", "=", "(12 - 10)^2", size=44)
self.play(work.add(a), run_time=0.3)'''
    second = '''self.at(1)
self.play(net.node("x").animate.shift(DOWN * 0.7), run_time=0.3)
b = M("L", "=", "(12 - 10)^2", "=", "4", size=44)
self.play(FadeOut(a), work.add(b), run_time=0.3)'''
    before = await manim_engine.probe([first], tmp_path / "a", LINES, 6.0)
    after = await manim_engine.probe([first, second], tmp_path / "b", LINES, 6.0)
    assert not before.get("error") and not after.get("error"), (before.get("error"), after.get("error"))
    shown = [t[0] for t in after["texts"]]
    assert shown.count("2") == 1 and "x = 2" not in shown, shown  # the value inside the node, its name above it
    assert "x = 2" not in after["screen"], after["screen"]  # the tag that only repeats it is the value itself
    assert "L = (12 - 10)² = 4" in shown and "L = (12 - 10)²" in shown, shown  # the step before stays
    x_before = next(t for t in before["texts"] if t[0] == "2")
    x_after = next(t for t in after["texts"] if t[0] == "2")
    assert abs(x_before[3] - x_after[3]) < 0.05, (x_before, x_after)  # the node did not move
    notes = " ".join(after["timing"])
    assert "moved by hand, so the move was undone" in notes and "so it was kept" in notes, after["timing"]


async def test_an_equation_written_part_by_part_stays_on_one_row(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("w_1", "=", "2", size=48)
self.play(work.add(a), run_time=0.3)
loss = M("L", "=", "2^2", "+", "2^2", size=48)
self.play(work.add(loss[0:2]), run_time=0.3)
self.play(work.add(loss[2]), run_time=0.3)
self.play(work.add(loss[3:5]), run_time=0.3)
b = M("L", "=", "8", size=48)
self.play(work.add(b), run_time=0.3)
half = M("y", "=", "6", "+", "6", size=48)
self.play(work.add(half[0:2]), run_time=0.3)
self.play(work.add(half), run_time=0.3)
self.play(FadeOut(b), work.add(M("y", "=", "12", size=48)), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    rows = sorted((t for t in got["texts"] if t[0].startswith(("w", "L"))), key=lambda t: -t[4])
    assert [t[0] for t in rows] == ["w₁ = 2", "L = 2² + 2²", "L = 8"], got["texts"]
    assert rows[0][4] > rows[1][4] > rows[2][4] and abs(rows[1][1] - rows[2][1]) < 0.6, rows  # one row each, in order
    ys = sorted((t for t in got["texts"] if t[0].startswith("y")), key=lambda t: -t[4])
    assert [t[0] for t in ys] == ["y = 6 + 6", "y = 12"] and ys[0][3] < rows[2][3], ys  # the rest at once; L = 8 stays


async def test_a_calculation_written_as_a_label_goes_to_the_column(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
self.play(work.add(M("y", "=", "6 \\\\cdot 2 = 12", size=44)), run_time=0.3)
line = ValueLine([8, 14, 1], length=5)
self.place(line, "main")
self.play(Create(line), run_time=0.3)
br = Brace(Line(line.line.n2p(10), line.line.n2p(12)), DOWN)
gap = M("12 - 10 = 2", size=40)
self.beside(gap, br, DOWN)
name = M("t = 10", size=36)
self.beside(name, line, UP)
self.play(GrowFromCenter(br), Write(gap), Write(name), run_time=0.3)
self.play(FadeOut(br), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    first, gap = t["y = 6 · 2 = 12"], t["12 - 10 = 2"]  # the calculation stays (it left the brace) ...
    assert gap[3] < first[3] and abs(gap[1] - first[1]) < 1.0, (first, gap)  # ... under the step before it
    assert "t = 10" in t and t["t = 10"][1] < first[1] - 0.5, t  # a value label stays with its picture
    assert "is a calculation, so it was written in the working column" in " ".join(got["timing"]), got["timing"]


async def test_the_last_parts_working_leaves_together_and_this_parts_steps_stay(tmp_path):
    _needs_manim()
    first = await manim_engine.probe([NET, WORK], tmp_path / "a", LINES, 6.0, carry_out=True)
    assert not first.get("error") and first.get("carry"), first.get("error")
    head = manim_engine.carried_line([], True)
    nxt = '''self.at(0)
work = self.steps()
old = list(work.items)
a = M("y", "=", "2 \\\\cdot 0.6 = 1.2", size=44)
self.play(work.add(a), run_time=0.3)
self.play(FadeOut(old[1]), run_time=0.3)
b = M("L", "=", "(1.2 - 1)^2 = 0.04", size=44)
self.play(work.add(b), run_time=0.3)
self.play(FadeOut(a), run_time=0.3)
self.play(FadeOut(old[0]), run_time=0.3)'''
    got = await manim_engine.probe([nxt], tmp_path / "b", LINES, 6.0, head=head, carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    shown = {t[0]: t for t in got["texts"]}
    assert not any(k.startswith("L = (y") or k == "L = 0.64" for k in shown), shown  # all of the old working left
    ya, lb = shown["y = 2 · 0.6 = 1.2"], shown["L = (1.2 - 1)² = 0.04"]  # this part's steps stay, in order ...
    before = json.loads((tmp_path / "a" / "probe.json").read_text())["texts"]
    top = max(t[4] for t in before if t[0].startswith("L = (y"))
    assert ya[4] > lb[4] and abs(ya[4] - top) < 0.1, (ya, lb, top)  # ... from the top of the column
    assert "was faded out in the middle of the calculation, so it was kept" in " ".join(got["timing"])


async def test_a_calculation_turned_into_its_result_stays_above_it(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("2", "\\\\cdot", "3", size=48)
self.play(work.add(a), run_time=0.3)
b = M("6", size=48)
self.play(ReplacementTransform(a, b), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    assert "2 · 3" in t and "6" in t and t["6"][4] < t["2 · 3"][3], got["texts"]  # the working stays, the result under it


async def test_a_clear_followed_by_the_next_step_keeps_the_steps(tmp_path):
    """Clearing the column and then writing the next step would take each step away as the next comes: they stay.
    A clear followed by something else still clears."""
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("12", "-", "10", "=", "2", size=48)
self.play(work.add(a), run_time=0.3)
work = self.steps()
self.play(work.clear(), run_time=0.3)
b = M("(12 - 10)^2", size=48)
self.play(
    work.add(b),
    run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    assert "12 - 10 = 2" in t and "(12 - 10)²" in t and t["(12 - 10)²"][4] < t["12 - 10 = 2"][3], got["texts"]
    assert "work.clear() was followed by the next step, so the steps were kept" in " ".join(got["timing"])
    done = code + '''
self.wait(0.2)
self.play(work.clear(), run_time=0.3)
self.play(FadeIn(Circle()), run_time=0.3)'''
    got = await manim_engine.probe([done], tmp_path / "b", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert not any("12 - 10" in x[0] for x in got["texts"]), got["texts"]


async def test_the_column_moves_as_one_block_when_something_is_in_its_way(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("L", "=", "(12 - 10)^2", size=48)
self.play(work.add(a), run_time=0.3)
wall = Rectangle(width=0.2, height=3.0).move_to(a.get_corner(DL) + DOWN * 1.9 + RIGHT * 0.6)
self.play(FadeIn(wall), run_time=0.3)
b = M("L", "=", "2^2", size=48)
self.play(work.add(b), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    a, b = t["L = (12 - 10)²"], t["L = 2²"]
    assert 0 < a[3] - b[4] < 0.6 and abs(a[1] - b[1]) < 0.05, got["texts"]  # b right under a, as one block
    assert "the working column moved, all its steps together" in " ".join(got["timing"]), got["timing"]


async def test_a_label_placed_on_the_side_leaves_the_next_rows_free(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("L", "=", "(12 - 10)^2", size=48)
self.play(work.add(a), run_time=0.3)
name = T("Loss", size=32)
self.place(name, "side", at="top")
self.play(FadeIn(name), run_time=0.3)
b = M("L", "=", "2^2", "=", "4", size=48)
self.play(work.add(b), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    a, b, name = t["L = (12 - 10)²"], t["L = 2² = 4"], t["Loss"]
    assert 0 < a[3] - b[4] < 0.6, got["texts"]  # the next step right under the last one
    assert name[4] < b[3] or name[3] > a[4] or name[1] > max(a[2], b[2]), got["texts"]  # nor is the label


async def test_a_part_taken_out_of_a_step_stays_in_it(tmp_path):
    """FadeOut(step[6]) or ReplacementTransform(step[6], label) would leave "4 · 6 =" in the column: the part stays."""
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
s = M("g", "=", "4", "\\\\cdot", "6", "=", "24", size=48)
self.play(work.add(s), run_time=0.3)
pin = M("g = 24", size=36)
self.place(pin, "main")
self.play(FadeOut(s[6]), FadeIn(pin), run_time=0.3)
pin2 = M("24", size=36)
self.place(pin2, "main", at="bottom")
self.play(ReplacementTransform(s[6], pin2), run_time=0.3)
t = M("k", "=", "4", "\\\\cdot", "2", size=48)
self.play(work.add(t), run_time=0.3)
rest = M("=", "8", size=48)
self.beside(rest, t, RIGHT)
self.play(Write(rest), run_time=0.3)
self.play(FadeOut(rest), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    texts = {t[0]: t for t in got["texts"]}
    assert "g = 4 · 6 = 24" in texts and "g = 24" in texts and "24" in texts, texts
    assert "is part of the step" in " ".join(got["timing"]), got["timing"]
    k, rest = texts["k = 4 · 2"], texts["= 8"]  # the rest of a step written beside it stays with it
    assert abs(rest[3] - k[3]) < 0.2 and 0 < rest[1] - k[2] < 0.5, (k, rest)


async def test_a_brace_in_the_way_of_the_working_makes_way_when_the_column_cannot_move(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("L", "=", "(12 - 10)^2", size=48)
self.play(work.add(a), run_time=0.3)
mark = Brace(Rectangle(width=0.1, height=5.6).move_to(a.get_corner(DL) + DOWN * 3.0 + RIGHT * 1.0), RIGHT)
self.play(Create(mark), run_time=0.3)
b = M("L", "=", "(12 - 10)^2", "=", "4", size=48)
self.play(work.add(b), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    a, b = t["L = (12 - 10)²"], t["L = (12 - 10)² = 4"]
    assert 0 < a[3] - b[4] < 0.6, got["texts"]  # right under the step before, not below the brace
    assert "so it was taken away" in " ".join(got["timing"]), got["timing"]


async def test_a_label_put_on_a_step_goes_to_a_free_place(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("12", "-", "10", "=", "2", size=48)
self.play(work.add(a), run_time=0.3)
b = M("(12 - 10)^2", size=48)
self.play(work.add(b), run_time=0.3)
name = T("Loss", size=48)
name.next_to(b, UP, buff=0.1)
self.play(Write(name), run_time=0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    t = {x[0]: x for x in got["texts"]}
    a, name = t["12 - 10 = 2"], t["Loss"]
    assert name[2] < a[1] or name[1] > a[2] or name[3] > a[4] or name[4] < a[3], got["texts"]  # not on the step
    assert "was put on a step of the working" in " ".join(got["timing"]), got["timing"]


async def test_a_picture_shown_piece_by_piece_comes_back_on_the_next_board(tmp_path):
    _needs_manim()
    built = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")})
self.place(net, "main")
self.play(FadeIn(net.node("x")), Create(net.edge("w_1")), FadeIn(net.node("h")), run_time=0.5)'''
    first = await manim_engine.probe([built], tmp_path / "a", LINES, 6.0, carry_out=True)
    assert not first.get("error"), first.get("error")
    board = json.loads((tmp_path / "a" / "carry.json").read_text())
    assert {"name": "net", "kind": "Network", "shown": True, "top": True} in board
    nxt = '''self.at(0)
self.play(net.set_value("h", 3), run_time=0.5)'''
    got = await manim_engine.probe([nxt], tmp_path / "b", LINES, 6.0, head=manim_engine.carried_line(["net"]),
                                   carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    screen = got["screen"]
    # the pieces that were showing, named by the calls that reach them; the node never shown stays away
    assert '`net.node("x")` circle' in screen and '`net.edge("w_1")` line' in screen and '"3"' in screen
    assert 'net.node("y")' not in screen and 'net.edge("w_2")' not in screen


async def test_pieces_of_one_formula_finish_their_row(tmp_path):
    _needs_manim()
    code = '''self.at(0)
work = self.steps()
a = M("\\\\hat y =", size=44)
self.play(work.add(a), run_time=0.3)
b = M("w_1 x_1", size=44)
self.play(work.add(b), run_time=0.3)
c = M("+", size=44)
self.play(work.add(c), run_time=0.3)
d = M("w_2 x_2", size=44)
self.play(work.add(d), run_time=0.3)
e = M("= 0 + 1", size=44)
self.play(work.add(e), run_time=0.3)
self.wait(0.5)
self.play(work.clear(), run_time=0.3)
self.wait(0.3)'''
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    timed = " ".join(got["timing"])
    assert "finishes the step above was written on the same row" in timed, got["timing"]
    assert not got["texts"], got["texts"]  # the clear took the whole row, pieces and all
    code_mid = code.split("self.wait(0.5)")[0]
    got = await manim_engine.probe([code_mid], tmp_path / "b", LINES, 6.0)
    t = {x[0]: x for x in got["texts"]}
    a = next(v for k, v in t.items() if k.endswith("y ="))
    b, c, d, e = (t[k] for k in ("w₁ x₁", "+", "w₂ x₂", "= 0 + 1"))
    for left, right in ((a, b), (b, c), (c, d)):  # one row, left to right
        assert abs((left[3] + left[4]) / 2 - (right[3] + right[4]) / 2) < 0.15 and right[1] > left[2] - 0.01
    assert e[4] < a[3]  # a step that starts with "=" goes under it


async def test_a_surface_drawn_from_the_wrong_formula_shows_in_the_check(tmp_path):
    """The on-screen check reads text, so each plotted surface and curve is listed with a few of its values; and two
    slips models make in what they write are read as meant."""
    _needs_manim()
    step = '''self.at(0)
v = View3D([0, 4, 1], [0, 4, 1], [0, 10, 2], labels=("w_1", "w_2", "L"), size=4)
v.surface(lambda a, b: ((a - 2) ** 2 + (b - 2) ** 2 + (a + b - 4) ** 2) / 3)
self.place(v, "main")
self.play(FadeIn(v), run_time=0.5)
pair = M(r"(mathbf{-10}, mathbf{-8})")
lab = T("w_1 = 0", size=32)
self.place(pair, "side", at="top")
self.place(lab, "side", at="bottom")
self.play(Write(pair), Write(lab), run_time=0.5)'''
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    texts = [t[0] for t in got["texts"]]
    graph = next(t for t in texts if t.startswith("graph: surface"))
    assert "over (w₁, w₂)" in graph and "(0, 0) → 8" in graph and "(2, 2) → 0" in graph, graph
    assert "lowest 0 at (2, 2)" in graph, graph
    assert "(-10, -8)" in texts, texts  # the bold command, not the letters m a t h b f
    assert "w₁ = 0" in texts, texts  # a subscript, not an underscore


async def test_a_step_written_part_by_part_stays_in_the_column(tmp_path):
    """A step put in the column and then written one part at a time (only its parts reach the scene) is still the
    column's first row: when the column is full it leaves first, and no later row is moved up onto it."""
    _needs_manim()
    rows = "\n".join(f'self.play(work.add(M("a_{{{k}}}", "=", "{k} + {k} + {k}", "=", "{3 * k}")), run_time=0.1)'
                     for k in range(1, 15))
    step = f'''self.at(0)
work = self.steps()
self.play(work.clear(), run_time=0.1)
miss = M("y", "-", "t", "=", "6", "-", "8", "=", "-2")
self.place(miss, "side", at="top")
self.play(LaggedStart(*[Write(p) for p in miss], lag_ratio=0.1), run_time=0.5)
self.at(1)
{rows}'''
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    boxes = {t[0]: t[1:] for t in got["texts"]}
    assert "a₁₄ = 14 + 14 + 14 = 42" in boxes, boxes
    for text, (a0, a1, b0, b1) in boxes.items():
        for other, (c0, c1, d0, d1) in boxes.items():
            if text < other:
                assert b1 < d0 or b0 > d1 or a1 < c0 or a0 > c1, (text, other, boxes)  # no row on another


async def test_parts_of_a_mathtex_written_one_by_one_share_a_row(tmp_path):
    """MathTex(...) made by hand, not with M(...): its parts written one after another still go on one row."""
    _needs_manim()
    step = """self.at(0)
work = self.steps()
rule = MathTex(r"\\hat{y}=", r"w_1", r"x_1", r" + ", r"w_2", r"x_2", font_size=48)
self.play(work.add(rule[0]), run_time=0.3)
self.play(work.add(rule[1:3]), run_time=0.3)
self.play(work.add(rule[3:6]), run_time=0.3)"""
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    rule = next(t for t in got["texts"] if "w₂ x₂" in t[0])
    assert rule[4] - rule[3] < 0.7, got["texts"]  # one row, not three stacked


async def test_a_calculation_built_from_pieces_goes_under_the_last_step(tmp_path):
    """A step written as a row of separate pieces (VGroup(T("w₂"), T("="), ...)) and placed at the top of the side
    is still a step of working: it goes under the step before it, not above it. "w₁" in a text is set as maths."""
    _needs_manim()
    step = """self.at(0)
work = self.steps()
p1 = VGroup(T("w₁"), T("="), T("1.5"), T("+"), T("0.16"), T("="), T("1.66")).arrange(RIGHT, buff=0.15)
work.add(p1)
self.place(p1, "side", at="top")
self.play(FadeIn(p1), run_time=0.3)
p2 = VGroup(T("w₂"), T("="), T("2"), T("+"), T("0.12"), T("="), T("2.12")).arrange(RIGHT, buff=0.15)
self.place(p2, "side", at="top")
lab = T("g₂ = 12")
self.place(lab, "main")
flag = T("set as text" if isinstance(lab, Text) else "set as maths")
self.place(flag, "main")
chem = T("CO₂ escapes")
self.place(chem, "main")
self.play(FadeIn(p2), FadeIn(lab), FadeIn(flag), FadeIn(chem), run_time=0.3)"""
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    y = {t[0]: (t[3] + t[4]) / 2 for t in got["texts"]}
    assert 0.3 < y["1.66"] - y["2.12"] < 1.0, got["texts"]  # the second update is the next row of the column
    assert "set as maths" in y and "g₂ = 12" in y, got["texts"]
    assert "CO₂ escapes" in y  # a chemical formula is not a variable: it stays text


async def test_a_line_made_bigger_changes_in_place_and_is_not_written_twice(tmp_path):
    """Transform(eq, M(<the same formula>, size=52)) resizes a line of the working column; it is not a new step, so
    the column does not get a second copy of it, and the bigger line still fits on the board."""
    _needs_manim()
    step = """self.at(0)
work = self.steps()
self.play(work.add(M(r"\\nabla L = (-10, -8)", size=52)), run_time=0.3)
e = M(r"\\eta\\nabla L = 0.1(-10, -8) = (-1, -0.8)", size=40)
self.play(work.add(e), run_time=0.3)
self.play(Transform(e, M(r"\\eta\\nabla L = 0.1(-10, -8) = (-1, -0.8)", size=44)), run_time=0.3)
w = M(r"w_{\\text{next}} = (0, 1) - (-1, -0.8) = (1, 1.8)", size=44)
self.play(work.add(w), run_time=0.3)
self.play(Transform(e, M(r"\\eta\\nabla L = 0.1(-10, -8) = (-1, -0.8)", size=60)), run_time=0.3)
self.play(Transform(w, M(r"w_{\\text{next}} = (0, 1) - (-1, -0.8) = (1, 1.8)", size=48)), run_time=0.3)"""
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    rows = [t for t in got["texts"] if "(-1, -0.8)" in t[0]]
    assert len(rows) == 2, got["texts"]  # the η line and the next line, each once
    assert all(t[2] <= 7.1 for t in got["texts"]), got["texts"]  # nothing pushed off the right edge


async def test_dollar_signs_inside_a_formula_are_not_drawn(tmp_path):
    """M(r"$\\eta = 0.5$"): a formula is maths already, so its dollars are not drawn as dollar signs; words between
    pairs of them are set as text, and a price written "\\$5" keeps its sign."""
    _needs_manim()
    step = """self.at(0)
a = M(r"$\\eta = 0.5$", size=36)
b = M(r"$\\frac{1}{3}$" + " bounce", size=36)
c = M(r"\\text{price } \\$5", size=36)
flag = T("drawn" if "$" in a.tex_string + b.tex_string else "not drawn")
for m in (a, b, c, flag):
    self.place(m, "main")
self.play(FadeIn(a), FadeIn(b), FadeIn(c), FadeIn(flag), run_time=0.3)"""
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    texts = [t[0] for t in got["texts"]]
    assert "not drawn" in texts and "η = 0.5" in texts and "1/3 bounce" in texts and "price $5" in texts, texts


async def test_a_full_column_moves_up_only_as_far_as_its_own_first_row(tmp_path):
    """The column's top is set by its first calculation. A label put there later (not a step) pushes the next
    calculation down; when that one fills the column and its first rows leave, the rest move up to where the column
    starts now, not onto that formula."""
    _needs_manim()
    rows = "\n".join(f'self.play(work.add(M("a_{{{k}}}", "=", "{k} + {k} + {k}", "=", "{3 * k}")), run_time=0.2)'
                     for k in range(1, 15))
    step = f'''self.at(0)
work = self.steps()
self.play(work.add(M("b", "=", "1 + 1", "=", "2")), run_time=0.2)
self.play(work.clear(), run_time=0.2)
top = T("our guess", size=36)
self.place(top, "side", at="top")
self.play(Write(top), run_time=0.3)
{rows}'''
    got = await manim_engine.probe([step], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    boxes = {t[0]: t[1:] for t in got["texts"]}
    x0, x1, y0, y1 = boxes["our guess"]
    for text, (a0, a1, b0, b1) in boxes.items():
        if text.startswith("a"):
            assert b1 < y0 or b0 > y1 or a1 < x0 or a0 > x1, (text, boxes)  # no row of the column on it
    assert "a₁₄ = 14 + 14 + 14 = 42" in boxes and "a₁ = 1 + 1 + 1 = 3" not in boxes, boxes  # full: the first left


TUCK_NET = '''self.at(0)
net = Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")},
              values={"x": 2, "h": 1.0, "y": 0.2, "w_1": 0.5, "w_2": 0.2})
self.place(net, "main")
lab = T("our network", size=36)
self.beside(lab, net, DOWN)
self.play(FadeIn(net), Write(lab), run_time=0.5)
work = self.steps()
self.play(work.add(M("y", "-", "t", "=", "0.2 - 1", "=", "-0.8", size=48)), run_time=0.3)'''
LONG_STEP = '''self.play(work.add(M(r"\\frac{\\partial L}{\\partial w_2} = 2(y - t) \\cdot h = 2(-0.8)(1.0) = -1.6", size=48)),
          run_time=0.3)'''


async def test_a_tucked_picture_is_a_framed_thumbnail_and_the_working_gets_its_room(tmp_path):
    """self.tuck(net) keeps the picture in view as a small framed copy in the top-left corner (with its label), and
    the working column moves into the room it leaves, so a long step is written at full size. The small copy is not
    reported as text too small to read. self.untuck(net) puts the picture back exactly where it was."""
    _needs_manim()
    tuck = "self.at(1)\nself.play(self.tuck(net), run_time=1)\n" + LONG_STEP
    got = await manim_engine.probe([TUCK_NET, tuck], tmp_path / "p", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    box = {t[0]: t[1:] for t in got["texts"]}
    assert box["w₁ = 0.5"][0] < -5 and box["w₁ = 0.5"][2] > 2.8  # x0 < -5, y0 > 2.8: the top-left corner
    assert box["our network"][0] < -3.5 and box["our network"][2] > 2  # the label went with it
    step = next(k for k in box if k.startswith("(∂ L)"))
    assert box[step][0] < 0 and box[step][1] - box[step][0] > 7.5  # the column took the room, at full size
    assert box["y - t = 0.2 - 1 = -0.8"][0] == box[step][0]  # the steps still start at one place, in order
    assert box["y - t = 0.2 - 1 = -0.8"][2] > box[step][3]
    assert "frame of the tucked picture" in got["screen"] and "tucked in a corner" in got["screen"]
    assert not any("too small" in p for p in got["problems"]), got["problems"]
    assert not got["timing"], got["timing"]  # no move of the picture was undone

    back = "self.at(1)\nself.play(self.tuck(net), run_time=1)\nself.play(work.add(M('L', '=', '0.64')), run_time=0.3)\n" \
           "self.play(self.untuck(net), run_time=1)"
    got2 = await manim_engine.probe([TUCK_NET, back], tmp_path / "q", LINES, 6.0)
    first = await manim_engine.probe([TUCK_NET], tmp_path / "r", LINES, 6.0)
    assert not got2.get("error"), got2.get("error")
    b2, b1 = {t[0]: t[1:] for t in got2["texts"]}, {t[0]: t[1:] for t in first["texts"]}
    for k in ("w₁ = 0.5", "our network"):  # back where it was, at its size
        assert all(abs(a - b) < 0.03 for a, b in zip(b2[k], b1[k])), (k, b2[k], b1[k])
    assert b2["L = 0.64"][0] >= 1.6 and b2["y - t = 0.2 - 1 = -0.8"][0] >= 1.6  # the column is back on the right
    assert "frame of the tucked picture" not in got2["screen"]


async def test_a_tucked_picture_stays_tucked_in_the_next_part(tmp_path):
    _needs_manim()
    first = await manim_engine.probe([TUCK_NET, "self.at(1)\nself.play(self.tuck(net), run_time=1)"],
                                     tmp_path / "a", LINES, 6.0, carry_out=True)
    assert not first.get("error"), first.get("error")
    kept = [e["name"] for e in json.loads((tmp_path / "a" / "carry.json").read_text()) if "name" in e]
    assert "net" in kept and not any(n.startswith("__") for n in kept)
    head = manim_engine.carried_line(kept)
    nxt = "self.at(0)\nwork = self.steps()\n" + LONG_STEP + "\nself.at(1)\nself.play(self.untuck(), run_time=1)"
    got = await manim_engine.probe([nxt.split("\nself.at(1)")[0]], tmp_path / "b", LINES, 6.0, head=head,
                                   carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    box = {t[0]: t[1:] for t in got["texts"]}
    assert box["w₁ = 0.5"][0] < -5 and "frame of the tucked picture" in got["screen"]
    step = next(k for k in box if k.startswith("(∂ L)"))
    assert box[step][0] < 0  # the column still has the room beside the thumbnail
    got = await manim_engine.probe([nxt], tmp_path / "c", LINES, 6.0, head=head, carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    box = {t[0]: t[1:] for t in got["texts"]}
    assert box["w₁ = 0.5"][0] > -5.5 and box["w₁ = 0.5"][2] < 1 and "frame of the tucked" not in got["screen"]


def test_a_label_on_a_working_step_is_the_one_told_to_make_way(tmp_path, monkeypatch):
    """The column keeps every step in its row, so advice to move the step would change nothing: the label moves."""
    import importlib.util
    _needs_manim()
    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    spec = importlib.util.spec_from_file_location("vtma_manim_t", ROOT / "vtma/engines/manim_runtime/vtma_manim.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    label = rt.MathTex("4.2").move_to([3.0, -1.0, 0])
    step = rt.MathTex(r"(1.76,\ 2.17)\quad L = 0.09").move_to([3.4, -1.0, 0])
    step._vtma_work = True  # written by the working column, after the label
    issues = rt.frame_issues([label, step])
    hits = [d for k, _, d in issues if k in ("overlap", "close")]
    assert hits, issues
    advice = hits[0]["move"]
    assert advice.startswith("the working step stays in its row"), advice
    assert '"4.2" makes way' in advice, advice


async def test_a_surface_placed_again_in_the_next_part_stays_in_its_view(tmp_path):
    """A model that brings back a 3D view's surface with place() must not pull it out of the view into free room."""
    import re
    _needs_manim()
    first = '''self.at(0)
bowl = View3D(x_range=[-3, 3, 1], y_range=[-3, 3, 1], z_range=[0, 8, 2], labels=("w_1", "w_2", "L"), size=5.0)
self.place(bowl, "main")
self.play(FadeIn(bowl), run_time=0.4)
surface = bowl.surface(lambda x, y: (x * x + y * y) / 2, colors=[C.YELLOW])
self.play(Create(surface), run_time=0.8)'''
    a = await manim_engine.probe([first], tmp_path / "a", LINES, 6.0, carry_out=True)
    assert not a.get("error"), a.get("error")
    kept = [e["name"] for e in json.loads((tmp_path / "a" / "carry.json").read_text()) if "name" in e]
    nxt = '''self.at(0)
self.place(surface, "main")
self.play(FadeIn(surface), run_time=0.8)'''
    got = await manim_engine.probe([nxt], tmp_path / "b", LINES, 6.0, head=manim_engine.carried_line(kept),
                                   carry_in=tmp_path / "a" / "carry.pkl")
    assert not got.get("error"), got.get("error")
    x1 = float(re.search(r"`bowl` view3d: .*? x (-?[\d.]+)\.\.(-?[\d.]+)", got["screen"]).group(2))
    assert x1 < 2, got["screen"][:400]


async def test_a_step_too_wide_beside_a_picture_tucks_the_picture_by_itself(tmp_path):
    """Rather than shrink a long step past easy reading, the runtime tucks the picture into a framed corner thumbnail
    and writes the step at full size, as 3Blue1Brown keeps a small copy of a scene beside a long derivation. A picture
    the model brought back on purpose stays big for the rest of the part."""
    _needs_manim()
    got = await manim_engine.probe([TUCK_NET, "self.at(1)\n" + LONG_STEP], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    box = {t[0]: t[1:] for t in got["texts"]}
    assert box["w₁ = 0.5"][0] < -5 and box["w₁ = 0.5"][2] > 2.8  # in the top-left corner
    step = next(k for k in box if k.startswith("(∂ L)"))
    assert box[step][1] - box[step][0] > 7.5  # at full size
    assert box["y - t = 0.2 - 1 = -0.8"][0] == box[step][0]  # the column moved as one, in order
    assert "frame of the tucked picture" in got["screen"]
    assert not [t for t in got["timing"] if "moved by hand" in t], got["timing"]

    back = "self.at(1)\nself.play(self.tuck(net), run_time=0.5)\nself.play(self.untuck(net), run_time=0.5)\n" + LONG_STEP
    got = await manim_engine.probe([TUCK_NET, back], tmp_path / "b", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert "frame of the tucked" not in got["screen"]
    assert any("too wide for the working column" in t for t in got["timing"]), got["timing"]


def test_manims_own_font_size_works_in_the_helpers(tmp_path, monkeypatch):
    """Models write Manim's font_size= in M(), T() and wrap(); it used to crash the line (font_size given twice)."""
    import importlib.util
    _needs_manim()
    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    spec = importlib.util.spec_from_file_location("vtma_manim_t", ROOT / "vtma/engines/manim_runtime/vtma_manim.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    assert rt.M("q_1 \\cdot k_1", font_size=24).height < rt.M("q_1 \\cdot k_1").height
    assert rt.T("+1", font_size=20).height < rt.T("+1", size=60).height
    assert rt.T("the area is $x^2$", font_size=20).height < rt.T("the area is $x^2$", size=60).height
    assert len(rt.wrap("one two three four five six seven", width=12, font_size=24)) >= 2


ZT_KEYS = """self.at(0)
tiles = VGroup(*[VGroup(shaded(Rectangle(width=1.2, height=0.65), C.YELLOW), T(f"K{i}", color=C.YELLOW))
                 for i in range(1, 5)]).arrange(RIGHT, buff=0.45)
for t in tiles:
    t[1].next_to(t[0], DOWN, buff=0.12)
self.place(tiles, "main")
note = T("zero training", color=MUTED)
self.beside(note, tiles, UP)
self.play(FadeIn(tiles), Write(note))
"""

ZT_BARS = """self.at(1)
bars = VGroup(*[Rectangle(width=0.9, height=h, fill_opacity=0.4, stroke_width=2, color=C.GREEN)
                .next_to(t, UP, buff=0.2) for t, h in zip(tiles, [2.2, 0.6, 1.4, 1.8])])
self.play(*[GrowFromEdge(b, DOWN) for b in bars], run_time=1.0)
"""


async def test_a_label_that_bars_grow_through_moves_out_of_their_way(tmp_path):
    """Bars grown up into the label above them (seen in a real lesson, where the model was told twice and kept the
    clash): the label moves to free space by itself at the end of the line, and nothing is left to report."""
    _needs_manim()
    got = await manim_engine.probe([ZT_KEYS, ZT_BARS], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert not [p for p in got["problems"] if "runs through" in p], got["problems"]
    box = {t[0]: t[1:] for t in got["texts"]}
    tops = max(b for k, (x0, x1, y0, y1) in box.items() if k.startswith("K") for b in [y1])
    assert "zero training" in box and box["zero training"][2] > tops  # still on screen, clear of the bars


async def test_bars_and_a_grid_keep_their_numbers_with_their_shapes(tmp_path):
    """Bars: a new value moves the height and the number together. Grid: every value sits in a named row and
    column, and focusing a column dims the others."""
    _needs_manim()
    code = """self.at(0)
shares = Bars({"K_1": 0.64, "K_2": 0.03, "K_3": 0.09, "K_4": 0.24}, percent=True)
self.place(shares, "main")
self.play(FadeIn(shares))
pattern = Grid([[1.0, 0.42], [0.0, 0.58]], rows=["fluffy", "blue"], cols=["fluffy", "creature"], col_title="queries")
self.place(pattern, "side")
self.play(FadeIn(pattern))
self.at(1)
self.play(shares.set_values({"K_1": 0.982, "K_2": 0.0003, "K_3": 0.0, "K_4": 0.018}), pattern.focus_col("creature"))
"""
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    got = await manim_engine.probe([code.split("self.at(1)")[0], "self.at(1)" + code.split("self.at(1)")[1]],
                                   tmp_path / "b", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    texts = [t[0] for t in got["texts"]]
    for shown in ("98%", "0.03%", "0%", "1.8%", "queries", "creature", "0.42", "0.58"):
        assert any(shown in t for t in texts), (shown, texts)
    assert not any(t in ("64%", "24%") for t in texts), texts
    assert not [p for p in got["problems"] if "overlap" in p or "runs through" in p], got["problems"]


def _runtime(tmp_path, monkeypatch):
    import importlib.util
    _needs_manim()
    (tmp_path / "spec.json").write_text("{}")
    monkeypatch.setenv("VTMA_SPEC", str(tmp_path / "spec.json"))
    spec = importlib.util.spec_from_file_location("vtma_manim_t", ROOT / "vtma/engines/manim_runtime/vtma_manim.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    return rt


def _finish(anim):
    anim.begin()
    anim.interpolate(1.0)
    anim.finish()


def test_focus_lights_an_outlined_box_again_as_an_outline(tmp_path, monkeypatch):
    """Seen in a real lesson: two framed sheets dimmed and lit again came back as solid white boxes, hiding their
    numbers, because lighting set every part's opacity to 1, fill included."""
    rt = _runtime(tmp_path, monkeypatch)
    sheets = rt.VGroup(*[rt.VGroup(rt.SurroundingRectangle(rt.T(n), stroke_opacity=0.7), rt.T(n)) for n in ("3", "12")])
    sheets.arrange(rt.RIGHT)
    box = sheets[0][0]
    _finish(rt.focus(sheets, sheets[1]))
    assert float(max(box.get_stroke_opacities())) == pytest.approx(0.7 * rt.DIM, abs=0.02)
    assert float(max(sheets[1][0].get_stroke_opacities())) == pytest.approx(0.7, abs=0.02)
    _finish(rt.focus(sheets))
    assert float(max(box.get_fill_opacities())) == pytest.approx(0.0, abs=0.01)  # still an outline
    assert float(max(box.get_stroke_opacities())) == pytest.approx(0.7, abs=0.02)
    assert float(max(sheets[0][1].get_fill_opacities())) == pytest.approx(1.0, abs=0.01)


def test_bars_read_a_set_of_percentages_in_one_unit(tmp_path, monkeypatch):
    """98.2, 1.8, 0.03 are all percentages: the 0.03 is not a fraction meaning 3%."""
    rt = _runtime(tmp_path, monkeypatch)
    bars = rt.Bars({"1": 64.4, "2": 23.7, "3": 8.7, "4": 3.2}, percent=True)
    _finish(bars.set_values({"1": 98.2, "2": 1.8, "3": 0.03, "4": 0.0006}))
    assert bars.vals["3"] == pytest.approx(0.0003) and bars.vals["1"] == pytest.approx(0.982)
    fractions = rt.Bars([0.5, 0.3, 0.2], percent=True)
    _finish(fractions.set_values([0.7, 0.2, 0.1]))
    assert fractions.vals["0" if "0" in fractions.vals else fractions.names[0]] == pytest.approx(0.7)


async def test_bars_drawn_over_numbers_are_reported_even_when_not_solid(tmp_path):
    """Seen in a real lesson: blue bars at 80% fill, placed with raw coordinates over a sheet of numbers, hid them and
    nothing was reported (only near-solid shapes counted)."""
    _needs_manim()
    code = """self.at(0)
sheet = VGroup(*[T(str(v), color=C.YELLOW) for v in (3, 2, 1, 0)]).arrange(DOWN, buff=0.25)
self.place(sheet, "main")
self.play(Write(sheet))
self.at(1)
bars = VGroup(*[Rectangle(width=w, height=0.45, fill_color=C.BLUE, fill_opacity=0.8, stroke_width=0)
                for w in (4.0, 1.5, 0.6, 0.2)]).arrange(DOWN, buff=0.15).move_to(sheet)
self.play(FadeIn(bars))
"""
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert any("is hidden behind a filled rectangle" in p for p in got["problems"]), got["problems"]


async def test_a_column_growing_into_the_picture_below_tucks_the_picture(tmp_path):
    """Seen in a real lesson: the working column started above a histogram and its fourth step landed on the tallest
    bar; all four tries kept the clash. With nowhere else for the column, the picture is tucked into the corner."""
    _needs_manim()
    code = """self.at(0)
hist = Bars({str(v): c for v, c in zip(range(-8, 10, 2), [9, 8, 7, 6, 5, 6, 7, 8, 9])}, height=3.0,
            width=0.8, gap=0.5)
self.place(hist, "full", at="bottom")
self.play(FadeIn(hist))
work = self.steps()
for tex in ["s = 2", "s^2 = 4", "4 + 4 = 8", "8 \\\\div 2 = 4", "\\\\sqrt{4} = 2", "2 \\\\cdot 2 = 4", "4 - 2 = 2"]:
    self.play(work.add(M(tex)), run_time=0.3)
"""
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert not [p for p in got["problems"] if "runs through" in p or "overlaps" in p or "hidden" in p], got["problems"]
    assert "tucked in a corner" in got["screen"]  # the model is told what happened


async def test_keep_only_and_tuck_work_with_one_part_of_an_equation_on_the_board(tmp_path):
    """Seen in a real lesson: parts of an equation on the board by themselves made keep_only and tuck crash
    ("'_Owner' object is not callable"), and the whole line was lost on all four tries."""
    _needs_manim()
    code = """self.at(0)
eq = M("s", "=", "8", size=48).to_edge(RIGHT)
self.add(eq[0], eq[2])  # parts on the board by themselves, as a board carried from the part before can hold them
plot = Plot(lambda x: x, x_range=[0, 4, 1], y_range=[0, 4, 1], width=4, height=3)
self.place(plot, "main")
self.play(FadeIn(plot))
self.play(self.tuck(plot))
self.at(1)
self.play(self.keep_only(plot))
"""
    got = await manim_engine.probe([code], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")


def test_plain_words_with_a_latex_command_and_shares_near_all(tmp_path, monkeypatch):
    """A bubble asking "why divide by \\sqrt{d}?" showed the backslash and braces; a 99.7% share read "100%"."""
    rt = _runtime(tmp_path, monkeypatch)
    assert rt._plain_text("why divide by \\sqrt{d} specifically?") == "why divide by √(d) specifically?"
    assert rt._plain_text("costs $5 \\times 2$") == "costs $5 \\times 2$"  # inline maths is left to TeX
    bubble = rt.Student().says("why divide by \\sqrt{d} specifically?")
    words = " ".join(f.text for f in bubble.get_family() if isinstance(f, rt._RealText))
    assert "\\sqrt" not in words and "√" in words
    assert [rt._share_text(v) for v in (0.997, 0.9996, 0.982, 1.0, 0.0003)] == ["99.7", "99.96", "98", "100", "0.03"]


def test_bars_given_a_value_past_their_scale_stay_in_their_room(tmp_path, monkeypatch):
    """Seen in a real lesson: four bars made at 25 each, then set to 99.9: the first bar grew to four times the room
    it was placed in, up through the plot above it. The scale changes instead; a fitted (shrunk) picture stays so."""
    rt = _runtime(tmp_path, monkeypatch)
    bars = rt.Bars({"c_1": 25, "c_2": 25, "c_3": 25, "c_4": 25}, height=0.8)
    bars.scale(0.5)
    top0 = bars.get_top()[1]
    _finish(bars.set_values({"c_1": 99.9, "c_2": 0.07, "c_3": 0.02, "c_4": 0.01}))
    assert bars.bar("c_1").height == pytest.approx(0.8 * 0.5, rel=0.02)
    assert bars.get_top()[1] <= top0 + 0.05
    assert bars.labels["c_1"].height < 0.3  # the number shrinks with the picture, as placed


def test_a_subscript_in_text_mode_tex_is_set_as_maths(tmp_path, monkeypatch):
    """Tex("q_{1}=+1") drew "q˙1" (text mode has no subscripts) while the screen report read "q₁"."""
    rt = _runtime(tmp_path, monkeypatch)
    assert rt._text_mode_vars("q_{1}=+1") == "$q_{1}$=+1"
    assert rt._text_mode_vars("k_{1,2}=-1") == "$k_{1,2}$=-1"
    assert rt._text_mode_vars("the $x_1$ and y") == "the $x_1$ and y"
    assert rt._text_mode_vars("plain words") == "plain words"


def test_set_opacity_brings_an_outline_back_as_an_outline(tmp_path, monkeypatch):
    """Seen in real lessons: framed sheets and a plotted curve dimmed with .animate.set_opacity(0.3) and lit again
    with set_opacity(1) came back filled in solid (Manim sets fill and outline alike)."""
    rt = _runtime(tmp_path, monkeypatch)
    box = rt.SurroundingRectangle(rt.T("12"), stroke_opacity=0.7)
    curve = rt.FunctionGraph(lambda x: x * x / 4, x_range=[0, 3])
    bar = rt.shaded(rt.Rectangle(width=1, height=2), rt.C.BLUE)
    word = rt.T("cat")
    rt._note_looks([box, curve, bar, word])  # as they come on the board
    fill0 = float(max(bar.get_fill_opacities()))
    for m in (box, curve, bar, word):
        m.set_opacity(0.3)
        m.set_opacity(1)
    assert float(max(box.get_fill_opacities())) < 0.01 and float(max(box.get_stroke_opacities())) == pytest.approx(0.7)
    assert float(max(curve.get_fill_opacities())) < 0.01
    assert float(max(bar.get_fill_opacities())) == pytest.approx(fill0)
    assert float(max(word.get_fill_opacities())) == pytest.approx(1.0)
    word.set_opacity(0.3)
    assert float(max(word.get_fill_opacities())) == pytest.approx(0.3)
    fresh = rt.Square()  # never on the board: as in Manim
    fresh.set_opacity(0.5)
    assert float(max(fresh.get_fill_opacities())) == pytest.approx(0.5)


async def test_two_percentages_written_over_each_other_come_apart(tmp_path):
    """Seen in a real lesson: "86.5%" and "11.7%" written over each other stayed so on every try."""
    _needs_manim()
    first = 'self.at(0)\na = T("86.5%", size=36, color=C.GREEN).move_to([-1.0, -1.0, 0])\nself.add(a)\nself.wait(0.5)\n'
    second = 'self.at(1)\nb = T("11.7%", size=36, color=C.GREEN).move_to([-0.3, -1.05, 0])\nself.play(Write(b), run_time=0.5)\n'
    got = await manim_engine.probe([first, second], tmp_path / "a", LINES, 6.0)
    assert not got.get("error"), got.get("error")
    assert not [p for p in got["problems"] if "overlaps" in p], got["problems"]
    box = {t[0]: t[1:] for t in got["texts"]}
    assert box["86.5%"] == pytest.approx([-1.63, -0.37, -1.2, -0.8], abs=0.05)  # the earlier one stays
