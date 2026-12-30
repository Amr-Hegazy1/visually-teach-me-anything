"""Offline stand-in for a real model.

Used by the test-suite and by the "Demo (no AI)" connection, so the whole
pipeline (planning, narration, rendering, questions) can be tried without any
account. It recognises the ``TASK: <name>`` line at the top of every prompt and
returns a small, valid answer for that task.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .base import LLM

MANIM_SEGMENT = '''class Segment(LessonScene):
    def lesson(self):
        self.at(0)
        head = title_card(TITLE, "a quick visual idea")
        self.play(FadeIn(head, shift=UP * 0.3), run_time=1.0)
        self.at(1)
        self.play(head.animate.scale(0.55).to_edge(UP, buff=0.4), run_time=0.8)
        row = number_row([1, 2, 3, 4], color=C.BLUE)
        self.play(LaggedStart(*[FadeIn(m, shift=UP * 0.2) for m in row], lag_ratio=0.2), run_time=1.2)
        self.at(2)
        bars = bar_chart([1, 2, 3, 4], colors=[C.BLUE, C.GREEN, C.YELLOW, C.RED], max_height=2.6).next_to(row, DOWN, buff=0.5)
        self.play(LaggedStart(*[GrowFromEdge(b, DOWN) for b in bars], lag_ratio=0.15), run_time=1.4)
        s = Student(C.PINK).to_corner(DL, buff=0.6)
        self.at(3)
        q = s.says("Why does it grow?")
        self.play(FadeIn(s), FadeIn(q), s.change("curious"), run_time=0.8)
        self.wait(self.left())
'''

CANVAS_SEGMENT = r'''const GROUND = 850
function draw(t) {
  camera(W / 2, H / 2, push(t, 0, LINES.length, 1, 1.06))
  backdrop(t, 'dusk', {sun: [1560, 700, 120]})
  sunburst(1560, 700, 110, t, 1)
  for (let i = 0; i < 3; i++) cloud(300 + i * 560 + 18 * sin(t * .2 + i), 200 + (i % 2) * 70, .8, {t, seed: 3 + i, col: '#b46aa8', lit: '#ffd2a8'})
  ridges(t, {y: 800, speed: .5, rim: '#ffd2a8'})
  const tops = bars(1010, GROUND, [1, 2, 3, 4], {u: appear(t, 1, 1.4), colors: [cyan, lime, gold, coral], height: 420, width: 110, gap: 44})
  particles(t, {n: 50, colors: ['#ffd6a8', '#ffb3c8'], size: 2.2})
  buddy(480, 760, .9, {t, mood: t < cue(3) ? 'happy' : 'curious', look: tops[3] || [1300, 600], talk: during(t, 0) || during(t, 2) ? 1 : 0})
  pointer(1480, 260, tops[3][0], tops[3][1] - 10, 'four times as tall', appear(t, 2), lime)
  if (t > cue(3)) bubble(520, 500, 'Why does it grow?', appear(t, 3, .4), {tx: 520, ty: 640})
  end()
  headline(TITLE, 'a quick visual idea', appear(t, 0) * (1 - appear(t, 1, .6)), {y: 330})
  vignette(.5)
}
'''

MANIM_ASIDE = '''class Segment(LessonScene):
    def lesson(self):
        frame = frozen_frame()
        self.add(frame)
        shade = dim_layer(0.0)
        self.add(shade)
        self.at(0)
        self.play(shade.animate.set_opacity(0.7), run_time=0.8)
        card = wrap(QUESTION, 40, 34).move_to(UP * 1.2)
        self.play(FadeIn(card, shift=UP * 0.2), run_time=0.8)
        self.at(1)
        row = number_row([2, 4, 6], color=C.YELLOW).next_to(card, DOWN, buff=0.8)
        self.play(LaggedStart(*[FadeIn(m, shift=UP * 0.2) for m in row], lag_ratio=0.2), run_time=1.0)
        self.at(2)
        self.play(Circumscribe(row, color=C.YELLOW), run_time=1.0)
        self.at(3)
        self.play(FadeOut(card), FadeOut(row), shade.animate.set_opacity(0.0), run_time=0.9)
        self.wait(self.left())
'''

CANVAS_ASIDE = r'''function draw(t) {
  frozen(1)
  const back = appear(t, 3, .8)
  dim(.72 * (1 - back), '#0b0828')
  const a = appear(t, 0) * (1 - back), b = appear(t, 1) * (1 - back)
  save(); fade(a); buddy(300, 800, .8, {t, mood: 'curious', look: [960, 560], talk: during(t, 0)}); end()
  bubble(820, 300, QUESTION, a, {tx: 360, ty: 680, width: 900, size: 44})
  for (let i = 0; i < 3; i++) { save(); fade(b); orb(760 + i * 220, 640, 60 * out(b), [gold, lime, coral][i], {glow: .4}); end() }
  pointer(1420, 470, 1220, 610, 'look here', appear(t, 2) * (1 - back), lime)
}
'''


MANIM_STEPS = [  # one block per narration line, for parts built line by line
    """head = T(TITLE, size=44).to_edge(UP, buff=0.6)
self.play(Write(head), run_time=1.0)""",
    """bars = bar_chart([1, 2, 3, 4], colors=[C.BLUE, C.GREEN, C.YELLOW, C.RED], max_height=3.4).move_to(RIGHT * 2.8 + DOWN * 0.4)
self.play(LaggedStart(*[GrowFromEdge(b, DOWN) for b in bars], lag_ratio=0.15), run_time=1.4)""",
    """row = number_row([1, 2, 3, 4], color=C.BLUE).move_to(LEFT * 3.4 + UP * 0.6)
self.play(LaggedStart(*[FadeIn(m, shift=UP * 0.2) for m in row], lag_ratio=0.2), run_time=1.2)""",
    """s = Student(C.PINK).to_corner(DL, buff=0.6)
q = s.says("Why does it grow?")
self.play(FadeIn(s), FadeIn(q), s.change("curious"), run_time=0.8)""",
]


def _task(prompt: str) -> str:
    m = re.search(r"TASK:\s*(\w+)", prompt)
    return m.group(1) if m else ""


def _is_manim(prompt: str) -> bool:
    return "LessonScene" in prompt or "class Segment" in prompt


def _js_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


class MockLLM(LLM):
    async def _complete(self, system: str, user: str, images: list[Path], max_tokens: int | None) -> str:
        task = _task(user)
        return getattr(self, f"_{task}", self._unknown)(user)

    def _unknown(self, prompt: str) -> str:
        return "OK"

    def _ping(self, prompt: str) -> str:
        return "READY"

    def _plan(self, prompt: str) -> str:
        m = re.search(r"<request>\s*(.*?)\s*</request>", prompt, re.S)
        topic = (m.group(1) if m else "the topic").strip().splitlines()[0][:60] or "the topic"
        forced = re.search(r'use "(manim|canvas)"', prompt)
        if forced:
            engine = forced.group(1)
        else:
            engine = "manim" if "manim (Chalkboard)" in prompt else "canvas"
        refs = re.findall(r"^\[([^\]\n]{1,80})\]", prompt, re.M)
        segs = []
        for i, name in enumerate(["The puzzle", "The key idea", "Putting it together"], 1):
            segs.append({"id": f"s{i}", "title": name, "goal": f"understand part {i} of {topic}",
                         "beats": ["show the picture", "name the idea", "check it with numbers"],
                         "visual": "bars that grow", "example": "1, 2, 3, 4", "student_question": "Why does it grow?",
                         "seconds": 20, "sources": refs[i - 1:i]})
        plan = {"title": topic.title(), "subtitle": "a demo lesson made without AI", "engine": engine,
                "hook": f"What is really going on with {topic}?",
                "style": {"colors": {"blue": "#58C4DD", "yellow": "#F7D96F", "green": "#83C167", "red": "#FC6255"},
                          "color_roles": {"main idea": "yellow"}, "world": "a calm evening hill with a round buddy"},
                "notation": [], "segments": segs,
                "coverage": [{"source": r, "segment": "s1"} for r in refs]}
        return "```json\n" + json.dumps(plan, indent=1) + "\n```"

    def _segment(self, prompt: str) -> str:
        m = re.search(r"Write and animate segment (\S+) of the lesson \"(.*?)\"", prompt)
        title = m.group(2) if m else "Lesson"
        narration = ("<narration>\n- Here is a small puzzle to start with.\n"
                     "- Look at these four numbers lined up in a row.\n"
                     "- Each bar is taller than the one before it.\n(pause 0.8)\n"
                     "- So why does it keep growing? Let's find out.\n</narration>\n")
        if _is_manim(prompt):
            code = f"TITLE = {json.dumps(title)}\n" + MANIM_SEGMENT
        else:
            code = f"const TITLE = {_js_str(title)}\n" + CANVAS_SEGMENT
        return narration + "<code>\n" + code + "</code>"

    def _script(self, prompt: str) -> str:
        return ("<layout>\ntitle across the top; numbers on the left (x -5 to -1); bars on the right (x 1 to 5); "
                "a student in the bottom-left corner\n</layout>\n"
                "<narration>\n- Here is a small puzzle to start with.\n> the title is written across the top\n"
                "- Look at these four bars lined up in a row.\n> four bars, heights 1 to 4, grow on the right\n"
                "- Each one is a number taller than the one before it.\n> 1, 2, 3, 4 in blue boxes on the left\n(pause 0.8)\n"
                "- So why does it keep growing? Let's find out.\n> a pink student in the bottom-left corner asks why\n"
                "</narration>")

    def _step(self, prompt: str) -> str:
        m = re.search(r"## Now line (\d+)", prompt)
        k = int(m.group(1)) if m else 0
        t = re.search(r'of the lesson "(.*?)" one narration line', prompt)
        body = MANIM_STEPS[k] if k < len(MANIM_STEPS) else "self.play(Indicate(bars), run_time=0.8)"
        body = body.replace("TITLE", json.dumps(t.group(1) if t else "Lesson"))
        return f"<step>\nself.at({k})\n{body}\n</step>"

    def _aside(self, prompt: str) -> str:
        m = re.search(r"<question>\s*(.*?)\s*</question>", prompt, re.S)
        q = (m.group(1) if m else "your question").strip()[:120]
        narration = (f"<narration>\n- You asked: {q}\n- Here is a simpler picture with three dots.\n"
                     "- Notice how each one adds the same amount.\n- Okay, back to the lesson.\n</narration>\n")
        if _is_manim(prompt):
            code = f"QUESTION = {json.dumps(q)}\n" + MANIM_ASIDE
        else:
            code = f"const QUESTION = {_js_str(q)}\n" + CANVAS_ASIDE
        return narration + "<code>\n" + code + "</code>\n<summary>The learner asked: " + q + \
            " The answer used a simpler example.</summary>"

    def _repair(self, prompt: str) -> str:
        if _is_manim(prompt):
            return "<code>\nTITLE = \"Lesson\"\n" + MANIM_SEGMENT + "</code>"
        return "<code>\nconst TITLE = \"Lesson\"\n" + CANVAS_SEGMENT + "</code>"

    def _review(self, prompt: str) -> str:
        return "<ok/>"

    def _fact_check(self, prompt: str) -> str:
        return "<ok/>"

    def _screen_check(self, prompt: str) -> str:
        return "<ok/>"

    def _plan_gaps(self, prompt: str) -> str:
        return '```json\n{"segments": [], "covered_by_existing": []}\n```'

    def _adapt(self, prompt: str) -> str:
        return '```json\n{"changed": false, "note": "", "segments": []}\n```'

    def _digest(self, prompt: str) -> str:
        m = re.search(r"<source_part>\s*(.*?)\s*</source_part>", prompt, re.S)
        text = m.group(1) if m else ""
        out = []
        for block in re.split(r"\n(?=\[)", text):
            head = re.match(r"\[([^\]]+)\]\s*(.*)", block, re.S)
            if head:
                body = " ".join(head.group(2).split())[:300]
                out.append(f"- [{head.group(1)}] {body}")
        return "\n".join(out) or "- (empty)"
