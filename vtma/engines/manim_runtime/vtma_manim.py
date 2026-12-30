"""Runtime helpers imported by every generated chalkboard (Manim) scene.

A scene subclasses ``LessonScene`` and implements ``lesson(self)``. Narration
is recorded *before* the animation is rendered, so the scene knows when each
spoken line starts:

    class Segment(LessonScene):
        def lesson(self):
            self.at(0)                      # wait for line 0 to start
            self.play(Write(T("Hello")))
            self.at(1)                      # wait for line 1 ...

``self.play`` / ``self.wait`` are automatically shortened so they never run
past the start of the next line, which keeps picture and voice in sync even
when the generated timings are optimistic.
"""

from __future__ import annotations

import copy
import functools
import io
import json
import math
import os
import pickle
import random
import re
import sys
import textwrap
import types
import weakref

import numpy as np
from manim import *  # noqa: F401,F403
from manim import MathTex as _RealMathTex
from manim import Tex as _RealTex
from manim import Text as _RealText
from manim.animation.animation import prepare_animation  # not exported by `from manim import *`
from manim.animation.transform_matching_parts import TransformMatchingAbstractBase

_SPEC = json.load(open(os.environ.get("VTMA_SPEC", "spec.json"), encoding="utf-8"))
LINES: list[dict] = _SPEC.get("lines", [])  # [{"text", "start", "end"}], seconds
DURATION: float = float(_SPEC.get("duration", 10.0))
HAS_LATEX: bool = bool(_SPEC.get("latex", False))
FRAME_IMAGE: str | None = _SPEC.get("frame_image")
STYLE: dict = _SPEC.get("style", {}) or {}

# The 3Blue1Brown look: pure black, white Computer Modern type, and Manim's own palette. A colour
# always means the same thing in a lesson; the plan can rename or add colours, not the background.
BG = "#000000"
INK = "#FFFFFF"
MUTED = "#BBBBBB"
DIM = 0.3  # opacity for "everything except what we're talking about"
ACCENTS = {
    "blue": "#58C4DD", "yellow": "#F7D96F", "green": "#83C167", "red": "#FC6255", "teal": "#5CD0B3",
    "gold": "#F0AC5F", "purple": "#9A72AC", "pink": "#D147BD", "orange": "#FF862F", "maroon": "#C55F73",
    "grey": "#BBBBBB",
}
for _k, _v in (STYLE.get("colors", {}) or {}).items():
    if isinstance(_v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", _v):
        ACCENTS[str(_k).lower()] = _v
class _Palette(type):
    """C.BLUE, C.YELLOW ... A colour name the palette lacks (C.MUTED, C.CYAN) falls back to Manim's colour of that
    name, or to ink, rather than stopping the render."""

    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        found = globals().get(name.upper())
        return found if isinstance(found, (str, ManimColor)) else INK


C = _Palette("Colors", (), {**{k.upper(): v for k, v in ACCENTS.items()},
                            "INK": INK, "MUTED": MUTED, "BG": BG, "WHITE": INK, "GRAY": ACCENTS["grey"]})

def _forgiving(cls, name: str) -> None:
    """Models often pass an argument a Manim method doesn't take (next_to(font_size=...), scale(scale_tips=...),
    Write(m, scale=...)). Drop it with a warning instead of failing the whole render. Only an argument named by
    the call's own signature error is dropped, so the method has not started running yet and retrying is safe."""
    orig = cls.__dict__.get(name)
    if not callable(orig) or getattr(orig, "_vtma_forgiving", False):
        return
    prefix = f"{orig.__qualname__}() got an unexpected keyword argument '"

    def call(*args, **kwargs):
        for _ in range(8):
            try:
                return orig(*args, **kwargs)
            except TypeError as exc:
                msg = str(exc)
                if not msg.startswith(prefix):
                    raise
                bad = msg[len(prefix):].split("'", 1)[0]
                if bad not in kwargs:
                    raise
                kwargs.pop(bad)
                print(f"vtma: ignored {name}({bad}=...), which this Manim version does not take", file=sys.stderr)
        return orig(*args, **kwargs)

    functools.update_wrapper(call, orig)  # keeps the name and Manim's own markers on the method
    call._vtma_forgiving = True
    setattr(cls, name, call)


for _cls in (Mobject, VMobject, Animation):
    for _name in ("__init__", "next_to", "move_to", "shift", "scale", "rotate", "align_to", "to_edge", "to_corner",
                  "arrange", "arrange_in_grid", "set_color", "set_fill", "set_stroke", "set_opacity", "surround"):
        _forgiving(_cls, _name)

FW, FH = config.frame_width, config.frame_height  # 14.22 x 8 units, origin at the centre
SAFE_BOTTOM = -FH / 2 + 0.9  # captions may cover the bottom strip in the player


def _register_fonts() -> str | None:
    """Computer Modern (CMU Serif, bundled under the SIL OFL) for all text, as in 3Blue1Brown videos."""
    folder = os.environ.get("VTMA_FONTS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
    try:
        import manimpango

        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                if name.lower().endswith((".ttf", ".otf")):
                    manimpango.register_font(os.path.join(folder, name))
        return "CMU Serif" if "CMU Serif" in manimpango.list_fonts() else None
    except Exception:
        return None


FONT = STYLE.get("font") or _register_fonts() or "Serif"
Text.set_default(font=FONT)
MarkupText.set_default(font=FONT)

try:
    from manim.mobject.text.tex_mobject import MathTexPart
except ImportError:  # Manim before 0.19
    class MathTexPart(VMobject):
        tex_string = ""

random.seed(7)
np.random.seed(7)


# --------------------------------------------------------------------------- text and maths

_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ",
    "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
_SYMBOLS = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "sim": "∼", "equiv": "≡", "propto": "∝", "infty": "∞", "sum": "Σ",
    "prod": "Π", "int": "∫", "oint": "∮", "partial": "∂", "nabla": "∇", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "Leftrightarrow": "⇔", "mapsto": "↦", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩", "emptyset": "∅", "forall": "∀", "exists": "∃",
    "neg": "¬", "wedge": "∧", "vee": "∨", "ldots": "…", "cdots": "⋯", "dots": "…", "circ": "∘", "degree": "°",
    "sqrt": "√", "langle": "⟨", "rangle": "⟩", "hbar": "ħ", "ell": "ℓ", "Re": "ℜ", "Im": "ℑ", "star": "⋆",
    "mathbb{R}": "ℝ", "mathbb{N}": "ℕ", "mathbb{Z}": "ℤ", "mathbb{Q}": "ℚ", "mathbb{C}": "ℂ", "quad": "  ",
    "qquad": "    ", ",": " ", ";": " ", "!": "", "left": "", "right": "", "big": "", "Big": "",
}
_SUP = str.maketrans("0123456789+-=()niTkxyab", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵀᵏˣʸᵃᵇ")
_SUB = str.maketrans("0123456789+-=()aeijknmotxrs", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑᵢⱼₖₙₘₒₜₓᵣₛ")


def tex_to_unicode(tex: str) -> str:
    """Rough plain-text rendering of LaTeX, used when no LaTeX install is available (and to describe the screen)."""
    tex = re.sub(r"\s+(?=[\^_])", "", tex)  # "(-0.8) ^{2}" (an equation set in parts) reads "(-0.8)²"
    tex = re.sub(r"(?<!\\)\$", "", tex).replace("\\$", "$")  # inline maths in a text: "$w_1$ = 0" reads "w₁ = 0"

    def sup(m):
        body = m.group(1) if m.group(1) is not None else (m.group(2) or "")  # "x_{}" has an empty body
        conv = body.translate(_SUP)
        return conv if all(ch in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵀᵏˣʸᵃᵇ" for ch in conv) else "^(" + body + ")"

    def sub(m):
        body = m.group(1) if m.group(1) is not None else (m.group(2) or "")  # "x_{}" has an empty body
        conv = body.translate(_SUB)
        if all(ch in "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑᵢⱼₖₙₘₒₜₓᵣₛ" for ch in conv):
            return conv
        return "_" + body if len(body) == 1 else "_(" + body + ")"  # (not read again as "_t" + "otal")

    s = tex
    for _ in range(3):  # innermost first: w_{1} inside \frac{dh}{dw_{1}}
        s = re.sub(r"\^\{([^{}]*)\}|\^(\w)", sup, s)
        s = re.sub(r"_\{([^{}]*)\}|_(\w)", sub, s)
        s = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
                   lambda m: "/".join(x if re.fullmatch(r"[\w.₀-₉ₐ-ₜ]+", x) else f"({x})" for x in m.groups()), s)
        s = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"√(\1)", s)
        s = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|textbf|boldsymbol|vec|hat|bar|tilde)\s*\{([^{}]*)\}", r"\1", s)
    s = s.replace("\\\\", " ")  # a line break, before "\\ " (a space) is read
    s = re.sub(r"(?<!\\)&", "", s)  # alignment marks ("a &= b")
    s = re.sub(r"\\([%#&_])", r"\1", s)  # escaped characters: "98\\%" reads "98%", "a \\& b" reads "a & b"
    s = re.sub(r"\\[ ,;:!]|\\q?quad\b|~", " ", s)  # LaTeX spacing
    for k in sorted(_SYMBOLS, key=len, reverse=True):
        s = s.replace("\\" + k, _SYMBOLS[k])
    s = re.sub(r"\\([A-Za-z]+)", lambda m: _GREEK.get(m.group(1), m.group(1)), s)
    s = re.sub(r"\^\{([^{}]*)\}|\^(\w)", sup, s)
    s = re.sub(r"_\{([^{}]*)\}|_(\w)", sub, s)
    s = s.replace("{", "").replace("}", "").replace("\\\\", " ")
    s = re.sub(r"(?<=[\w)²³])\s*\*\s*(?=[\w(√])", "·", s)  # x*h -> x·h
    s = re.sub(r"([(\[])\s+", r"\1", re.sub(r"\s+([)\]])", r"\1", s))  # "( -0.8 )" -> "(-0.8)"
    return re.sub(r"\s+", " ", s).strip()


TEXT_TO_TEX = 1.339  # Text(size) and Tex(size * 1.339) have the same letter height


_LOOSE_VAR = re.compile(r"(?<![A-Za-z0-9\\$_])([A-Za-z])([_^])(\{[^{}$]*\}|[A-Za-z0-9])(?![A-Za-z0-9_])")
_SUB_VAR = re.compile(r"(?<![A-Za-z0-9\\$_])([A-Za-z])([₀-₉]+)(?![A-Za-z0-9])")
_SUB_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def _plain_text(text: str) -> str:
    """No em or en dashes on screen: "sketch\u2014no numbers yet" reads "sketch, no numbers yet", "K1\u2013K4" reads
    "K1-K4" (the same rule as the narration's). A LaTeX command typed in plain words, outside $...$ ("why divide by
    \\sqrt{d}?" in a speech bubble), is shown as its symbol instead of its spelling."""
    if "\\" in text and "$" not in text and re.search(r"\\[A-Za-z]+", text):
        text = re.sub(r"\\[A-Za-z]+(?:\s*\{[^{}]*\})*", lambda m: tex_to_unicode(m.group(0)), text)
    if "\u2014" not in text and "\u2013" not in text and "\u2015" not in text:
        return text
    s = re.sub(r"(?<=[0-9A-Za-z])\s*[\u2013\u2014]\s*(?=[0-9]|[A-Za-z]\d)", "-", text)
    s = re.sub(r"\s*(?:[\u2014\u2015]|(?<=\s)\u2013(?=\s))\s*", ", ", s).replace("\u2013", "-")
    s = re.sub(r"^\s*,\s*|\s*,\s*$", "", s)
    return re.sub(r",\s*([,.;:!?])", r"\1", s).strip()


class Text(_RealText):  # noqa: F811
    """Manim's Text, with the on-screen rule for dashes (generated code often calls Text directly). It keeps the
    name Text, which the screen report and messages show."""

    def __init__(self, text: str = "", *args, **kwargs):
        super().__init__(_plain_text(str(text)), *args, **kwargs)


def T(text: str, size: float = 36, color=INK, weight=NORMAL, slant=NORMAL, **kw) -> Mobject:
    """Plain text in Computer Modern. Inline maths works too: T("the area is $x^2$")."""
    size = kw.pop("font_size", size)  # Manim's own name for it: the same thing
    text = _plain_text(str(text))
    if "$" not in text and _LOOSE_VAR.search(text):  # "w_1 = 0" means w with a subscript 1, not an underscore
        text = _LOOSE_VAR.sub(r"$\1\2\3$", text)
    if "$" not in text and _SUB_VAR.search(text):  # "w₁": the text font has no subscript digits (a fallback
        # font would draw "w₁" in another typeface), so it is set as maths
        text = _SUB_VAR.sub(lambda m: f"${m.group(1)}_{{{m.group(2).translate(_SUB_DIGITS)}}}$", text)
    if re.search(r"(?<!\\)\$[^$]+(?<!\\)\$", text):
        return Tex(text, font_size=size * TEXT_TO_TEX, color=color)
    return Text(text, font_size=size, color=color, weight=weight, slant=slant, **kw)


def wrap(text: str, width: int = 38, size: float = 32, color=INK, align=LEFT, **kw) -> VGroup:
    """Paragraph of text wrapped to roughly ``width`` characters per line ($...$ maths stays on one line).

    A width under 10 is taken as scene units (a common slip): about 160 / size characters per unit."""
    size = kw.pop("font_size", size)  # Manim's own name for it: the same thing
    if 0 < width < 10:
        width = max(12, round(width * 160 / size))
    words, lines, cur = re.findall(r"(?:\$[^$]*\$|\S)+", _plain_text(str(text))), [], ""

    def visible(w):
        return len(re.sub(r"\\[A-Za-z]+|[${}^_]", "", w))
    for w in words:
        if visible(cur) + visible(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    g = VGroup(*[T(line, size=size, color=color, **kw) for line in lines or [" "]])
    return g.arrange(DOWN, aligned_edge=align, buff=0.14)


# Equations are drawn in Computer Modern even without a LaTeX install: matplotlib's TeX-like
# "mathtext" engine lays the formula out and its glyph outlines become Manim shapes. With LaTeX
# installed, the real MathTex is used and this renderer only steps in when LaTeX rejects a string.

EM_PER_POINT = 0.010377  # Manim units per em per font point, measured against real MathTex output
_MATHTEXT = None
_GLYPHS: dict = {}
_LAYOUTS: dict = {}


def _mathtext():
    global _MATHTEXT
    if _MATHTEXT is None:
        try:
            import tempfile

            os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "vtma-matplotlib"))
            import matplotlib

            matplotlib.use("Agg")
            from matplotlib.font_manager import FontProperties
            from matplotlib.textpath import TextToPath

            _MATHTEXT = (TextToPath(), FontProperties(size=1, math_fontfamily="cm"))
            try:  # mathtext leaves a wide gap before x^2; use TeX-like script offsets
                from matplotlib import _mathtext as _mt

                _mt.ComputerModernFontConstants.delta_slanted = 0.06
                _mt.ComputerModernFontConstants.delta = 0.05
                _mt.ComputerModernFontConstants.script_space = 0.07
            except Exception:
                pass
        except Exception:
            _MATHTEXT = False
    return _MATHTEXT


_TEX_SUBS = [
    (r"\\iff(?![a-zA-Z])", r"\\;\\Longleftrightarrow\\;"), (r"\\implies(?![a-zA-Z])", r"\\;\\Longrightarrow\\;"),
    (r"\\impliedby(?![a-zA-Z])", r"\\;\\Longleftarrow\\;"), (r"\\le(?![a-zA-Z])", r"\\leq"), (r"\\ge(?![a-zA-Z])", r"\\geq"),
    (r"\\ne(?![a-zA-Z])", r"\\neq"), (r"\\leqslant", r"\\leq"), (r"\\geqslant", r"\\geq"), (r"\\tfrac", r"\\TFRAC"),
    (r"\\textrm\s*\{", r"\\mathrm{"), (r"\\textbf\s*\{", r"\\mathbf{"), (r"\\textit\s*\{", r"\\mathit{"),
    (r"\\operatorname\*", r"\\operatorname"), (r"\\(?:displaystyle|textstyle|scriptstyle|limits|nolimits|nonumber|notag)(?![a-zA-Z])", ""),
    (r"\\(?:tag|label|vspace)\s*\{[^{}]*\}", ""), (r"\\hspace\s*\{[^{}]*\}", r"\\quad "),
    (r"\\(?:color|textcolor)\s*\{[^{}]*\}", ""), (r"\\(?:big|Big|bigg|Bigg)[lrm]?(?![a-zA-Z])", ""),
    (r"\\(?:boxed|cancel|bcancel|xcancel|phantom|mathstrut)(?![a-zA-Z])", ""), (r"~", r"\\ "),
]
_BRACED = r"\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}"


def _display_fracs(s: str) -> str:
    """Top-level fractions in display size, as in MathTex (nested ones stay small, as in TeX)."""
    out, depth, i = [], 0, 0
    while i < len(s):
        if s.startswith("\\frac", i) and depth == 0 and not s[i + 5:i + 6].isalpha():
            out.append("\\dfrac")
            i += 5
            continue
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            out.append(s[i:i + 2])
            i += 2
            continue
        depth += (ch == "{") - (ch == "}")
        out.append(ch)
        i += 1
    return "".join(out)


def _tex_clean(tex: str) -> str:
    s = str(tex).replace("$", r"\$").replace("\n", " ")
    s = re.sub(r"\\(?:underbrace|overbrace)\s*(" + _BRACED + r")\s*[_^]\s*(?:" + _BRACED + r"|\S)", r"\1", s)
    s = re.sub(r"\\(?:underbrace|overbrace|underset\s*" + _BRACED + r"|overset\s*" + _BRACED + r")", "", s)
    for pat, rep in _TEX_SUBS:
        s = re.sub(pat, rep, s)
    return _display_fracs(s).replace("\\TFRAC", "\\frac").strip()


def _path_points(verts, codes, scale: float, dx: float, dy: float) -> np.ndarray:
    """matplotlib path -> Manim cubic bezier points (closed subpaths)."""
    v = np.asarray(verts, dtype=float) * scale + (dx, dy)
    out: list = []
    start = cur = None
    i, n = 0, len(codes)

    def line(a, b):
        out.extend((a, a + (b - a) / 3, a + 2 * (b - a) / 3, b))

    while i < n:
        c = codes[i]
        if c == 1:  # MOVETO
            if cur is not None and not np.allclose(cur, start):
                line(cur, start)
            start = cur = v[i]
            i += 1
        elif c == 2:  # LINETO
            line(cur, v[i])
            cur = v[i]
            i += 1
        elif c == 3:  # quadratic: control, end
            q, e = v[i], v[i + 1]
            out.extend((cur, cur + 2 / 3 * (q - cur), e + 2 / 3 * (q - e), e))
            cur = e
            i += 2
        elif c == 4:  # cubic: control, control, end
            out.extend((cur, v[i], v[i + 1], v[i + 2]))
            cur = v[i + 2]
            i += 3
        elif c == 79:  # CLOSEPOLY
            if cur is not None and not np.allclose(cur, start):
                line(cur, start)
            cur = start
            i += 1
        else:
            i += 1
    if cur is not None and start is not None and not np.allclose(cur, start):
        line(cur, start)
    if not out:
        return np.zeros((0, 3))
    pts = np.asarray(out)
    return np.hstack([pts, np.zeros((len(pts), 1))])


def _parse(tex: str):
    """Lay out one mathtext string. Returns ([points per glyph], [points per rule], width) in em, or raises."""
    if tex in _LAYOUTS:
        hit = _LAYOUTS[tex]
        if isinstance(hit, Exception):
            raise hit
        return hit
    mt = _mathtext()
    if not mt:
        raise RuntimeError("matplotlib is not installed")
    t2p, prop = mt
    s = tex
    for _ in range(8):
        try:
            info, glyph_map, rects = t2p.get_glyphs_mathtext(prop, "$" + s + "$", glyph_map=_GLYPHS)
            break
        except Exception as e:  # unknown command: keep its argument, or show its name upright
            m = re.search(r"Unknown symbol: (\\[A-Za-z]+)", str(e))
            if not m:
                _LAYOUTS[tex] = e
                raise
            cmd = m.group(1)
            s = re.sub(re.escape(cmd) + r"(?![a-zA-Z])(\s*\{)?",
                       lambda mm, c=cmd: "{" if mm.group(1) else r"\mathrm{" + c[1:] + "}", s, count=1)
    else:
        _LAYOUTS[tex] = ValueError("could not lay out " + tex)
        raise _LAYOUTS[tex]
    _GLYPHS.update(glyph_map)
    glyphs = [_path_points(*_GLYPHS[gid], sc / 100.0, ox / 100.0, oy / 100.0) for gid, ox, oy, sc in info]
    rules = [_path_points(np.asarray(v, float) / 100.0, c, 1.0, 0, 0) for v, c in rects]
    xs = [p[:, 0] for p in glyphs + rules if len(p)]
    width = float(max(x.max() for x in xs)) if xs else 0.0
    _LAYOUTS[tex] = (glyphs, rules, width)
    return _LAYOUTS[tex]


def _glyph(points: np.ndarray, em: float, shift=(0.0, 0.0)) -> VMobject:
    g = VMobject(stroke_width=0, fill_opacity=1)
    if len(points):
        p = points.copy()
        p[:, 0] = p[:, 0] * em + shift[0]
        p[:, 1] = p[:, 1] * em + shift[1]
        g.set_points(p)
    return g


def _split_top(s: str, sep: str) -> list[str]:
    """Split on ``sep`` outside braces."""
    out, depth, cur, i = [], 0, "", 0
    while i < len(s):
        if s.startswith(sep, i) and depth == 0:
            out.append(cur)
            cur = ""
            i += len(sep)
            continue
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] in "{}":
            cur += s[i:i + 2]
            i += 2
            continue
        depth += (ch == "{") - (ch == "}")
        cur += ch
        i += 1
    out.append(cur)
    return out


_DELIM = r"(\\[{}]|\\[lr]angle|\\[lr]vert|[()\[\]|.])"
_ENV = re.compile(r"(?:\\left\s*" + _DELIM + r"\s*)?\\begin\{(\w+\*?)\}(?:\{[^{}]*\})?(.*?)\\end\{\2\}(?:\s*\\right\s*"
                  + _DELIM + ")?", re.S)
_ROWS_ENVS = ("aligned", "align", "gathered", "gather", "split", "equation", "eqnarray", "multline")
_DELIMS = {"pmatrix": "()", "bmatrix": "[]", "vmatrix": "||", "Vmatrix": "||", "Bmatrix": "{}", "cases": "{ "}


def _simple_block(tex: str, em: float) -> VGroup:
    """One line of maths -> glyph shapes on a baseline at y=0, starting at x=0."""
    g = VGroup()
    if not tex.strip():
        return g
    try:
        glyphs, rules, _ = _parse(tex)
        g.add(*[_glyph(p, em) for p in glyphs + rules])
    except Exception:
        txt = Text(tex_to_unicode(tex) or " ", font=FONT, font_size=em / EM_PER_POINT * 0.75)
        g.add(txt.shift(-txt.get_left() + UP * (0.25 * em - txt.get_center()[1])))
    return g


def _paren(x: float, top: float, bot: float, em: float, side: int) -> VMobject:
    """A tall parenthesis like TeX's: thick in the middle, thin at the ends."""
    h = top - bot
    bulge = min(0.35 * em + 0.04 * h, 0.9 * em) * side
    thick = 0.075 * em * side
    ts = np.linspace(0, 1, 24)

    def curve(b):
        return [[x + b * 4 * t * (1 - t), top - h * t, 0] for t in ts]
    outer = curve(bulge)
    inner = [[px - thick * 4 * t * (1 - t) - 0.012 * em * side, py, 0] for (px, py, _), t in zip(curve(bulge), ts)]
    return Polygon(*outer, *inner[::-1], stroke_width=0, fill_color=INK, fill_opacity=1)


def _grid_block(rows: list[list[str]], em: float, delims: str, align_left: bool) -> VGroup:
    """Matrix / cases / array cells in a grid with drawn delimiters, centred on the maths axis."""
    cells = [[_simple_block(c.strip(), em) for c in r] for r in rows] or [[VGroup()]]
    ncol = max(len(r) for r in cells)
    widths = [max((r[j].width if j < len(r) and len(r[j]) else 0) for r in cells) for j in range(ncol)]
    gap, rowgap = 1.0 * em, 0.45 * em
    heights = [max([c.height for c in r if len(c)] + [0.75 * em]) for r in cells]
    total_h = sum(heights) + rowgap * (len(heights) - 1)
    total_w = sum(widths) + gap * max(0, ncol - 1)
    out, y = VGroup(), total_h / 2
    for r, h in zip(cells, heights):
        x = -total_w / 2
        for j, c in enumerate(r):
            if len(c):
                c.move_to([x + (c.width / 2 if align_left else widths[j] / 2), y - h / 2, 0])
                out.add(c)
            x += widths[j] + gap
        y -= h + rowgap
    top, bot = total_h / 2 + 0.15 * em, -total_h / 2 - 0.15 * em
    h = top - bot
    for side, ch in zip((-1, 1), delims):
        x = (-total_w / 2 - 0.3 * em) if side < 0 else (total_w / 2 + 0.3 * em)
        if ch in "()":
            out.add(_paren(x, top, bot, em, side))
        elif ch in "[]":
            t, d = 0.055 * em, 0.3 * em * -side
            out.add(Polygon([x, top, 0], [x + d, top, 0], [x + d, top - t, 0], [x + side * -t, top - t, 0],
                            [x + side * -t, bot + t, 0], [x + d, bot + t, 0], [x + d, bot, 0], [x, bot, 0],
                            stroke_width=0, fill_color=INK, fill_opacity=1))
        elif ch == "|":
            out.add(Rectangle(width=0.055 * em, height=h, stroke_width=0, fill_color=INK, fill_opacity=1)
                    .move_to([x, 0, 0]))
        elif ch in "{}":
            b = Brace(Line([x, top, 0], [x, bot, 0]), direction=LEFT if side < 0 else RIGHT, color=INK, buff=0)
            b.stretch_to_fit_width(0.45 * em).stretch_to_fit_height(h)
            out.add(b.move_to([x + 0.1 * em * side, 0, 0]))
    if len(out):
        out.shift(-out.get_left() + UP * 0.25 * em)
    return out


def _part_block(tex: str, em: float) -> VGroup:
    """One part: plain maths, or matrices / several aligned rows, laid out on the baseline."""
    s = _tex_clean(tex)
    pieces, last = [], 0
    for m in _ENV.finditer(s):
        pieces.append(("tex", s[last:m.start()], None))
        explicit = None
        if m.group(1) or m.group(4):
            conv = {"\\{": "{", "\\}": "}", ".": " ", "\\langle": "(", "\\rangle": ")", "\\lvert": "|", "\\rvert": "|"}
            explicit = "".join(conv.get(d, d) if d else " " for d in (m.group(1), m.group(4)))
        pieces.append((m.group(2).rstrip("*"), m.group(3), explicit))
        last = m.end()
    pieces.append(("tex", s[last:], None))
    blocks = VGroup()
    x = 0.0
    for kind, body, explicit in pieces:
        if kind == "tex" and "\\\\" not in body:
            b = _simple_block(body, em)
        elif kind == "tex" or (kind in _ROWS_ENVS and not explicit):
            rows = [r for r in _split_top(body, "\\\\") if r.strip()]
            halves = [_split_top(r, "&") for r in rows]
            if any(len(h) > 1 for h in halves):  # align on the first &
                lefts = [_simple_block(h[0], em) for h in halves]
                rights = [_simple_block("".join(h[1:]), em) for h in halves]
                lw = max([lb.width for lb in lefts] + [0])
                b, y = VGroup(), 0.0
                for lb, rb in zip(lefts, rights):
                    lb.shift(RIGHT * (lw - lb.width) + UP * y)
                    rb.shift(RIGHT * (lw + (0.28 * em if len(lb) else 0)) + UP * y)
                    b.add(lb, rb)
                    y -= 1.5 * em
            else:
                b, y = VGroup(), 0.0
                for r in rows:
                    rb = _simple_block(r, em)
                    b.add(rb.shift(UP * y))
                    y -= 1.5 * em
                if len(b):
                    cx = b.get_center()[0]
                    for rb in b:
                        rb.shift(RIGHT * (cx - rb.get_center()[0]))
            if len(b):
                b.shift(UP * (0.25 * em - b.get_center()[1]))
        else:
            rows = [r for r in _split_top(body, "\\\\") if r.strip()]
            cells = [_split_top(r, "&") for r in rows]
            b = _grid_block(cells, em, explicit or _DELIMS.get(kind, "  "), align_left=kind in ("cases",) + _ROWS_ENVS)
        if len(b):
            b.shift(RIGHT * (x - b.get_left()[0] + (0.28 * em if len(blocks) else 0)))
            x = b.get_right()[0]
            blocks.add(*b.submobjects)
    return blocks


def _split_parts(strings, isolate) -> list[str]:
    parts = []
    for s in strings:
        s = str(s)
        if "{{" in s:  # MathTex("{{a}}^2 + {{b}}^2") notation
            parts.extend(p for p in re.split(r"\{\{(.*?)\}\}", s) if p.strip())
        else:
            parts.append(s)
    for key in sorted({str(k) for k in isolate if str(k)}, key=len, reverse=True):
        nxt = []
        for p in parts:
            bits = p.split(key)
            for i, b in enumerate(bits):
                if b.strip():
                    nxt.append(b)
                if i < len(bits) - 1:
                    nxt.append(key)
        parts = nxt
    return parts or [""]


def _layout(parts: list[str], em: float) -> list[VGroup]:
    """Glyphs for each part, typeset together so spacing matches TeX."""
    cleaned = [_tex_clean(p) for p in parts]
    plain = all("\\begin" not in c and "\\\\" not in c for c in cleaned)
    if plain and len(parts) > 1:
        try:
            counts = []
            for k in range(1, len(cleaned) + 1):
                g, r, _ = _parse(" ".join(cleaned[:k]))
                counts.append((len(g), len(r)))
            glyphs, rules, _ = _parse(" ".join(cleaned))
            if counts[-1] == (len(glyphs), len(rules)) and all(
                    a[0] <= b[0] and a[1] <= b[1] for a, b in zip(counts, counts[1:])):
                out, g0, r0 = [], 0, 0
                for g1, r1 in counts:
                    out.append(VGroup(*[_glyph(p, em) for p in glyphs[g0:g1] + rules[r0:r1]]))
                    g0, r0 = g1, r1
                return out
        except Exception:
            pass
    out, x = [], 0.0
    for p in parts:  # typeset each part on its own and set them side by side on one baseline
        b = _part_block(p, em)
        if len(b):
            b.shift(RIGHT * (x - b.get_left()[0] + (0.17 * em if x else 0)))
            x = b.get_right()[0]
        out.append(b)
    return out


class _Owner:
    """Shared by the parts of one equation, so the layout check can put eq[0:2], eq[2:5] ... back together.
    (Kept apart from ``_vtma_owner``, which is a weak reference to what a label belongs to.)"""

    def __call__(self):  # a board carried from an older part may still hold it as ``_vtma_owner``: no owner
        return None


def _typeset_arrange(self, direction=RIGHT, *args, **kwargs):
    """An equation's parts are already set by TeX. Lining them up again by their centres (eq.arrange(RIGHT)) drops
    a superscript part to the baseline and undoes TeX's spacing, so a sideways arrange keeps the typeset layout;
    stacking the parts (DOWN or UP) is still done."""
    if abs(float(np.asarray(direction, dtype=float)[1])) < 1e-6:
        return self
    return VMobject.arrange(self, direction, *args, **kwargs)


def _mark_parts(mob, size: float):
    mob.arrange = types.MethodType(_typeset_arrange, mob)
    owner = _Owner()
    for i, part in enumerate(mob.submobjects):
        if isinstance(part, MathTexPart):
            part._vtma_fs, part._vtma_h0, part._vtma_eqgroup = float(size), float(part.height), owner
            part._vtma_index = i
    return mob


_LOST_ESCAPES = {"\t": "\\t", "\b": "\\b", "\f": "\\f", "\r": "\\r", "\a": "\\a", "\v": "\\v"}
_BARE_COMMAND = re.compile(r"(?<![\\A-Za-z])(mathbf|mathrm|mathit|mathbb|mathcal|boldsymbol|operatorname|textbf|"
                           r"text|d?frac|sqrt|hat|vec|bar|tilde|overline)(?=\s*\{)")


def _restore_escapes(s, math: bool = True):
    """A command written in a plain Python string ("\\times" without r"...") loses its backslash to an escape:
    a tab (\\times, \\text), a form feed (\\frac), a backspace (\\beta), a carriage return (\\right). No formula means those
    characters, so the command is put back; in maths, so is a newline before a letter (\\neq, \\nabla, \\nu)."""
    if not isinstance(s, str):
        return s
    for ch, rep in _LOST_ESCAPES.items():
        s = s.replace(ch, rep)
    if not math:
        return s
    s = _BARE_COMMAND.sub(r"\\\1", s)  # "mathbf{-10}" (backslash left out) would be set as the letters m·a·t·h·b·f
    return _math_dollars(re.sub(r"\n(?=[A-Za-z])", r"\\n", s))


def _math_dollars(s: str) -> str:
    """"$\\eta = 0.5$" in a formula: it is in maths mode already, so the dollars (which would be drawn as dollar signs)
    go, and words between pairs of them ("$\\frac{1}{3}$ bounce") are set as text. A price ("\\$5") stays."""
    bits = re.split(r"(?<!\\)\$", s)
    if len(bits) == 1:
        return s
    if len(bits) % 2 == 0:  # an odd number of them: no pairs to read
        return "".join(bits)
    return "".join(b if i % 2 or not b.strip() else r"\text{" + b + "}" for i, b in enumerate(bits))


class CMMath(VMobject):
    """MathTex look-alike typeset in Computer Modern without LaTeX. Same multi-part API as MathTex."""

    arrange = _typeset_arrange

    def __init__(self, *tex_strings, font_size: float = DEFAULT_FONT_SIZE, color=None, tex_to_color_map=None,
                 substrings_to_isolate=None, arg_separator: str = " ", should_center: bool = True, text_mode: bool = False,
                 **kwargs):
        for k in ("tex_template", "tex_environment", "stroke_width", "organize_left_to_right"):
            kwargs.pop(k, None)
        try:
            super().__init__(**kwargs)
        except TypeError:
            super().__init__()
        tex_strings = [_restore_escapes(s, not text_mode) for s in tex_strings]
        strings = [_text_to_math(s) for s in tex_strings] if text_mode else list(tex_strings)
        self.tex_strings = _split_parts(strings, list(substrings_to_isolate or []) + list((tex_to_color_map or {}).keys()))
        self.tex_string = arg_separator.join(self.tex_strings)
        self.arg_separator = arg_separator
        em = font_size * EM_PER_POINT
        for tex, glyphs in zip(self.tex_strings, _layout(self.tex_strings, em)):
            part = MathTexPart()
            part.tex_string = tex
            part.add(*glyphs.submobjects)
            self.add(part)
        self.set_fill(color or INK, opacity=1).set_stroke(color or INK, width=0)
        if should_center:
            self.center()
        self._font_size = font_size
        self.initial_height = max(self.height, 1e-6)
        _mark_parts(self, font_size)
        _own_parts(self)
        for key, col in (tex_to_color_map or {}).items():
            self.set_color_by_tex(key, col)

    @property
    def font_size(self) -> float:
        return self.height / self.initial_height * self._font_size if self.initial_height else self._font_size

    @font_size.setter
    def font_size(self, value: float) -> None:
        if self.height > 1e-6 and value > 0:
            self.scale(value / self.font_size)

    def get_tex_string(self) -> str:
        return self.tex_string

    def get_parts_by_tex(self, tex, substring: bool = True, case_sensitive: bool = True) -> VGroup:
        def ok(s):
            a, b = (tex, s) if case_sensitive else (str(tex).lower(), s.lower())
            return a in b if substring else a == b
        return VGroup(*[p for p in self.submobjects if ok(getattr(p, "tex_string", ""))])

    def get_part_by_tex(self, tex, **kwargs):
        parts = self.get_parts_by_tex(tex, **kwargs)
        return parts[0] if len(parts) else None

    def set_color_by_tex(self, tex, color, **kwargs):
        for p in self.get_parts_by_tex(tex, **kwargs):
            p.set_color(color)
        return self

    def set_opacity_by_tex(self, tex, opacity: float = 0.5, remaining_opacity=None, **kwargs):
        if remaining_opacity is not None:
            self.set_opacity(remaining_opacity)
        for p in self.get_parts_by_tex(tex, **kwargs):
            p.set_opacity(opacity)
        return self

    def set_color_by_tex_to_color_map(self, texs_to_color_map, **kwargs):
        for tex, color in texs_to_color_map.items():
            self.set_color_by_tex(tex, color, **kwargs)
        return self

    def index_of_part(self, part) -> int:
        return self.submobjects.index(part) if part in self.submobjects else -1

    def index_of_part_by_tex(self, tex, **kwargs) -> int:
        part = self.get_part_by_tex(tex, **kwargs)
        return self.index_of_part(part) if part is not None else -1

    def sort_alphabetically(self) -> None:
        self.submobjects.sort(key=lambda m: getattr(m, "tex_string", ""))


def _text_to_math(s: str) -> str:
    """Tex (text mode) -> maths with \\text{} pieces: "Area is $x^2$" -> \\text{Area is }x^2."""
    bits = re.split(r"(?<!\\)\$(.*?)(?<!\\)\$", str(s))
    out = []
    for i, b in enumerate(bits):
        if i % 2:
            out.append(b)
        elif b:
            for line_i, line in enumerate(b.split("\\\\")):
                if line_i:
                    out.append("\\\\")
                if line:
                    out.append(r"\text{" + line.replace("{", "").replace("}", "").replace("\\", "") + "}")
    return "".join(out)


class CMTex(CMMath):
    """Tex look-alike (text mode, $...$ for inline maths) without LaTeX."""

    def __init__(self, *tex_strings, arg_separator: str = "", **kwargs):
        super().__init__(*tex_strings, arg_separator=arg_separator, text_mode=True, **kwargs)


class CMLabel(CMMath):
    """Single-string label (Manim's number line numbers, DecimalNumber digits, axis labels)."""

    def __init__(self, tex_string="", *args, **kwargs):
        kwargs.pop("substrings_to_isolate", None)
        kwargs.pop("tex_to_color_map", None)
        super().__init__(str(tex_string), **kwargs)
        part = self.submobjects[0] if self.submobjects else None
        if part is not None:  # glyphs directly under the label, like SingleStringMathTex
            self.remove(part)
            self.add(*part.submobjects)


def _own_parts(eq):
    """Each part knows its equation, however the equation was made (M(...) or MathTex(...)): the working column
    then writes eq[0], eq[1:3], eq[3:] on one row, each in its place, as the narration reaches them."""
    for p in eq.submobjects:
        p._vtma_eq = weakref.ref(eq)
    return eq


class _SafeMathTex(_RealMathTex):
    """Real LaTeX when it works; Computer Modern via matplotlib when LaTeX rejects the string."""

    def __new__(cls, *args, **kwargs):
        args = tuple(_upright_words(_restore_escapes(a)) for a in args)
        try:
            return _own_parts(_mark_parts(_RealMathTex(*args, **kwargs), kwargs.get("font_size", DEFAULT_FONT_SIZE)))
        except Exception:
            return _own_parts(CMMath(*args, **kwargs))


def _text_mode_vars(a):
    """Tex("q_{1}=+1") is text mode, where "_" is not a subscript: LaTeX draws "q˙1". A letter with a subscript or a
    power is set as maths, as T() does: "$q_{1}$=+1"."""
    if isinstance(a, str) and "$" not in a and _LOOSE_VAR.search(a):
        return _LOOSE_VAR.sub(r"$\1\2\3$", a)
    return a


class _SafeTex(_RealTex):
    def __new__(cls, *args, **kwargs):
        args = tuple(_text_mode_vars(_restore_escapes(a, math=False)) for a in args)
        try:
            return _mark_parts(_RealTex(*args, **kwargs), kwargs.get("font_size", DEFAULT_FONT_SIZE))
        except Exception:
            return CMTex(*args, **kwargs)


if HAS_LATEX:
    MathTex = _SafeMathTex  # noqa: F811
    Tex = _SafeTex  # noqa: F811
else:
    # Generated code keeps using MathTex/Tex. Manim itself also builds LaTeX for axis numbers and
    # DecimalNumber digits, so point those at the Computer Modern renderer as well.
    MathTex = CMMath  # noqa: F811
    Tex = CMTex  # noqa: F811
    import sys as _sys

    for _name, _mod in list(_sys.modules.items()):
        if _name.startswith("manim") and _mod is not None:
            for _attr, _repl in (("MathTex", CMMath), ("Tex", CMTex), ("SingleStringMathTex", CMLabel)):
                if getattr(_mod, _attr, None) is not None and _attr in vars(_mod):
                    setattr(_mod, _attr, _repl)
    NumberLine.set_default(label_constructor=CMLabel)
    DecimalNumber.set_default(mob_class=CMLabel)


_WORDLESS = re.compile(r"\\(?:text|textrm|textbf|textit|mathrm|mathbf|mathit|mathsf|mathtt|mathcal|mathbb|mbox|"
                       r"operatorname|color|begin|end)\s*\{[^{}]*\}")
_FUNCS = {"sin", "cos", "tan", "log", "ln", "exp", "max", "min", "arg", "det", "lim", "sup", "inf", "gcd"}


def _upright_words(tex):
    """Words in a formula are set upright, as words: "Target: 10" in maths mode would read as the italic product
    T*a*r*g*e*t. A run of words with at least one of three letters or more becomes \\text{...}; a lone function name
    (max, log) becomes its command. Single letters and pairs (x, dL) stay variables."""
    if not isinstance(tex, str) or not re.search(r"[A-Za-z]{3}", tex):
        return tex

    def words(seg):
        def sub(m):
            run, a, b = m.group(0), m.start(), m.end()
            if not any(len(w) >= 3 for w in run.split()):
                return run
            if run.lower() in _FUNCS:
                return "\\" + run.lower() + " "
            # a space between a word and a variable or number is kept (maths mode drops spaces)
            pre = " " if a >= 2 and seg[a - 1] == " " and seg[a - 2].isalnum() else ""
            post = " " if b + 1 < len(seg) and seg[b] == " " and seg[b + 1].isalnum() else ""
            return "\\text{" + pre + run + post + "}"
        return re.sub(r"(?<![\\A-Za-z])[A-Za-z]{2,}(?:[ ]+[A-Za-z]{2,})*(?![A-Za-z])", sub, seg)
    out, last = [], 0
    for m in _WORDLESS.finditer(tex):
        out += [words(tex[last:m.start()]), m.group(0)]
        last = m.end()
    return "".join(out + [words(tex[last:])])


def M(*parts, size: float = 48, color=INK, **kw):
    """An equation. Pass several strings to colour/animate parts separately: M("E", "=", "mc^2")."""
    size = kw.pop("font_size", size)  # Manim's own name for it: the same thing
    eq = MathTex(*[_upright_words(_restore_escapes(p)) for p in parts], font_size=size, color=color, **kw)
    for p in eq.submobjects:  # a part knows its equation: work.add(eq[0:2]) then work.add(eq[2]) write one row
        p._vtma_eq = weakref.ref(eq)
    return eq


def fit(mob: Mobject, max_w: float = FW - 1.2, max_h: float = FH - 1.6) -> Mobject:
    """Shrink a mobject (never grow it) so it fits inside the frame."""
    if mob.width > max_w:
        mob.scale_to_fit_width(max_w)
    if mob.height > max_h:
        mob.scale_to_fit_height(max_h)
    return mob


def keep_in_frame(mob: Mobject, margin: float = 0.35) -> Mobject:
    """Nudge a mobject back inside the visible frame."""
    fit(mob, FW - 2 * margin, FH - 2 * margin)
    dx = max(0, -FW / 2 + margin - mob.get_left()[0]) - max(0, mob.get_right()[0] - (FW / 2 - margin))
    dy = max(0, SAFE_BOTTOM - mob.get_bottom()[1]) - max(0, mob.get_top()[1] - (FH / 2 - margin))
    return mob.shift(RIGHT * dx + UP * dy)


def title_card(title: str, subtitle: str | None = None, color=INK) -> VGroup:
    """Chapter opener: a big Computer Modern title, a thin rule, an optional grey subtitle."""
    t = fit(T(title, size=64, color=color), FW - 2)
    rule = Line(LEFT, RIGHT, stroke_width=2, color=MUTED).set_width(max(t.width * 0.9, 3))
    g = VGroup(t, rule)
    if subtitle:
        g.add(fit(T(subtitle, size=32, color=MUTED), FW - 2))
    return g.arrange(DOWN, buff=0.3)


def heading(text: str, color=INK, size: float = 44) -> VGroup:
    """A title pinned to the top edge with an underline (like Manim's Title)."""
    t = fit(T(text, size=size, color=color), FW - 2)
    rule = Line(LEFT, RIGHT, stroke_width=2, color=MUTED).set_width(FW - 2.5).next_to(t, DOWN, buff=0.15)
    return VGroup(t, rule).to_edge(UP, buff=0.3)


def label(text: str, target: Mobject, direction=UP, color=INK, size: float = 30, buff: float = 0.2) -> Text:
    return T(text, size=size, color=color).next_to(target, direction, buff=buff)


def shaded(mob: VMobject, color=ACCENTS["blue"], fill: float = 0.4, stroke: float = 3) -> VMobject:
    """The 3Blue1Brown shape style: a bright outline and a see-through fill of the same colour."""
    return mob.set_stroke(color, width=stroke).set_fill(color, opacity=fill)


def _note_looks(mobs) -> None:
    """Each part's own fill and outline opacity, as it first comes on the board (see _set_opacity_own_look)."""
    for m in mobs:
        if not isinstance(m, Mobject):
            continue
        for f in m.family_members_with_points():
            if isinstance(f, VMobject) and getattr(f, "_vtma_look", None) is None:
                fo, so = f.get_fill_opacities(), f.get_stroke_opacities()
                f._vtma_look = (float(np.max(fo)) if len(fo) else 0.0, float(np.max(so)) if len(so) else 0.0)


_manim_set_opacity = VMobject.set_opacity


def _set_opacity_own_look(self, opacity, family: bool = True):
    """Manim's set_opacity sets fill and outline alike, so an outlined box or a plotted curve dimmed and lit again
    with set_opacity(1) came back filled in solid (white boxes hiding their numbers, a curve turned into a green
    blob). Here a part keeps its own look: set_opacity(1) brings it back as it first came on the board, and 0.3
    dims that look. Parts never shown yet behave as in Manim."""
    for m in (self.get_family() if family else [self]):
        if not isinstance(m, VMobject):
            continue
        look = getattr(m, "_vtma_look", None)
        if look is None or (look[0] <= 1e-3 and look[1] <= 1e-3):
            _manim_set_opacity(m, opacity, family=False)
            continue
        m.set_fill(opacity=look[0] * opacity, family=False)
        m.set_stroke(opacity=look[1] * opacity, family=False)
        m.set_stroke(opacity=opacity, family=False, background=True)
    return self


VMobject.set_opacity = _set_opacity_own_look


def _dimmed(m: Mobject, factor: float) -> Animation | None:
    """Fade ``m`` to ``factor`` of its own opacities (1: back to them). Each part keeps its own: an outline box stays
    an outline when it is lit again, rather than being filled in (``set_opacity(1)`` sets fill and outline alike)."""
    parts = [x for x in m.family_members_with_points() if isinstance(x, VMobject)]
    if not parts:
        return None
    target = m.copy()
    changed = False
    for src, tgt in zip(parts, [x for x in target.family_members_with_points() if isinstance(x, VMobject)]):
        full = getattr(src, "_vtma_full", None)
        if factor < 1 and full is None:  # remember the opacities it has when lit
            fo, so = src.get_fill_opacities(), src.get_stroke_opacities()
            full = src._vtma_full = (float(np.max(fo)) if len(fo) else 0.0, float(np.max(so)) if len(so) else 0.0)
        if full is None:
            continue  # never dimmed: already as it should be
        if factor >= 1:
            src._vtma_full = None
        tgt.set_fill(opacity=full[0] * min(factor, 1), family=False)
        tgt.set_stroke(opacity=full[1] * min(factor, 1), family=False)
        changed = True
    return Transform(m, target) if changed else None


def focus(group: Mobject, *keep: Mobject, opacity: float = DIM) -> AnimationGroup:
    """Dim every part of ``group`` except ``keep`` (pass nothing to light everything up again)."""
    keep_ids = {id(m) for k in keep for m in k.get_family()}
    anims = []
    for m in group.submobjects:
        lit = not keep or any(id(x) in keep_ids for x in m.get_family())
        a = _dimmed(m, 1 if lit else opacity)
        if a is not None:
            anims.append(a)
    return AnimationGroup(*anims) if anims else Wait(0.1)


def check_mark(color=ACCENTS["green"], size: float = 0.32) -> VMobject:
    return VMobject(stroke_color=color, stroke_width=6).set_points_as_corners(
        [[-0.5, 0.05, 0], [-0.15, -0.35, 0], [0.55, 0.45, 0]]).scale(size / 0.9)


def chip(symbol: str, meaning: str, color=ACCENTS["blue"]) -> VGroup:
    """Legend entry for a symbol that comes back later: coloured symbol, then its meaning in words."""
    s = M(symbol, size=40, color=color)
    m = T("= " + meaning, size=28, color=MUTED)
    return VGroup(s, m).arrange(RIGHT, buff=0.18)


def checkpoint(items: list[str], heading: str = "You can now") -> VGroup:
    """'You should now be able to...' list shown after a major idea."""
    head = T(heading, size=44, color=ACCENTS["yellow"])
    rule = Line(LEFT, RIGHT, stroke_width=2, color=ACCENTS["yellow"]).set_width(head.width + 0.6)
    rows = VGroup(*[VGroup(check_mark(), wrap(i, 44, 32)).arrange(RIGHT, buff=0.3, aligned_edge=UP) for i in items])
    rows.arrange(DOWN, aligned_edge=LEFT, buff=0.32)
    top = VGroup(head, rule).arrange(DOWN, buff=0.15)
    return fit(VGroup(top, rows).arrange(DOWN, buff=0.5))


def highlight(mob: Mobject, color=ACCENTS["yellow"], buff: float = 0.12) -> SurroundingRectangle:
    return SurroundingRectangle(mob, color=color, buff=buff, stroke_width=3)


def brace_label(mob: Mobject, text: str, direction=DOWN, color=INK, size: float = 30) -> VGroup:
    b = Brace(mob, direction=direction, color=color)
    t = T(text, size=size, color=color).next_to(b, direction, buff=0.12)
    return VGroup(b, t)


def number_row(values, color=INK, size: float = 40, box: bool = True) -> VGroup:
    """A row of numbers in cells (vectors, arrays, lists)."""
    cells = VGroup()
    for v in values:
        t = M(str(v), size=size, color=color)
        if box:
            sq = Square(side_length=max(0.8, t.width + 0.35), color=MUTED, stroke_width=2)
            cells.add(VGroup(sq, t.move_to(sq)))
        else:
            cells.add(t)
    return cells.arrange(RIGHT, buff=0 if box else 0.4)


def bar_chart(values, labels=None, colors=None, max_height: float = 3.5, width: float = 0.7, gap: float = 0.35) -> VGroup:
    vmax = max([abs(v) for v in values] + [1e-9])
    bars = VGroup()
    for i, v in enumerate(values):
        col = (colors[i % len(colors)] if colors else list(ACCENTS.values())[i % len(ACCENTS)])
        r = shaded(Rectangle(width=width, height=max(0.02, abs(v) / vmax * max_height)), col, fill=0.7, stroke=2)
        r.move_to(RIGHT * i * (width + gap), aligned_edge=DOWN)
        g = VGroup(r)
        if labels:
            g.add(T(str(labels[i]), size=26, color=MUTED).next_to(r, DOWN, buff=0.15))
        bars.add(g)
    return bars


# --------------------------------------------------------------------------- characters

class Student(VGroup):
    """A round curious student (an original design: a flat-coloured blob with big eyes and little feet).
    Moods: neutral, happy, curious, confused, surprised, thinking."""

    def __init__(self, color=ACCENTS["blue"], size: float = 0.55, mood: str = "curious", **kw):
        super().__init__(**kw)
        self.size = size
        self.body = Circle(radius=size, fill_color=color, fill_opacity=1, stroke_width=0)
        feet = VGroup(*[RoundedRectangle(width=size * 0.42, height=size * 0.2, corner_radius=size * 0.1, fill_color=color,
                                         fill_opacity=1, stroke_width=0).move_to(self.body.get_center()
                                                                                 + RIGHT * sx * size * 0.42 + DOWN * size * 0.97)
                        for sx in (-1, 1)])
        self.eyes = VGroup()
        self.pupils = VGroup()
        for sx in (-1, 1):
            white = Ellipse(width=size * 0.44, height=size * 0.54, fill_color=WHITE, fill_opacity=1, stroke_width=0)
            white.move_to(self.body.get_center() + RIGHT * sx * size * 0.3 + UP * size * 0.22)
            pupil = VGroup(Circle(radius=size * 0.12, fill_color=BLACK, fill_opacity=1, stroke_width=0),
                           Circle(radius=size * 0.035, fill_color=WHITE, fill_opacity=1, stroke_width=0)
                           .shift(UR * size * 0.045)).move_to(white)
            self.eyes.add(white)
            self.pupils.add(pupil)
        self.mood = mood
        self.mouth = self._mouth(mood)
        self.add(feet, self.body, self.eyes, self.pupils, self.mouth)

    def _mouth(self, mood: str) -> VMobject:
        s, c = self.size, self.body.get_center() + DOWN * self.size * 0.36
        col = BLACK
        if mood == "happy":
            m = Arc(radius=s * 0.3, start_angle=PI * 1.15, angle=PI * 0.7, color=col, stroke_width=5)
        elif mood == "confused":
            m = FunctionGraph(lambda x: 0.06 * s * np.sin(x * 18 / s), x_range=[-s * 0.25, s * 0.25], color=col, stroke_width=5)
        elif mood == "surprised":
            m = Ellipse(width=s * 0.24, height=s * 0.32, fill_color=col, fill_opacity=1, stroke_width=0)
        elif mood == "curious":
            m = Circle(radius=s * 0.08, fill_color=col, fill_opacity=1, stroke_width=0)
        elif mood == "thinking":
            m = Line(LEFT * s * 0.18, RIGHT * s * 0.12, color=col, stroke_width=5).rotate(0.25)
        else:
            m = Line(LEFT * s * 0.18, RIGHT * s * 0.18, color=col, stroke_width=5)
        return m.move_to(c)

    def change(self, mood: str) -> Animation:
        """Animation to a new mood: self.play(student.change("happy"))."""
        new = self._mouth(mood).move_to(self.body.get_center() + DOWN * self.size * 0.36)
        self.mood = mood
        return Transform(self.mouth, new)

    def look_at(self, point) -> Animation:
        point = point.get_center() if isinstance(point, Mobject) else np.array(point)
        anims = []
        for white, pupil in zip(self.eyes, self.pupils):
            d = point - white.get_center()
            n = np.linalg.norm(d[:2])
            off = d / n * self.size * 0.1 if n > 1e-6 else ORIGIN
            anims.append(pupil.animate.move_to(white.get_center() + off))
        return AnimationGroup(*anims)

    def blink(self) -> Animation:
        """Eyes shut and open again (one animation that ends where it started)."""
        eyes = VGroup(self.eyes, self.pupils)
        return eyes.animate(rate_func=there_and_back, run_time=0.25).stretch(0.1, 1)

    def says(self, text: str, width: int = 26, side=UR) -> VGroup:
        """Speech bubble attached to the student. Animate it with FadeIn(bubble)."""
        return bubble(text, self, width=width, side=side)


_ACTIVE_SCENE = None


def bubble(text: str, speaker: Mobject | None = None, width: int = 26, side=UR, size: float = 30) -> VGroup:
    """White-outlined speech bubble on black, with a tail pointing at the speaker, on the side where it hides the
    least of what is on screen."""
    body = wrap(text, width, size, color=INK, align=LEFT)
    box = RoundedRectangle(width=body.width + 0.6, height=body.height + 0.5, corner_radius=0.3,
                           fill_color=BG, fill_opacity=1, stroke_color=INK, stroke_width=2.5)
    body.move_to(box)
    group = VGroup(box, body)
    if speaker is not None:
        def covered(g) -> float:  # how much of the speaker the bubble hides
            a, b = _box(g.family_members_with_points()), _box(speaker.family_members_with_points())
            ix, iy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            return max(0.0, ix) * max(0.0, iy) / max((b[2] - b[0]) * (b[3] - b[1]), 1e-6)
        scene = _ACTIVE_SCENE() if _ACTIVE_SCENE is not None else None
        try:
            taken = scene._taken_for(group, also_skip=(speaker,)) if scene is not None else np.zeros((0, 4))
        except Exception:  # placement is a convenience: never stops the scene
            taken = np.zeros((0, 4))
        best = None
        for buff in (0.25, 0.6):
            for d in [side] + [s for s in (UR, UL, RIGHT, LEFT, UP, DR, DL, DOWN) if not np.allclose(s, side)]:
                keep_in_frame(group.next_to(speaker, d, buff=buff))  # near the frame edge the bubble is pushed back
                hidden = covered(group)                               # in, which can land it on the speaker
                cost = 10 * hidden + _clash(_mbox(group), taken, 0.1)  # ...and it should hide nothing else either
                if best is None or cost < best[0] - 1e-6:
                    best = (cost, group.get_center())
            if best[0] < 0.02:
                break
        group.move_to(best[1])
        tail = _bubble_tail(box, speaker)
        group = VGroup(box, tail, body)
        group._vtma_tail = (box, tail, weakref.ref(speaker))  # re-aimed if the bubble is moved before it is shown
    else:
        keep_in_frame(group)
    group._vtma_bubble = True  # the layout check does not count it as the picture
    return group


def _bubble_tail(box: Mobject, speaker: Mobject) -> VMobject:
    """A tail from the edge of the bubble that faces the speaker, ending just short of the speaker."""
    c, sp = box.get_center(), speaker.get_center()
    lft, r, b, t = box.get_left()[0], box.get_right()[0], box.get_bottom()[1], box.get_top()[1]
    w = 0.16
    if sp[1] < b or sp[1] > t:  # speaker below / above: tail from the bottom / top edge
        y = b if sp[1] < b else t
        x = float(np.clip(c[0] + (sp[0] - c[0]) * 0.6, lft + 0.45, r - 0.45))
        base, across, inward = np.array([x, y, 0]), np.array([w, 0, 0]), np.array([0, 0.05 if y == b else -0.05, 0])
    else:  # beside: tail from the left / right edge
        x = lft if sp[0] < lft else r
        y = float(np.clip(c[1] + (sp[1] - c[1]) * 0.6, b + 0.3, t - 0.3))
        base, across, inward = np.array([x, y, 0]), np.array([0, w, 0]), np.array([0.05 if x == lft else -0.05, 0, 0])
    target = speaker.get_boundary_point(base - sp) if hasattr(speaker, "get_boundary_point") else sp
    tip = target + (base - target) * 0.15
    tail = VMobject(fill_color=BG, fill_opacity=1, stroke_color=INK, stroke_width=2.5)
    return tail.set_points_as_corners([base - across + inward, tip, base + across + inward])


def _aim_tails(mobs) -> None:
    """Point every speech bubble's tail at its speaker again: scene code often moves a bubble (or the speaker) after
    says(), which would leave the tail pointing at empty space."""
    for m in mobs:
        for sm in m.get_family():
            parts = getattr(sm, "_vtma_tail", None)
            speaker = parts[2]() if parts else None
            if speaker is not None:
                parts[1].set_points(_bubble_tail(parts[0], speaker).points)


def frozen_frame(opacity: float = 1.0) -> Mobject:
    """The exact frame the learner paused on (only in question/answer scenes)."""
    if not FRAME_IMAGE or not os.path.exists(FRAME_IMAGE):
        return Rectangle(width=FW, height=FH, fill_color=BG, fill_opacity=1, stroke_width=0)
    img = ImageMobject(FRAME_IMAGE)
    img.stretch_to_fit_width(FW)
    img.stretch_to_fit_height(FH)
    img.set_opacity(opacity)
    return img


def dim_layer(opacity: float = 0.6) -> Rectangle:
    return Rectangle(width=FW + 0.2, height=FH + 0.2, fill_color=BG, fill_opacity=opacity, stroke_width=0)


# --------------------------------------------------------------------------- the scene

# --------------------------------------------------------------------------- measured layout check
# Measured on every settled frame (when a narration line starts, during holds, at the end) and handed to
# the layout review as plain sentences, like Storybook's VTMA.layout. Sizes are in MathTex font-size units
# (letter height); Text of size s reads like MathTex of size 1.339 s.

TINY_SIZE = 28       # letters smaller than MathTex size 28 are hard to read on a phone
LABEL_SIZE = 34      # what a label should be at least
MAIN_EQ_SIZE = 34    # an equation of 7+ symbols smaller than this looks lost on the board
CLOSE = 0.12  # letters of two separate labels nearer than this read as one block
EDGE = 0.2  # text nearer than this to the frame's side or top edge looks cut off
SMALL_PICTURE = 1 / 3  # the drawings together should span at least a third of the frame height (or width)
_SSMT = next((c for c in _RealMathTex.__mro__ if c.__name__ == "SingleStringMathTex"), _RealMathTex)


def _shown_pieces(mob, on: set) -> list:
    """The largest pieces of ``mob`` that are on screen (``on``: ids of everything drawn) when ``mob`` itself is not:
    a picture built up piece by piece is on screen as those pieces."""
    out = []

    def walk(m):
        for sm in m.submobjects:
            if id(sm) in on:
                if len(sm.get_all_points()) and _opacity(sm) >= 0.05:
                    out.append(sm)
            else:
                walk(sm)
    walk(mob)
    return out


def _opacity(mob) -> float:
    best = 0.0
    for sm in mob.family_members_with_points():
        if not isinstance(sm, VMobject):
            return 1.0
        fill = sm.get_fill_opacities()
        if len(fill):
            best = max(best, float(np.max(fill)))
        if sm.get_stroke_width() > 0:
            stroke = sm.get_stroke_opacities()
            if len(stroke):
                best = max(best, float(np.max(stroke)))
        if best >= 0.99:
            break
    return best


def _val(v: float) -> str:
    v = float(v)
    return "0" if abs(v) < 5e-4 else f"{v:.3g}".replace("-", "−")


def _ticks(lo: float, hi: float, n: int = 3) -> list[float]:
    """n round values across [lo, hi]: whole numbers when the range is wide enough."""
    vals = np.linspace(lo, hi, n)
    nd = 0 if hi - lo >= 2 * (n - 1) - 1e-9 else 1
    return sorted({round(float(v), nd) for v in vals})


def _graph_values(mobs) -> list[str]:
    """Each plotted curve and surface on screen as a few of its values. The on-screen check reads text only: a surface
    drawn from the wrong formula (a twisted sheet where the lesson's loss is a bowl) would pass it otherwise."""
    out, seen = [], set()
    for m in mobs:
        for f in m.get_family():
            if id(f) in seen:
                continue
            seen.add(id(f))
            try:
                tag = getattr(f, "_vtma_fn", None)
                if tag and tag[0] == "surface" and _opacity(f) >= 0.05:
                    _kind, fn, xr, yr, labels = tag
                    names = [tex_to_unicode(str(n)) if n else d for n, d in zip(tuple(labels) + (None,) * 3, "xyz")]
                    pts = [(x, y) for x in _ticks(*xr) for y in _ticks(*yr)]
                    vals = ", ".join(f"({_val(x)}, {_val(y)}) → {_val(fn(x, y))}" for x, y in pts)
                    gx, gy = np.linspace(xr[0], xr[1], 41), np.linspace(yr[0], yr[1], 41)
                    zz = np.array([[float(fn(x, y)) for x in gx] for y in gy])
                    lo, hi = np.unravel_index(np.argmin(zz), zz.shape), np.unravel_index(np.argmax(zz), zz.shape)
                    out.append(f"graph: surface, height {names[2]} over ({names[0]}, {names[1]}); heights {vals}; "
                               f"lowest {_val(zz[lo])} at ({_val(gx[lo[1]])}, {_val(gy[lo[0]])}), highest "
                               f"{_val(zz[hi])} at ({_val(gx[hi[1]])}, {_val(gy[hi[0]])})")
                elif callable(getattr(f, "underlying_function", None)) and hasattr(f, "t_min") and _opacity(f) >= 0.05:
                    fn = f.underlying_function
                    xs = _ticks(float(f.t_min), float(f.t_max), 5)
                    out.append("graph: curve; values " + ", ".join(f"{_val(x)} → {_val(fn(x))}" for x in xs))
            except Exception:  # a description, not a check: a function that fails somewhere is just not described
                continue
    return out


def _box(mobs) -> tuple[float, float, float, float]:
    pts = np.vstack([m.points for m in mobs])
    return float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())


def _text_words(tex: str) -> int:
    return sum(len(x.split()) for x in re.findall(r"\\text\{([^{}]*)\}", tex))


def _math_symbols(tex: str, text_mode: bool = False) -> int:
    """How many maths symbols a formula shows, leaving out its words (\\text{...}, or everything outside $...$)."""
    if text_mode:
        tex = " ".join(re.findall(r"(?<!\\)\$(.*?)(?<!\\)\$", tex))
    tex = re.sub(r"\\(?:text|mathrm|textbf|textit|operatorname)\s*\{[^{}]*\}", "", tex)
    return len(tex_to_unicode(tex).replace(" ", ""))


def _layout_items(mobs) -> list[dict]:
    """Every readable piece of text on screen: its box, words and letter size. Text in a picture tucked into a
    corner (LessonScene.tuck) is marked "tucked": a small copy kept in view, not text to read."""
    leaves, parts, seen = [], {}, set()
    small: set[int] = set()

    def walk(m):
        if id(m) in seen or getattr(m, "_vtma_echo", False):  # (Network._echo: drawn over the value it repeats)
            return
        seen.add(id(m))
        if getattr(m, "_vtma_tucked", None) is not None:
            small.update(id(f) for f in m.get_family())
        if isinstance(m, (_RealText, MarkupText)):
            s = re.sub(r"<[^>]+>", "", str(getattr(m, "original_text", None) or getattr(m, "text", "")))
            leaves.append((m, s, float(m.font_size) * TEXT_TO_TEX, float(m.font_size), len(s.split()), 0))
        elif isinstance(m, DecimalNumber):
            try:
                s = f"{float(m.number) + 0.0:.{int(m.num_decimal_places)}f}".replace("-0", "0", 1) \
                    if abs(float(m.number)) < 0.5 else f"{float(m.number):.{int(m.num_decimal_places)}f}"
            except Exception:
                s = str(getattr(m, "number", ""))
            leaves.append((m, s, float(m.font_size), float(m.font_size), 0, 0))
        elif isinstance(m, (CMMath, _SSMT)):
            tex, text_mode = str(getattr(m, "tex_string", "")), isinstance(m, _RealTex)
            own = [p for p in m.submobjects if isinstance(p, MathTexPart)]
            if own and not getattr(m, "_vtma_whole", False):  # the parts still drawn, as they read now
                sep = "" if tex and " ".join(getattr(m, "tex_strings", []) or []) != tex else " "
                tex = sep.join(str(getattr(p, "tex_string", "")) for p in own if len(p.get_all_points()))
            words = len(re.sub(r"(?<!\\)\$.*?(?<!\\)\$", " ", tex).split()) if text_mode else _text_words(tex)
            leaves.append((m, tex_to_unicode(tex), float(m.font_size), float(m.font_size), words,
                           _math_symbols(tex, text_mode)))
        elif isinstance(m, MathTexPart):
            owner = getattr(m, "_vtma_eqgroup", m)
            parts.setdefault(id(owner), (owner, []))[1].append(m)
        else:
            for sm in m.submobjects:
                walk(sm)
    for m in mobs:
        walk(m)
    inside = {id(f) for leaf in leaves for f in leaf[0].get_family()}
    for _owner, group in parts.values():
        # In the equation's own order: a part animated in on its own (ReplacementTransform(x.copy(), eq[3])) is also
        # on the scene by itself and can be met first, which would read "= -0.8 ( )" for "= (-0.8)".
        group = sorted((p for p in group if id(p) not in inside), key=lambda p: getattr(p, "_vtma_index", 0))
        sizes = [p._vtma_fs * p.height / p._vtma_h0 for p in group if getattr(p, "_vtma_h0", 0) > 1e-6]
        if group:
            tex = " ".join(str(getattr(p, "tex_string", "")) for p in group)
            size = min(sizes) if sizes else None
            leaves.append((VGroup(*group), tex_to_unicode(tex), size, size, _text_words(tex), _math_symbols(tex)))
    items = []
    for mob, desc, size, shown, words, symbols in leaves:
        if not desc.strip() or not len(mob.get_all_points()) or _opacity(mob) < 0.2:
            continue
        glyphs = mob.family_members_with_points()
        x0, y0, x1, y1 = _box(glyphs)
        if x1 - x0 < 1e-3 and y1 - y0 < 1e-3:
            continue
        items.append({"desc": desc.strip(), "box": (x0, y0, x1, y1), "size": size, "shown": shown, "mob": mob,
                      "words": words, "symbols": symbols, "glyphs": [_box([g]) for g in glyphs[:300]],
                      "tucked": id(mob) in small or any(id(g) in small for g in glyphs[:1])})
    return items


def _q(s: str) -> str:
    return json.dumps(s if len(s) <= 40 else s[:40] + "…", ensure_ascii=False)


_AREA_SHAPES = (Polygram, Circle, Ellipse, Annulus, Sector, Arc, ParametricFunction, NumberLine, CoordinateSystem)
_NOT_PICTURE = (SurroundingRectangle, BackgroundRectangle, Dot, Line, Brace, Cross)


def _picture_extent(mobs) -> float | None:
    """How much of the frame the drawings span together (0..1, the larger of height and width shares).
    Students, speech bubbles, frames around text, arrows, dots and full-frame layers do not count."""
    boxes = []

    def walk(m):
        if isinstance(m, (Student, ImageMobject)) or getattr(m, "_vtma_bubble", False) \
                or getattr(m, "_vtma_tucked", None) is not None:  # a tucked picture is a small copy on purpose
            return
        if isinstance(m, (_RealText, MarkupText, DecimalNumber, CMMath, _SSMT, MathTexPart)):
            return
        if isinstance(m, _NOT_PICTURE) and not isinstance(m, NumberLine):
            return
        if isinstance(m, _AREA_SHAPES) and len(m.get_all_points()) and _opacity(m) >= 0.2:
            x0, y0, x1, y1 = _box(m.family_members_with_points())
            if x1 - x0 < FW * 0.95 or y1 - y0 < FH * 0.95:  # not a full-frame layer
                boxes.append((x0, y0, x1, y1))
            return
        for sm in m.submobjects:
            walk(sm)
    for m in mobs:
        walk(m)
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    return max((x1 - x0) / FW, (y1 - y0) / FH)


def _ikey(kind: str, subject: str) -> tuple[str, str]:
    """A problem's identity across two measurements (a bubble's map letter can change between them)."""
    if kind == "shapeoff":  # "rectangle 4.2,-6.0": the same bar stays the same problem when it moves a little
        return (kind, subject.rsplit(" ", 1)[0])
    return (kind, "" if kind in ("bubble", "onstudent") else subject)


_STROKED = (Line, Arc, Polygram, Circle, Ellipse, ParametricFunction)


def _outline(m) -> np.ndarray:
    """Points every ~0.05 units along a shape's drawn path."""
    pts = []
    for a, b, c, d in m.get_cubic_bezier_tuples():
        n = int(min(200, max(6, np.linalg.norm(d - a) / 0.05)))
        t = np.linspace(0, 1, n)[:, None]
        pts.append((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t ** 2 * c + t ** 3 * d)
    return np.vstack(pts) if pts else np.zeros((0, 3))


def _strokes(mobs) -> list[np.ndarray]:
    """Points along every visible line, arrow and outline (axes, number lines, crosses, characters and bubbles left out)."""
    out = []

    def visible_stroke(m) -> bool:
        if m.get_stroke_width() <= 0:
            return False
        op = m.get_stroke_opacities()
        return bool(len(op)) and float(np.max(op)) >= 0.2

    def walk(m):
        if isinstance(m, (Student, ImageMobject, NumberLine, CoordinateSystem, Cross)) or getattr(m, "_vtma_bubble", False) \
                or getattr(m, "_vtma_backdrop", False):
            return
        if isinstance(m, (_RealText, MarkupText, DecimalNumber, CMMath, _SSMT, MathTexPart)):
            return
        if isinstance(m, _STROKED) and len(m.points):
            if visible_stroke(m):
                out.append(_outline(m))
            for tip in m.submobjects:  # an arrowhead
                if len(tip.get_all_points()) and _opacity(tip) >= 0.2:
                    out.append(np.array(tip.get_all_points()))
            return
        for sm in m.submobjects:
            walk(sm)
    for m in mobs:
        walk(m)
    return [p for p in out if len(p)]


def _glyphs_collide(g1, g2) -> bool:
    """Do letters of two different texts touch? Their boxes are tight around each letter, so even a small contact
    shows: two labels touching read as one smudge."""
    a, b = np.array(g1, dtype=float).reshape(-1, 4), np.array(g2, dtype=float).reshape(-1, 4)
    ix = np.minimum(a[:, None, 2], b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0])
    iy = np.minimum(a[:, None, 3], b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1])
    return bool(((ix > 0.01) & (iy > 0.01)).any())


def _covers(mobs, items) -> list[tuple[str, str, dict]]:
    """Text hidden behind an opaque shape drawn after it (a speech bubble, a student, a filled box)."""
    order: dict[int, int] = {}
    for m in mobs:
        for sm in m.get_family():
            order.setdefault(id(sm), len(order))
    text_parts = {id(f) for it in items for f in it["mob"].get_family()}
    shapes = []
    for m in mobs:
        what = "a speech bubble" if getattr(m, "_vtma_bubble", False) else "a student" if isinstance(m, Student) else None
        for sm in m.family_members_with_points():
            if id(sm) in text_parts or not isinstance(sm, VMobject) or getattr(sm, "_vtma_backdrop", False):
                continue
            fo = sm.get_fill_opacities()
            if len(fo) and float(np.min(fo)) >= 0.5:  # a bar at 80% hides the digits under it as well as a solid one
                b = _box([sm])
                if (b[2] - b[0]) * (b[3] - b[1]) >= 0.05:
                    shapes.append((order.get(id(sm), 0), b, what or f"a filled {_kind(sm)}"))
    out = []
    for it in items:
        mine = min((order.get(id(f), 0) for f in it["mob"].get_family()), default=0)
        g = np.array(it["glyphs"], dtype=float).reshape(-1, 4)
        area = np.maximum((g[:, 2] - g[:, 0]) * (g[:, 3] - g[:, 1]), 1e-4)
        for o, b, what in shapes:
            if o <= mine:
                continue
            ix = np.clip(np.minimum(g[:, 2], b[2]) - np.maximum(g[:, 0], b[0]), 0, None)
            iy = np.clip(np.minimum(g[:, 3], b[3]) - np.maximum(g[:, 1], b[1]), 0, None)
            if (ix * iy > 0.25 * area).any():  # a letter at least a quarter covered
                out.append(("hidden", it["desc"], {"desc": it["desc"], "by": what, "shown": it["shown"]}))
                break
    return out


def _tight(mobs, items, skip: set) -> list[tuple[str, str, dict]]:
    """Text set inside a shape (a label in a node, a number in a box) whose outline touches its letters: the label is
    bigger than its shape, so the outline cuts the first and last letters."""
    shapes = []

    def walk(m):
        if isinstance(m, (Student, ImageMobject, NumberLine, CoordinateSystem, Cross, Line)) or getattr(m, "_vtma_bubble", False):
            return
        if isinstance(m, _TEXTISH):
            return
        if isinstance(m, (Circle, Ellipse, Polygram)) and len(m.points):
            op = m.get_stroke_opacities()
            if m.get_stroke_width() > 0 and len(op) and float(np.max(op)) >= 0.2:
                shapes.append((m, _box([m]), _outline(m)))
            return
        for sm in m.submobjects:
            walk(sm)
    for m in mobs:
        walk(m)
    out = []
    for it in items:
        if it["desc"] in skip:
            continue
        g = np.array(it["glyphs"], dtype=float).reshape(-1, 4)
        x0, y0, x1, y1 = it["box"]
        tarea = max((x1 - x0) * (y1 - y0), 1e-6)
        for m, b, pts in shapes:
            ix, iy = min(x1, b[2]) - max(x0, b[0]), min(y1, b[3]) - max(y0, b[1])
            if ix <= 0 or iy <= 0 or ix * iy < 0.5 * tarea or not len(pts):
                continue  # the text is not inside this shape
            pad = 0.05  # half the outline's own width and a hair
            hit = ((pts[:, None, 0] > g[None, :, 0] - pad) & (pts[:, None, 0] < g[None, :, 2] + pad) &
                   (pts[:, None, 1] > g[None, :, 1] - pad) & (pts[:, None, 1] < g[None, :, 3] + pad))
            if hit.any():
                out.append(("tight", it["desc"], {"desc": it["desc"], "shape": _kind(m)}))
                break
    return out


def _inside(poly: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Which points lie inside a closed outline (ray casting)."""
    x, y = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    px, py = pts[:, 0][:, None], pts[:, 1][:, None]
    crosses = ((y > py) != (y2 > py)) & (px < (x2 - x) * (py - y) / np.where(y2 == y, 1e-12, y2 - y) + x)
    return crosses.sum(axis=1) % 2 == 1


def _on_shapes(mobs, items, skip: set) -> list[tuple[str, str, dict]]:
    """Text running into a filled shape it is not set inside (a bar drawn over the end of an equation, a label pushed
    half onto a coloured block): the fill smears the letters even when it is see-through."""
    text_parts = {id(f) for it in items for f in it["mob"].get_family()}
    shapes = []

    def walk(m):
        if isinstance(m, (Student, ImageMobject, NumberLine, CoordinateSystem, Cross, Line, BackgroundRectangle,
                          SurroundingRectangle)) or getattr(m, "_vtma_bubble", False) or getattr(m, "_vtma_backdrop", False):
            return
        if isinstance(m, _TEXTISH) or id(m) in text_parts:
            return
        if isinstance(m, (Circle, Ellipse, Polygram)) and len(m.points):
            fo = m.get_fill_opacities()
            b = _box([m])
            if len(fo) and float(np.max(fo)) >= 0.2 and (b[2] - b[0]) * (b[3] - b[1]) >= 0.05 \
                    and (b[2] - b[0] < FW * 0.95 or b[3] - b[1] < FH * 0.95):
                shapes.append((m, b, _outline(m)))
            return
        for sm in m.submobjects:
            walk(sm)
    for m in mobs:
        walk(m)
    out = []
    grid = np.array([(u, v) for u in (0.25, 0.5, 0.75) for v in (0.25, 0.5, 0.75)])
    for it in items:
        if it["desc"] in skip:
            continue
        x0, y0, x1, y1 = it["box"]
        tarea = max((x1 - x0) * (y1 - y0), 1e-6)
        g = np.array(it["glyphs"], dtype=float).reshape(-1, 4)
        for m, b, poly in shapes:
            ix, iy = min(x1, b[2]) - max(x0, b[0]), min(y1, b[3]) - max(y0, b[1])
            if ix <= 0 or iy <= 0 or ix * iy >= 0.5 * tarea or len(poly) < 3:
                continue  # apart, or the text is set inside this shape (a value in a node: see _tight)
            pts = np.vstack([np.column_stack([gx0 + grid[:, 0] * (gx1 - gx0), gy0 + grid[:, 1] * (gy1 - gy0)])
                             for gx0, gy0, gx1, gy1 in g])
            inside = _inside(poly, pts).reshape(len(g), len(grid))
            if (inside.mean(axis=1) >= 0.3).any():  # some letter is at least a third on the shape
                out.append(("onshape", it["desc"], {"desc": it["desc"], "shape": _kind(m)}))
                break
    return out


_JOIN_LEFT = tuple("=×·+−-(/:,<>≈≤≥")
_JOIN_RIGHT = tuple("=×·+)/:,<>≈≤≥")


def _run_on(items) -> list[tuple[str, str, dict]]:
    """Separate labels with numbers or formulas set side by side on one row with almost no room between them: the eye
    reads them as one expression ("h = 1.0", "-0.8" and "y = 0.2" become "h = 1.0 -0.8 y = 0.2"). Pieces that
    continue each other ("dL/dy" then "= -0.8") are left alone, and so are pieces that touch (an overlap)."""
    def mathy(d):
        return any(ch.isdigit() for ch in d) or "=" in d
    rows = sorted((it for it in items if mathy(it["desc"])), key=lambda it: it["box"][0])
    links: dict[int, int] = {}
    for i, a in enumerate(rows):
        for j in range(i + 1, len(rows)):
            b = rows[j]
            (_, ay0, ax1, ay1), (bx0, by0, _, by1) = a["box"], b["box"]
            gap = bx0 - ax1
            if gap > 0.2:
                continue
            if gap <= 0 or a["desc"] == b["desc"]:
                continue  # touching is an overlap (measured on its own); a copy mid-transform
            if min(ay1, by1) - max(ay0, by0) < 0.5 * min(ay1 - ay0, by1 - by0):
                continue  # not on the same row
            if a["desc"].rstrip().endswith(_JOIN_LEFT) or b["desc"].lstrip().startswith(_JOIN_RIGHT):
                continue  # one expression set in pieces
            if i not in links:
                links[i] = j
    out, done = [], set()
    for i in sorted(links):
        if i in done:
            continue
        chain = [i]
        while chain[-1] in links:
            chain.append(links[chain[-1]])
        done.update(chain)
        names = [rows[k]["desc"] for k in chain]
        out.append(("runon", " ".join(names), {"names": names}))
    return out


def _too_close(items) -> list[tuple[str, str, dict]]:
    """Separate labels whose letters come within a hair of each other without touching (one just under another,
    or side by side): they read as one block. Touching letters are an overlap, measured on their own."""
    out = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a["desc"] == b["desc"]:
                continue
            A, B = a["box"], b["box"]
            if max(A[0] - B[2], B[0] - A[2], A[1] - B[3], B[1] - A[3]) > CLOSE:
                continue  # clearly apart
            if min(A[3], B[3]) - max(A[1], B[1]) >= 0.5 * min(A[3] - A[1], B[3] - B[1]):  # on one row
                left, right = (a, b) if A[0] <= B[0] else (b, a)
                if left["desc"].rstrip().endswith(_JOIN_LEFT) or right["desc"].lstrip().startswith(_JOIN_RIGHT):
                    continue  # one expression set in pieces ("dL/dy" then "= -0.8")
            ga = np.array(a["glyphs"], dtype=float).reshape(-1, 4)
            gb = np.array(b["glyphs"], dtype=float).reshape(-1, 4)
            dx = np.maximum(ga[:, None, 0] - gb[None, :, 2], gb[None, :, 0] - ga[:, None, 2])
            dy = np.maximum(ga[:, None, 1] - gb[None, :, 3], gb[None, :, 1] - ga[:, None, 3])
            touching = ((dx < -0.01) & (dy < -0.01)).any()  # letters over each other: an overlap, reported apart
            if not touching and (np.maximum(dx, dy) < CLOSE).any():  # within a hair, or just touching
                out.append(("close", "|".join(sorted((a["desc"], b["desc"]))), {"a": a["desc"], "b": b["desc"]}))
    return out


MOVE_GAP = 0.25  # room a suggested move leaves around the moved text
MOVE_REACH = 2.0  # farther than this from where it belongs, a label is no longer beside its object
NO_ROOM = ("there is no free spot within 2 units of it: make room by fading out what the narration is done with, "
           "or set the new text smaller beside what it belongs to")


def _filled_boxes(mobs) -> list[tuple[float, float, float, float]]:
    """Boxes of the filled shapes on screen (dots, arrowheads, bars, filled circles), backdrops left out."""
    out = []

    def walk(m):
        if isinstance(m, (Student, ImageMobject, _RealText, MarkupText, DecimalNumber, CMMath, _SSMT, MathTexPart)) \
                or getattr(m, "_vtma_bubble", False):
            return
        if isinstance(m, VMobject) and len(m.points):
            fill = m.get_fill_opacities()
            if len(fill) and float(np.max(fill)) >= 0.2:
                x0, x1, y0, y1 = m.get_left()[0], m.get_right()[0], m.get_bottom()[1], m.get_top()[1]
                if not (x1 - x0 >= 0.9 * FW and y1 - y0 >= 0.9 * FH):
                    out.append((float(x0), float(y0), float(x1), float(y1)))
        for sm in m.submobjects:
            walk(sm)
    for m in mobs:
        walk(m)
    return out


def _clear_move(it, items, pts, extra=()):
    """The shortest straight move (right, left, down or up) that puts the text ``it`` where no other text, line or
    outline is, inside the content area. The boxes are in the screen report, but a smaller model rarely works out the
    room from them and nudges the text by a hair; a measured move it can copy fixes the collision in one try."""
    x0, y0, x1, y1 = it["box"]
    ob = np.array([o["box"] for o in items if o is not it and o["desc"] != it["desc"]] + list(extra),
                  dtype=float).reshape(-1, 4)
    g = MOVE_GAP

    def free(a0, b0, a1, b1):
        if a0 < -FW / 2 + 0.5 or a1 > FW / 2 - 0.5 or b0 < SAFE_BOTTOM or b1 > FH / 2 - 0.4:
            return False
        if ((ob[:, 0] < a1 + g) & (ob[:, 2] > a0 - g) & (ob[:, 1] < b1 + g) & (ob[:, 3] > b0 - g)).any():
            return False
        return pts is None or not ((pts[:, 0] > a0 - 0.12) & (pts[:, 0] < a1 + 0.12)
                                   & (pts[:, 1] > b0 - 0.12) & (pts[:, 1] < b1 + 0.12)).any()
    for d in np.arange(0.1, MOVE_REACH + 0.05, 0.1):
        for name, dx, dy in (("right", 1, 0), ("left", -1, 0), ("down", 0, -1), ("up", 0, 1)):
            box = (x0 + dx * d, y0 + dy * d, x1 + dx * d, y1 + dy * d)
            if free(*box):
                return name, float(d), box
    # Nothing free beside it: the nearest place on the whole board where it fits.
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    grid = [(gx, gy) for gx in np.arange(-6.4, 6.45, 0.4) for gy in np.arange(SAFE_BOTTOM + 0.3, 3.45, 0.4)]
    for gx, gy in sorted(grid, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2):
        dx, dy = gx - cx, gy - cy
        box = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        if free(*box):
            return "far", float(np.hypot(dx, dy)), box
    return None


def _move_text(desc, name, d, box) -> str:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    if name == "far":
        return (f"nothing is free right beside it; the nearest free place where it fits is {d:.1f} away: move "
                f"{_q(desc)} to centre ({cx:.1f}, {cy:.1f}) (.move_to([{cx:.1f}, {cy:.1f}, 0])), together with what "
                "belongs to it, or make room by fading out what the narration is done with")
    return (f"the nearest free spot is {d:.1f} {name}: move {_q(desc)} to centre ({cx:.1f}, {cy:.1f}), "
            f"e.g. .shift({name.upper()} * {d:.1f})")


def _add_moves(out, items, strokes, mobs=()) -> None:
    """Give each text collision a measured move that clears it (the newer of two colliding texts is the one moved)."""
    pts = np.vstack(strokes) if strokes else None
    first = {}
    for i, it in enumerate(items):
        first.setdefault(it["desc"], (i, it))
    fills = None
    owned = {id(f) for m in mobs if isinstance(m, _PICTURES) for f in m.get_family() if f is not m}

    work = {id(f) for m in mobs if getattr(m, "_vtma_work", False) for f in m.get_family()}

    def own(it):  # a picture's own text (a node's value, a weight): the picture places it, the model must not
        return it is not None and id(it.get("mob")) in owned

    def step(it):  # a step of the working column: the column keeps it in its row, so moving it changes nothing
        return it is not None and id(it.get("mob")) in work
    for n, (kind, subject, det) in enumerate(out):
        extra = ()
        if kind in ("overlap", "close"):
            pair = [first.get(det["a"]), first.get(det["b"])]
            if None in pair:
                continue
            free = [p for p in pair if not own(p[1]) and not step(p[1])]
            if not free:
                continue
            target = max(free, key=lambda p: p[0])[1]
            if len(free) < len(pair) and any(step(p[1]) for p in pair):
                mv = _clear_move(target, items, pts)
                text = _move_text(target["desc"], *mv) if mv else NO_ROOM
                out[n] = (kind, subject, {**det, "move": "the working step stays in its row, so "
                                          f"{_q(target['desc'])} makes way: {text}, or fade it out if the "
                                          "narration is done with it"})
                continue
        elif kind in ("crossed", "off", "edge", "caption") and "box" in det:
            if own(first.get(det.get("desc"), (0, None))[1]):
                continue
            target = det
        elif kind in ("hidden", "onshape") and det.get("desc") in first:
            target = first[det["desc"]][1]
            if fills is None:
                fills = _filled_boxes(mobs)
            x0, y0, x1, y1 = target["box"]  # clear of every filled shape except one the text sits wholly inside
            extra = [b for b in fills if not (b[0] <= x0 and b[1] <= y0 and b[2] >= x1 and b[3] >= y1)]
        else:
            continue
        mv = _clear_move(target, items, pts, extra)
        out[n] = (kind, subject, {**det, "move": _move_text(target["desc"], *mv) if mv else NO_ROOM})


def _shapes_off(mobs) -> list[tuple[str, str, dict]]:
    """Drawn shapes (bars, boxes, lines, curves) reaching past the frame: a bar scaled to its value can run far off
    the screen while every label stays inside. A full-screen backdrop or dimming overlay is meant to fill it."""
    out, seen = [], set()

    def walk(m):
        if isinstance(m, (Student, ImageMobject, NumberPlane)) or getattr(m, "_vtma_bubble", False):
            return
        if isinstance(m, (_RealText, MarkupText, DecimalNumber, CMMath, _SSMT, MathTexPart)):
            return
        if len(getattr(m, "points", [])) and isinstance(m, VMobject):
            if _opacity(m) < 0.2:
                return
            x0, x1, y0, y1 = m.get_left()[0], m.get_right()[0], m.get_bottom()[1], m.get_top()[1]
            if x1 - x0 >= 0.95 * FW and y1 - y0 >= 0.95 * FH:
                return  # a backdrop
            if x0 < -FW / 2 - 0.05 or x1 > FW / 2 + 0.05 or y0 < -FH / 2 - 0.05 or y1 > FH / 2 + 0.05:
                key = (type(m).__name__, round(x0, 1), round(y0, 1))
                if key not in seen:
                    seen.add(key)
                    kind = re.sub(r"(?<!^)(?=[A-Z])", " ", type(m).__name__).lower()
                    out.append(("shapeoff", f"{kind} {x0:.1f},{y0:.1f}",
                                {"shape": kind, "box": (float(x0), float(y0), float(x1), float(y1))}))
            return
        for sm in m.submobjects:
            walk(sm)
    for m in mobs:
        walk(m)
    return out[:3]


def frame_issues(mobs) -> list[tuple[str, str, dict]]:
    """Readability problems a viewer would notice in this frame: (kind, subject, details)."""
    items, out = [it for it in _layout_items(mobs) if not it["tucked"]], []
    strokes = _strokes(mobs)
    if strokes:
        pts = np.vstack(strokes)
        for it in items:
            # A stroke through the inner part of any letter: grazing a letter's edge, or passing between letters
            # (a box around part of an equation), is fine.
            for x0, y0, x1, y1 in it["glyphs"]:
                dx, dy = (x1 - x0) * 0.15, (y1 - y0) * 0.15
                if ((pts[:, 0] > x0 + dx) & (pts[:, 0] < x1 - dx) & (pts[:, 1] > y0 + dy) & (pts[:, 1] < y1 - dy)).any():
                    out.append(("crossed", it["desc"], it))
                    break
    try:
        out += _tight(mobs, items, {d for k, d, _ in out if k == "crossed"})
    except Exception:  # the check is advice
        pass
    extent = _picture_extent(mobs)
    if extent is not None and extent < SMALL_PICTURE:
        out.append(("picture", "", {"share": extent}))
    try:
        out += _stacked_pictures(mobs)
    except Exception:  # the check is advice
        pass

    def area(b):
        return max(b[2] - b[0], 1e-6) * max(b[3] - b[1], 1e-6)
    for i, p in enumerate(items):
        for o in items[i + 1:]:
            a, b = p["box"], o["box"]
            if p["desc"] == o["desc"] and abs(a[0] - b[0]) < 0.06 and abs(a[1] - b[1]) < 0.06:
                continue  # the same text twice in one place (a copy mid-transform)
            ix, iy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if ix > 0 and iy > 0 and _glyphs_collide(p["glyphs"], o["glyphs"]):
                out.append(("overlap", "|".join(sorted((p["desc"], o["desc"]))), {"a": p["desc"], "b": o["desc"]}))
    try:
        out += _run_on(items)
        runs = {d for k, _s, det in out if k == "runon" for d in det["names"]}
        out += [x for x in _too_close(items) if not (x[2]["a"] in runs and x[2]["b"] in runs)]
    except Exception:  # the check is advice
        pass
    words = sum({it["desc"]: it["words"] for it in items}.values())
    if words > 18:
        out.append(("words", "", {"n": words}))
    for it in items:
        size, x0, y0, x1, y1 = it["size"], *it["box"]
        if size is not None and size < TINY_SIZE - 0.5:
            out.append(("tiny", it["desc"], it))
        elif it["symbols"] >= 7 and size is not None and size < MAIN_EQ_SIZE - 0.5:
            out.append(("equation", it["desc"], it))
        if x0 < -FW / 2 - 0.02 or x1 > FW / 2 + 0.02 or y0 < -FH / 2 - 0.02 or y1 > FH / 2 + 0.02:
            out.append(("off", it["desc"], it))
        elif x0 < -FW / 2 + EDGE or x1 > FW / 2 - EDGE or y1 > FH / 2 - EDGE:
            out.append(("edge", it["desc"], it))
        elif y0 < SAFE_BOTTOM - 0.02 and x1 > -0.35 * FW and x0 < 0.35 * FW:
            out.append(("caption", it["desc"], it))
    try:
        out += _covers(mobs, items)
    except Exception:  # the check is advice
        pass
    try:
        out += _on_shapes(mobs, items, {d for k, d, _ in out if k in ("hidden", "crossed")})
    except Exception:  # the check is advice
        pass
    try:
        out += _shapes_off(mobs)
    except Exception:  # the check is advice
        pass
    try:
        _add_moves(out, items, strokes, mobs)
    except Exception:  # the advice is optional
        pass
    return out


def _then(d) -> str:
    return f"; {d['move']}" if d.get("move") else ""


def _stacked_pictures(mobs) -> list:
    """Two pictures (a Plot over a Network, two axes) drawn over each other: neither can be read. Text over text is
    checked letter by letter elsewhere; this is about whole drawings."""
    pics = [m for m in mobs if isinstance(m, (*_PICTURES, Axes)) and _opacity(m) >= 0.05
            and len(m.get_all_points())]
    out = []
    for i, a in enumerate(pics):
        for b in pics[i + 1:]:
            ba, bb = _mbox(a), _mbox(b)
            ix = min(ba[2], bb[2]) - max(ba[0], bb[0])
            iy = min(ba[3], bb[3]) - max(ba[1], bb[1])
            if ix <= 0 or iy <= 0:
                continue
            small = min((ba[2] - ba[0]) * (ba[3] - ba[1]), (bb[2] - bb[0]) * (bb[3] - bb[1]))
            if ix * iy > 0.2 * max(small, 1e-6):
                na, nb = type(a).__name__, type(b).__name__
                out.append(("stacked", f"{na}|{nb}", {"a": na, "b": nb, "share": ix * iy / max(small, 1e-6)}))
    return out


def describe_issues(found: dict) -> list[str]:
    """{(kind, subject): (time, details)} -> sentences like 'at 4.1s: "x = 3" overlaps "side length"'."""
    def listing(entries):
        names = [f"{_q(d['desc'])} (font size {d['shown']:.0f})" for _t, d in entries[:4]]
        return ", ".join(names) + (f" and {len(entries) - 4} more" if len(entries) > 4 else "")
    out = []
    groups: dict[str, list] = {}
    pairs = []
    for (kind, _subject), (t, d) in sorted(found.items(), key=lambda kv: kv[1][0]):
        if kind in ("tiny", "equation", "crossed", "tight", "onshape"):
            groups.setdefault(kind, []).append((t, d))
        elif kind == "overlap":
            pairs.append((t, d["a"], d["b"], d.get("move")))
        elif kind == "picture":
            out.append((t, f"the picture is small: the drawings span only {d['share'] * 100:.0f}% of the frame. Draw the main "
                           "picture about half to three quarters of the frame tall (shapes 4 to 6 units), with labels "
                           f"at font size {LABEL_SIZE} or more"))
        elif kind == "runon":
            names = ", ".join(_q(n) for n in d["names"][:-1]) + " and " + _q(d["names"][-1])
            out.append((t, f"{names} sit side by side with almost no room between them, so they read as one expression "
                           f"({_q(' '.join(d['names']))}): leave at least 0.4 between separate labels, or put the new one "
                           "on its own row beside what it belongs to"))
        elif kind == "words":
            out.append((t, f"{d['n']} words of text on screen at once: let the picture and the equations carry it, "
                           "with one or two short labels"))
        elif kind == "off":
            out.append((t, f"{_q(d['desc'])} runs off the frame" + _then(d)))
        elif kind == "edge":
            out.append((t, f"{_q(d['desc'])} touches the edge of the frame: keep text inside x -6.6..6.6 and below y 3.6"
                        + _then(d)))
        elif kind == "close":
            out.append((t, f"{_q(d['a'])} and {_q(d['b'])} almost touch (less than {CLOSE:.2f} apart), so they read as one "
                           "block: leave at least 0.2 between separate labels, using the free space" + _then(d)))
        elif kind == "shapeoff":
            x0, y0, x1, y1 = d["box"]
            out.append((t, f"a {d['shape']} runs off the frame (it spans x {x0:.1f}..{x1:.1f}, y {y0:.1f}..{y1:.1f}; the frame "
                           f"is x {-FW / 2:.1f}..{FW / 2:.1f}, y {-FH / 2:.0f}..{FH / 2:.0f}): scale it so it fits inside x -6.6..6.6, "
                           f"y {SAFE_BOTTOM:.1f}..3.6 (bars: scale them all by the same factor, so they still compare)"))
        elif kind == "caption":
            out.append((t, f"{_q(d['desc'])} sits in the caption strip at the bottom (keep text above y = {SAFE_BOTTOM:.1f})"
                        + _then(d)))
        elif kind == "hidden":
            out.append((t, f"{_q(d['desc'])} is hidden behind {d['by']} drawn on top of it" + _then(d)))
        elif kind == "full":
            out.append((t, f"the board is {d['share'] * 100:.0f}% covered: fade out what is no longer being discussed "
                           "before adding more"))
        elif kind == "stacked":
            a, b = (d["a"], d["b"]) if d["a"] != d["b"] else (d["a"], "other " + d["b"])
            out.append((t, f"a {a} and a {b} are drawn over each other ({min(d['share'], 1) * 100:.0f}% of the smaller "
                           "one), so neither can be read: make room first (self.keep_only(...) on what the narration "
                           "still needs), or let self.place put the new picture where the board is free (it shrinks it "
                           "to fit); never move it onto the other by hand"))
        elif kind == "bubble":
            out.append((t, f"the speech bubble {d['bubble']} covers part of {', '.join(d['under'][:5])}: put the student and "
                           "the bubble in free space, or move what is underneath"))
        elif kind == "onstudent":
            out.append((t, f"the speech bubble {d['bubble']} sits on top of the student {d['student']} and hides it: let "
                           "says() place the bubble beside the student (pick side=UL, UR, LEFT or RIGHT toward the free "
                           "space) and move the student and the bubble together, never the bubble alone"))
        elif kind == "crowded":
            out.append((t, f"the {d['zone']} of the board is crowded ({d['n']} objects: {', '.join(d['names'][:8])}): "
                           "spread them out over the free space (keep every value and label the viewer still needs), "
                           "or fade out the ones the narration is done with"))
    while pairs:  # many pieces colliding with one text are one problem
        counts: dict[str, int] = {}
        for _t, a, b, _m in pairs:
            counts[a] = counts.get(a, 0) + 1
            counts[b] = counts.get(b, 0) + 1
        hub = max(counts, key=lambda k: counts[k])
        if counts[hub] < 3:
            out += [(t, f"{_q(a)} overlaps {_q(b)}" + (f": {m}" if m else "")) for t, a, b, m in pairs]
            break
        mine = [x for x in pairs if hub in x[1:3]]
        others = [b if a == hub else a for _t, a, b, _m in mine]
        names = ", ".join(_q(o) for o in others[:4]) + (f" and {len(others) - 4} more" if len(others) > 4 else "")
        out.append((mine[0][0], f"{names} overlap {_q(hub)}"))
        pairs = [x for x in pairs if hub not in x[1:3]]
    tiny = groups.get("tiny", [])
    if tiny:
        worst = min(d["size"] for _t, d in tiny)
        out.append((tiny[0][0], listing(tiny) + (" are" if len(tiny) > 1 else " is") + " too small to read on a phone: "
                    f"make text at least {LABEL_SIZE / worst:.1f}x bigger, or show less so it fits"))
    crossed = groups.get("crossed", [])
    if crossed:
        names = ", ".join(_q(d["desc"]) for _t, d in crossed[:4]) + (f" and {len(crossed) - 4} more" if len(crossed) > 4 else "")
        moves = [d["move"] for _t, d in crossed[:3] if d.get("move")]
        out.append((crossed[0][0], f"a line, arrow or shape outline runs through {names}: put labels beside lines and "
                                   "fully inside or outside shapes (next_to with buff=0.2), and end arrows before the text"
                                   + (f" ({'; '.join(moves)})" if moves else "")))
    tight = groups.get("tight", [])
    if tight:
        names = ", ".join(f"{_q(d['desc'])} (in a {d['shape']})" for _t, d in tight[:4]) + (
            f" and {len(tight) - 4} more" if len(tight) > 4 else "")
        out.append((tight[0][0], f"{names} {'do' if len(tight) > 1 else 'does'} not fit inside the shape: its outline "
                                 f"touches the letters. Make the shape bigger (keep the text at font size {LABEL_SIZE} or "
                                 "more), leaving a gap of about 0.15 all round, or put the label beside the shape"))
    onshape = groups.get("onshape", [])
    if onshape:
        names = ", ".join(f"{_q(d['desc'])} (into a filled {d['shape']})" for _t, d in onshape[:4]) + (
            f" and {len(onshape) - 4} more" if len(onshape) > 4 else "")
        moves = [d["move"] for _t, d in onshape[:3] if d.get("move")]
        out.append((onshape[0][0], f"{names} {'run' if len(onshape) > 1 else 'runs'} into a coloured shape it is not "
                                   "part of: move the text or the shape so they are at least 0.2 apart"
                                   + (f" ({'; '.join(moves)})" if moves else "")))
    eqs = groups.get("equation", [])
    if eqs:
        out.append((eqs[0][0], ("the equations " if len(eqs) > 1 else "the equation ") + listing(eqs) +
                    (" are" if len(eqs) > 1 else " is") + " small next to the board: main equations read best at "
                    "font size 44-72, so show fewer at once and make them bigger"))
    return [f"at {t:.1f}s: {msg}" for t, msg in sorted(out, key=lambda x: x[0])][:12]


# --------------------------------------------------------------------------- the screen, described for the next step
# When a part is built one narration line at a time, the builder renders the code so far (probe mode) and gives the
# model a plain description of what is on screen: every object with its variable name, where it is, what each arrow
# connects, a map of the board, the free space and the problems measured while the line played.

PROBE: dict | None = _SPEC.get("probe") or None
SAFE = (-6.6, SAFE_BOTTOM, 6.6, 3.6)  # where content belongs: x0, y0, x1, y1
GRID_W, GRID_H = 56, 20  # map cells of about 0.25 x 0.4 units
_TEXTISH = (Text, MarkupText, DecimalNumber, CMMath, _SSMT, MathTexPart)
_COLOUR_NAMES = {**{v.lower(): k for k, v in ACCENTS.items()}, INK.lower(): "white"}


def _hex(c) -> str | None:
    try:
        return ManimColor(c).to_hex().lower()[:7]
    except Exception:
        return None


def _colour_name(mob) -> str:
    """The colour a viewer would call this object: a palette name, or a hex code."""
    for sm in mob.family_members_with_points():
        if not isinstance(sm, VMobject):
            return ""
        so, fo = sm.get_stroke_opacities(), sm.get_fill_opacities()
        stroke = sm.get_stroke_width() > 0 and len(so) and float(np.max(so)) > 0.1
        fill = len(fo) and float(np.max(fo)) > 0.1
        if stroke and not isinstance(mob, _TEXTISH):
            c = _hex(sm.get_stroke_color())
        elif fill:
            c = _hex(sm.get_fill_color())
        else:
            continue
        if not c:
            return ""
        if c in _COLOUR_NAMES:
            return _COLOUR_NAMES[c]
        rgb = np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)])
        dist, best = min((float(np.linalg.norm(rgb - np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]))), n)
                         for h, n in _COLOUR_NAMES.items())
        return best if dist < 60 else c
    return ""


def _has_tip(m) -> bool:
    return isinstance(m, (Arrow, Vector)) or (isinstance(m, TipableVMobject) and bool(m.has_tip()))


def _kind(m) -> str:
    if getattr(m, "_vtma_tucked", None) is not None:
        return "picture tucked in a corner (a small copy kept in view; self.untuck brings it back)"
    if getattr(m, "_vtma_tuck_frame", None) is not None:
        return "frame of the tucked picture"
    if isinstance(m, Student):
        return f"student ({getattr(m, 'mood', '')})"
    if getattr(m, "_vtma_bubble", False):
        return "speech bubble"
    if isinstance(m, (_RealText, MarkupText, _RealTex, CMTex)):
        return "text"
    if isinstance(m, DecimalNumber):
        return "number"
    if isinstance(m, (CMMath, _SSMT, MathTexPart)):
        return "equation"
    if isinstance(m, DoubleArrow):
        return "double arrow"
    if _has_tip(m):
        return "curved arrow" if isinstance(m, Arc) else "arrow"
    if isinstance(m, DashedLine):
        return "dashed line"
    if isinstance(m, Line):
        return "line"
    if isinstance(m, NumberPlane):
        return "grid"
    if isinstance(m, CoordinateSystem):
        return "axes"
    if isinstance(m, NumberLine):
        return "number line"
    if isinstance(m, Brace):
        return "brace"
    if isinstance(m, SurroundingRectangle):
        return "highlight box"
    if isinstance(m, Dot):
        return "dot"
    if isinstance(m, ParametricFunction):
        return "curve"
    if type(m) in (VGroup, Group, VDict):
        return f"group of {len(m.submobjects)}"
    return type(m).__name__.lower()


def _axis_number_owners(mobs) -> dict:
    """id of every piece of an axis's or number line's numbers -> that number line."""
    out = {}
    seen = set()
    for m in mobs:
        for f in m.get_family():
            if id(f) in seen:
                continue
            seen.add(id(f))
            nums = getattr(f, "numbers", None) if isinstance(f, NumberLine) else None
            if isinstance(nums, Mobject):
                for g in nums.get_family():
                    out[id(g)] = f
    return out


def _numbered(descs) -> str:
    """'(a number line numbered 0 to 10)' for the numbers along an axis."""
    vals = []
    for d in descs:
        try:
            vals.append(float(str(d).replace("\u2212", "-")))
        except ValueError:
            continue
    if not vals:
        return "(a number line)"
    return f"(a number line numbered {_fmt(min(vals))} to {_fmt(max(vals))})"


def _slanted(m) -> bool:
    """A line, arrow or curve that runs on a slant: its bounding box is mostly empty, so "beside it" means beside
    the line itself."""
    if not isinstance(m, VMobject) or isinstance(m, _TEXTISH):
        return False
    fam = m.family_members_with_points()
    if not fam or any(_own_fill(f) and f.width * f.height > 0.04 for f in fam):  # an arrow tip may be filled
        return False
    x0, y0, x1, y1 = _mbox(m)
    return x1 - x0 > 0.6 and y1 - y0 > 0.6


def _own_fill(m) -> bool:
    fo = m.get_fill_opacities() if isinstance(m, VMobject) else []
    return bool(len(fo)) and float(np.max(fo)) >= 0.1


def _content(m) -> list[tuple[tuple, bool]]:
    """Small boxes that together stand for what an object shows: (box, is_text). Text by its letters, filled shapes
    by their extent, lines and outlines by points along them."""
    out: list[tuple[tuple, bool]] = []

    def walk(x):
        if not len(x.get_all_points()) or _opacity(x) < 0.05:
            return
        if isinstance(x, _TEXTISH):
            out.extend((_box([g]), True) for g in x.family_members_with_points()[:300])
            return
        if isinstance(x, (CoordinateSystem, NumberLine, Student, ImageMobject)) or getattr(x, "_vtma_bubble", False):
            out.append((_box(x.family_members_with_points()), False))
            for t in _layout_items([x]):
                out.extend((g, True) for g in t["glyphs"])
            return
        if isinstance(x, VMobject) and len(x.points):
            if _own_fill(x):
                out.append((_box([x]), False))
            elif x.get_stroke_width() > 0:
                pts = _outline(x)
                for px, py, *_ in pts[:: max(1, len(pts) // 150)]:
                    out.append(((float(px) - 0.04, float(py) - 0.04, float(px) + 0.04, float(py) + 0.04), False))
        for k in x.submobjects:
            walk(k)
    walk(m)
    return out


def _dist_to_box(p, b) -> float:
    return float(math.hypot(max(b[0] - p[0], 0.0, p[0] - b[2]), max(b[1] - p[1], 0.0, p[1] - b[3])))


def _xy(v) -> str:
    return f"({v[0]:.1f}, {v[1]:.1f})"


class _Entry:
    """One thing on screen, as the builder describes it to the model."""

    def __init__(self, mob, name: str | None, parent: str | None, line: int):
        self.mob, self.name, self.parent, self.line = mob, name, parent, line
        self.kind = _kind(mob)
        self.items = _layout_items([mob])
        self.parts = _content(mob)
        pts = mob.family_members_with_points()
        self.box = _box(pts) if pts else (0.0, 0.0, 0.0, 0.0)
        self.textual = isinstance(mob, _TEXTISH)
        self.connector = isinstance(mob, Line) or _has_tip(mob)
        self.code = "?"

    def tag(self) -> str:
        return f"{self.code} `{self.name}`" if self.name else self.code

    def dist(self, p) -> float:
        return min((_dist_to_box(p, b) for b, _t in self.parts), default=1e9)

    def _end(self, p, others: list["_Entry"]) -> str:
        found = sorted(((o.dist(p), i) for i, o in enumerate(others) if o is not self and o.parts), key=lambda x: x[0])
        if not found:
            return "in empty space"
        d, i = found[0]
        o = others[i]
        what = o.tag() + (f" {json.dumps(o.items[0]['desc'][:24], ensure_ascii=False)}" if o.items else f" ({o.kind})")
        if d <= 0.02:
            return f"on {what}"
        if d <= 0.5:
            return f"at {what}, {d:.1f} away"
        return f"in empty space (nearest is {what}, {d:.1f} away)"

    def describe(self, others: list["_Entry"]) -> str:
        head = f"{self.code} " + (f"`{self.name}`" if self.name else "(no variable)") + f" {self.kind}"
        bits = []
        texts = [it["desc"] for it in self.items]
        if self.textual and texts:
            size = self.items[0]["shown"]
            bits.append(json.dumps(" ".join(texts)[:70], ensure_ascii=False) + (f" size {size:.0f}" if size else ""))
        elif texts:
            ticks = _axis_number_owners([self.mob])
            nums = [it["desc"] for it in self.items if id(it["mob"]) in ticks]
            words = [it["desc"] for it in self.items if id(it["mob"]) not in ticks]
            shown = [json.dumps(t[:30], ensure_ascii=False) for t in words[:5]]
            if nums:
                shown.append(_numbered(nums)[1:-1])
            bits.append("showing " + ", ".join(shown) + (f" and {len(words) - 5} more" if len(words) > 5 else ""))
        colour = _colour_name(self.mob)
        if colour:
            bits.append(colour + (" filled" if not (self.textual or self.connector) and any(_own_fill(x) for x in self.mob.family_members_with_points()) else ""))
        op = _opacity(self.mob)
        if op < 0.9:
            bits.append(f"dimmed to {op * 100:.0f}%")
        if self.connector:
            a, b = np.array(self.mob.get_start()), np.array(self.mob.get_end())
            end = "tip" if _has_tip(self.mob) else "other end"
            bits.append(f"from {_xy(a)} to {_xy(b)}; start {self._end(a, others)}; {end} {self._end(b, others)}")
        else:
            x0, y0, x1, y1 = self.box
            bits.append(f"x {x0:.1f}..{x1:.1f}, y {y0:.1f}..{y1:.1f}")
        if self.parent:
            bits.append(f"part of `{self.parent}`")
        bits.append(f"since line {self.line}")
        return head + ": " + ", ".join(bits)


_SCENE_ATTRS = {"mobjects", "foreground_mobjects", "static_mobjects", "moving_mobjects", "animations", "camera",
                "renderer", "time_progression", "duration", "last_t", "updaters", "meshes", "widgets", "queue",
                "always_update_mobjects", "random_seed", "camera_target", "point_lights", "ambient_light"}


def _name_map(names: dict, scene) -> tuple[dict[int, str], dict[int, Mobject]]:
    """id(mobject) -> the variable that holds it: lesson variables, items of lists, tuples and dicts, attributes the
    lesson set on self, and the parts of named groups (eq[2], row[0]). Also id -> the mobject itself."""
    out: dict[int, str] = {}
    objs: dict[int, Mobject] = {}
    own = getattr(scene, "_own_attrs", set())
    pairs = [(n, v) for n, v in names.items() if n != "self" and not n.startswith("_")]
    pairs += [(f"self.{k}", v) for k, v in vars(scene).items()
              if not k.startswith("_") and k not in _SCENE_ATTRS and k not in own]

    def add(x, n):
        if isinstance(x, Mobject) and id(x) not in out:
            out[id(x)] = n
            objs[id(x)] = x

    for n, v in pairs:
        add(v, n)
    for n, v in pairs:
        if isinstance(v, (list, tuple)):
            for i, x in enumerate(v[:60]):
                add(x, f"{n}[{i}]")
        elif isinstance(v, dict):
            for k, x in list(v.items())[:60]:
                add(x, f"{n}[{k!r}]")
    for n, v in pairs:  # parts of named groups, one level down
        if isinstance(v, Mobject) and type(v) in (VGroup, Group, VDict) and len(v.submobjects) <= 60:
            for i, x in enumerate(v.submobjects):
                add(x, f"{n}[{i}]")
    for n, v in pairs:  # a network's parts by the calls that reach them (it may be on screen only piece by piece)
        if isinstance(v, Network):
            for k, x in v.nodes.items():
                add(x, f'{n}.node("{k}")')
            for k, x in v.edges.items():
                add(x, f'{n}.edge("{k}")')
            for k, x in [*v.inner.items(), *v.weights.items()]:
                add(x, f'{n}.value("{k}")')
    return out, objs


def _regroup(mobs: list, names: dict[int, str], objs: dict[int, Mobject]) -> list:
    """Animating a group piece by piece (LaggedStart(*[FadeIn(m) for m in row])) puts its pieces on screen instead of
    the group. Show such pieces as the named group they belong to, where the first piece stands."""
    top = {id(m): i for i, m in enumerate(mobs)}
    groups = [g for gid, g in objs.items()
              if gid not in top and "[" not in names[gid] and type(g) in (VGroup, Group, VDict)
              and len(g.submobjects) >= 2 and all(id(k) in top for k in g.submobjects)]
    used: set[int] = set()
    first: dict[int, Mobject] = {}
    for g in sorted(groups, key=lambda x: -len(x.submobjects)):
        kids = {id(k) for k in g.submobjects}
        if kids & used:
            continue
        used |= kids
        first[min(top[k] for k in kids)] = g
    return [first[i] if i in first else m for i, m in enumerate(mobs) if i in first or id(m) not in used]


def _entries(mobs, names: dict[int, str], born: dict[int, int]) -> list[_Entry]:
    out: list[_Entry] = []

    def visible(m) -> bool:
        return bool(len(m.get_all_points())) and _opacity(m) >= 0.05

    def line_of(m) -> int:
        return born.get(id(m), born.get(id(m.submobjects[0]), 0) if m.submobjects else 0)

    def walk(m, parent):
        if not visible(m):
            return
        name = names.get(id(m))
        container = type(m) in (VGroup, Group, VDict) and not getattr(m, "_vtma_bubble", False) \
            and getattr(m, "_vtma_tucked", None) is None
        # parts with names of their own (not just eq[2] for a part of eq) are listed one by one
        named_kids = [k for k in m.submobjects if id(k) in names
                      and not (name and names[id(k)].startswith(name + "["))] if container else []
        if named_kids and len(m.submobjects) <= 16:  # a group of named things: list the things
            rest = [k for k in m.submobjects if id(k) not in names and visible(k)]
            for k in named_kids:
                walk(k, name or parent)
            if rest:
                out.append(_Entry(VGroup(*rest), None, name or parent, line_of(m)))
            return
        out.append(_Entry(m, name, parent, line_of(m)))

    for m in mobs:
        walk(m, None)
    letters = [chr(c) for c in range(65, 91)] + [chr(c) for c in range(97, 123)]
    for i, e in enumerate(out):
        e.code = letters[i] if i < len(letters) else "*"
    return out


def _safe_cells():
    cw, ch = FW / GRID_W, FH / GRID_H
    xs = -FW / 2 + (np.arange(GRID_W) + 0.5) * cw
    ys = FH / 2 - (np.arange(GRID_H) + 0.5) * ch
    safe = ((ys[:, None] >= SAFE[1]) & (ys[:, None] <= SAFE[3])) & ((xs[None, :] >= SAFE[0]) & (xs[None, :] <= SAFE[2]))
    return safe, xs, ys


def _grid(entries: list[_Entry]):
    """The map: which object covers each cell (text drawn over shapes, '!' where two objects' text collide)."""
    cw, ch = FW / GRID_W, FH / GRID_H
    codes = np.full((GRID_H, GRID_W), ".", dtype="<U1")
    text_owner = np.full((GRID_H, GRID_W), -1)
    clash = np.zeros((GRID_H, GRID_W), dtype=bool)
    used = np.zeros((GRID_H, GRID_W), dtype=bool)
    for idx, e in enumerate(entries):
        for b, is_text in e.parts:
            if b[2] < -FW / 2 or b[0] > FW / 2 or b[3] < -FH / 2 or b[1] > FH / 2:
                continue
            c0 = int(np.clip(math.floor((b[0] + FW / 2) / cw), 0, GRID_W - 1))
            c1 = int(np.clip(math.ceil((b[2] + FW / 2) / cw) - 1, c0, GRID_W - 1))
            r0 = int(np.clip(math.floor((FH / 2 - b[3]) / ch), 0, GRID_H - 1))
            r1 = int(np.clip(math.ceil((FH / 2 - b[1]) / ch) - 1, r0, GRID_H - 1))
            cell = (slice(r0, r1 + 1), slice(c0, c1 + 1))
            used[cell] = True
            if is_text:
                prev = text_owner[cell]
                clash[cell] |= (prev >= 0) & (prev != idx)
                text_owner[cell] = idx
                codes[cell] = e.code
            else:
                codes[cell] = np.where(text_owner[cell] < 0, e.code, codes[cell])
    codes[clash] = "!"
    return codes, used


def _free_areas(used: np.ndarray, n: int = 3) -> list[tuple[float, float, float, float]]:
    """The largest empty rectangles of the safe area, a cell's margin away from everything (greedy, biggest first)."""
    safe, xs, ys = _safe_cells()
    near = used.copy()
    near[1:, :] |= used[:-1, :]
    near[:-1, :] |= used[1:, :]
    near[:, 1:] |= used[:, :-1]
    near[:, :-1] |= used[:, 1:]
    free = safe & ~near
    cw, ch = FW / GRID_W, FH / GRID_H
    out = []
    for _ in range(n):
        best, area = None, 0.0
        heights = np.zeros(GRID_W, dtype=int)
        for r in range(GRID_H):
            heights = np.where(free[r], heights + 1, 0)
            stack: list[int] = []
            for c in range(GRID_W + 1):
                h = heights[c] if c < GRID_W else 0
                while stack and heights[stack[-1]] >= h:
                    hh = int(heights[stack.pop()])
                    left = stack[-1] + 1 if stack else 0
                    w = c - left
                    if hh * ch >= 0.8 and w * cw >= 1.0 and hh * ch * w * cw > area:
                        best, area = (r - hh + 1, r, left, c - 1), hh * ch * w * cw
                stack.append(c)
        if best is None:
            break
        r0, r1, c0, c1 = best
        out.append((float(xs[c0] - cw / 2), float(ys[r1] - ch / 2), float(xs[c1] + cw / 2), float(ys[r0] + ch / 2)))
        free[r0:r1 + 1, c0:c1 + 1] = False
    return out


def _used_grid(boxes) -> np.ndarray:
    """Map cells that hold something, from boxes."""
    cw, ch = FW / GRID_W, FH / GRID_H
    used = np.zeros((GRID_H, GRID_W), dtype=bool)
    for b in boxes:
        if b[2] < -FW / 2 or b[0] > FW / 2 or b[3] < -FH / 2 or b[1] > FH / 2:
            continue
        c0 = int(np.clip(math.floor((b[0] + FW / 2) / cw), 0, GRID_W - 1))
        c1 = int(np.clip(math.ceil((b[2] + FW / 2) / cw) - 1, c0, GRID_W - 1))
        r0 = int(np.clip(math.floor((FH / 2 - b[3]) / ch), 0, GRID_H - 1))
        r1 = int(np.clip(math.ceil((FH / 2 - b[1]) / ch) - 1, r0, GRID_H - 1))
        used[r0:r1 + 1, c0:c1 + 1] = True
    return used


def _map_text(codes: np.ndarray) -> str:
    _safe, xs, ys = _safe_cells()
    head = [" "] * GRID_W
    for x in range(-6, 7, 2):
        c = int(np.argmin(np.abs(xs - x)))
        for i, ch in enumerate(str(x)):
            if c + i < GRID_W:
                head[c + i] = ch
    rows = ["    y  |" + "".join(head) + "|  <- x"]
    for r in range(GRID_H):
        row = "".join(codes[r])
        if ys[r] < SAFE_BOTTOM:
            row = row.replace(".", "_")
        rows.append(f"{ys[r]:6.1f} |{row}|")
    return "\n".join(rows)


_ZONES = [("top left", -FW / 2, -2.2, 0.25, FH / 2), ("top middle", -2.2, 2.2, 0.25, FH / 2),
          ("top right", 2.2, FW / 2, 0.25, FH / 2), ("bottom left", -FW / 2, -2.2, -FH / 2, 0.25),
          ("bottom middle", -2.2, 2.2, -FH / 2, 0.25), ("bottom right", 2.2, FW / 2, -FH / 2, 0.25)]


def describe_screen(mobs, names: dict[int, str], born: dict[int, int], gone: list[str]) -> tuple[str, list]:
    """The board in words for the model, and the extra problems only this view measures (kind, subject, details)."""
    entries = _entries(mobs, names, born)
    for e in entries:  # a group shown piece by piece was born with its first piece
        if e.line == 0 and e.mob.submobjects:
            e.line = min((born.get(id(k), 0) for k in e.mob.submobjects), default=0)
    gone_txt = ("Created earlier, no longer on screen: " + ", ".join(f"`{g}`" for g in gone[:24]) + ".") if gone else ""
    if not entries:
        return "The board is empty." + (" " + gone_txt if gone_txt else ""), []
    out = ["Objects on screen, back to front (letter on the map, variable, what it is, colour, where). The frame is "
           "x -7.1..7.1, y -4..4; content belongs inside x -6.6..6.6, y -3.1..3.6:"]
    out += ["- " + e.describe(entries) for e in entries]
    if gone_txt:
        out.append(gone_txt)
    codes, used = _grid(entries)
    safe, xs, ys = _safe_cells()
    covered = float((used & safe).sum()) / float(safe.sum())
    out += ["", "Map of the board (a character is about 0.25 x 0.4 units; letters are the objects above, '.' is empty, "
                "'!' is text on top of other text, '_' is the caption strip that subtitles may cover):", _map_text(codes), ""]
    free = _free_areas(used)
    out.append(f"Board covered: {covered * 100:.0f}%. " + (
        "Largest free areas: " + "; ".join(f"x {b[0]:.1f}..{b[2]:.1f}, y {b[1]:.1f}..{b[3]:.1f} "
                                           f"({b[2] - b[0]:.1f} x {b[3] - b[1]:.1f} units, centre "
                                           f"({(b[0] + b[2]) / 2:.1f}, {(b[1] + b[3]) / 2:.1f}))" for b in free) + "."
        if free else "No free area of 1 x 0.8 units or more is left."))
    extra = []
    for e in entries:  # a speech bubble belongs in free space, not on top of the picture
        if e.kind != "speech bubble":
            continue
        x0, y0, x1, y1 = e.box
        under = []
        for o in entries:
            if o is e or o.kind.startswith(("student", "speech", "grid")):
                continue
            hit = sum(max(0.0, min(x1, b[2]) - max(x0, b[0])) * max(0.0, min(y1, b[3]) - max(y0, b[1])) for b, _t in o.parts)
            if hit > 0.04:
                under.append(o.tag())
        if under:
            extra.append(("bubble", e.tag(), {"bubble": e.tag(), "under": under}))
        for o in entries:  # a bubble pushed onto its own student (or another one) hides the speaker
            if not o.kind.startswith("student"):
                continue
            b = o.box
            hit = max(0.0, min(x1, b[2]) - max(x0, b[0])) * max(0.0, min(y1, b[3]) - max(y0, b[1]))
            if hit > 0.2 * max((b[2] - b[0]) * (b[3] - b[1]), 1e-6):
                extra.append(("onstudent", e.tag(), {"bubble": e.tag(), "student": o.tag()}))
    if covered > 0.62:
        extra.append(("full", "", {"share": covered}))
    for name, x0, x1, y0, y1 in _ZONES:
        inside = [e for e in entries if x0 <= (e.box[0] + e.box[2]) / 2 < x1 and y0 <= (e.box[1] + e.box[3]) / 2 < y1
                  and not e.kind.startswith(("grid", "axes"))]
        zone = safe & (xs[None, :] >= x0) & (xs[None, :] < x1) & (ys[:, None] >= y0) & (ys[:, None] < y1)
        share = float((used & zone).sum()) / max(1.0, float(zone.sum()))
        if len(inside) >= 6 and share > 0.6:  # a well spaced diagram with labels fills about half its zone
            extra.append(("crowded", name, {"zone": name, "n": len(inside), "share": share,
                                            "names": [e.tag() for e in inside]}))
    return "\n".join(out), extra


# --------------------------------------------------------------------------- placing things by construction
# Where a new thing goes is worked out here, from what is measured on screen, not from coordinates the model types:
# a model that computes positions rarely gets the free space right (a label pushed onto an arrow, a value set so
# close to another that they read as one), and the same picture drawn again lands somewhere else. The popular agent
# video tools work the same way: the model picks a component and a slot, the framework does the geometry.

REGIONS = {  # x0, y0, x1, y1 inside the content area
    "full": (-6.6, SAFE_BOTTOM, 6.6, 3.6),
    "main": (-6.6, SAFE_BOTTOM, 1.3, 3.6),   # the big picture: the left 60%
    "side": (1.6, SAFE_BOTTOM, 6.6, 3.6),    # formulas, readouts and working beside it
    "left": (-6.6, SAFE_BOTTOM, -0.15, 3.6),
    "right": (0.15, SAFE_BOTTOM, 6.6, 3.6),
    "top": (-6.6, 1.5, 6.6, 3.6),
    "bottom": (-6.6, SAFE_BOTTOM, 6.6, -0.9),
    "center": (-4.6, -2.5, 4.6, 2.9),
    "top left": (-6.6, 0.5, -0.9, 3.6),
    "top right": (0.9, 0.5, 6.6, 3.6),
    "bottom left": (-6.6, SAFE_BOTTOM, -0.9, -0.1),
    "bottom right": (0.9, SAFE_BOTTOM, 6.6, -0.1),
}
_REGION_ALIASES = {"upper left": "top left", "upper right": "top right", "lower left": "bottom left",
                   "lower right": "bottom right", "centre": "center", "middle": "center", "left half": "left",
                   "right half": "right", "picture": "main", "formulas": "side", "whole": "full", "all": "full"}
PLACE_GAP = 0.25  # room left around a placed thing
_SIDES = {"right": RIGHT, "left": LEFT, "up": UP, "above": UP, "top": UP, "down": DOWN, "below": DOWN,
          "bottom": DOWN, "ur": UR, "ul": UL, "dr": DR, "dl": DL}


def _region(where) -> tuple[float, float, float, float]:
    if isinstance(where, str):
        key = " ".join(where.lower().replace("_", " ").replace("-", " ").split())
        key = _REGION_ALIASES.get(key, key)
        if key not in REGIONS:
            raise ValueError(f'unknown place "{where}": use one of ' + ", ".join(f'"{k}"' for k in REGIONS) + ' or "free"')
        return REGIONS[key]
    if isinstance(where, Mobject):
        return _mbox(where)
    x0, y0, x1, y1 = (float(v) for v in where)
    return x0, y0, x1, y1


def _mbox(mob) -> tuple[float, float, float, float]:
    pts = [m for m in mob.family_members_with_points() if _opacity(m) >= 0.05] or mob.family_members_with_points()
    return _box(pts) if pts else (0.0, 0.0, 0.0, 0.0)


def _occupied(mobs, skip: set) -> np.ndarray:
    """Boxes that stand for what is on screen (letters, filled shapes, points along lines and outlines), leaving out
    the objects in ``skip`` and full-screen backdrops. A background grid takes no room: labels may sit on it."""
    out: list[tuple] = []

    def walk(x):
        if id(x) in skip or not len(x.get_all_points()) or _opacity(x) < 0.05:
            return
        if isinstance(x, _TEXTISH):
            out.extend(_box([g]) for g in x.family_members_with_points()[:300])
            return
        if isinstance(x, (Student, ImageMobject)) or getattr(x, "_vtma_bubble", False):
            out.append(_box(x.family_members_with_points()))
            return
        if isinstance(x, NumberPlane):
            for k in x.submobjects:
                if k is not getattr(x, "background_lines", None) and k is not getattr(x, "faded_lines", None):
                    walk(k)
            return
        if isinstance(x, VMobject) and len(x.points):
            if _own_fill(x):
                b = _box([x])
                if not (b[2] - b[0] >= 0.8 * FW and b[3] - b[1] >= 0.8 * FH):
                    out.append(b)
            elif x.get_stroke_width() > 0:
                pts = _outline(x)
                for px, py, *_ in pts[:: max(1, len(pts) // 120)]:
                    out.append((float(px) - 0.05, float(py) - 0.05, float(px) + 0.05, float(py) + 0.05))
        for k in x.submobjects:
            walk(k)
    for m in mobs:
        walk(m)
    return np.array(out, dtype=float).reshape(-1, 4)


def _clash(box, taken: np.ndarray, gap: float) -> float:
    """How much of ``taken`` lies within ``gap`` of ``box`` (0 when it is free)."""
    if not len(taken):
        return 0.0
    x0, y0, x1, y1 = box
    ix = np.minimum(taken[:, 2], x1 + gap) - np.maximum(taken[:, 0], x0 - gap)
    iy = np.minimum(taken[:, 3], y1 + gap) - np.maximum(taken[:, 1], y0 - gap)
    hit = (ix > 0) & (iy > 0)
    return float((ix[hit] * iy[hit]).sum()) if hit.any() else 0.0


def _outside(box, area) -> float:
    x0, y0, x1, y1 = box
    a0, b0, a1, b1 = area
    return max(0.0, a0 - x0) + max(0.0, x1 - a1) + max(0.0, b0 - y0) + max(0.0, y1 - b1)


def _edge_toward(mob, p) -> np.ndarray:
    """Where the line from the middle of ``mob`` towards ``p`` leaves its box."""
    x0, y0, x1, y1 = _mbox(mob)
    c = np.array([(x0 + x1) / 2, (y0 + y1) / 2, 0.0])
    d = np.array(p, dtype=float)[:3] - c
    d[2] = 0
    if np.linalg.norm(d) < 1e-6:
        return c
    t = min((x1 - x0) / 2 / abs(d[0]) if abs(d[0]) > 1e-9 else 1e9,
            (y1 - y0) / 2 / abs(d[1]) if abs(d[1]) > 1e-9 else 1e9)
    return c + d * min(t, 1.0)


def _point_of(x) -> np.ndarray:
    if isinstance(x, Mobject):
        return x.get_center()
    v = np.array(x, dtype=float).reshape(-1)
    return np.array([v[0], v[1], v[2] if len(v) > 2 else 0.0])


def _drawn_end(mob, at, other) -> np.ndarray:
    """The end of an arrow at a big picture (a plot, a 3D view, a network): the corner of its box is often empty
    space, so the arrow goes to the nearest part that is drawn, or to the middle if that is right beside the other
    end (an arrow too short to read)."""
    if not isinstance(mob, Mobject):
        return at
    x0, y0, x1, y1 = _mbox(mob)
    if (x1 - x0) * (y1 - y0) < 3.0:
        return at
    pts = mob.get_all_points()
    if not len(pts):
        return at
    pts = pts[:: max(1, len(pts) // 4000)]
    d = np.linalg.norm(pts[:, :2] - np.array(other)[:2], axis=1)
    near = np.array(pts[int(np.argmin(d))], dtype=float)
    near[2] = 0.0
    if float(np.linalg.norm(near - np.array(other))) >= 0.8:
        return near
    c = np.array([(x0 + x1) / 2, (y0 + y1) / 2, 0.0])
    return c if float(np.linalg.norm(c - np.array(other))) > 0.8 else at


def arrow(a, b, color=INK, buff: float = 0.15, stroke_width: float = 4, **kw) -> Arrow:
    """An arrow from ``a`` to ``b`` (objects or points). It starts at the edge of ``a`` that faces ``b`` and stops just
    before the edge of ``b`` that faces ``a``, so it is always clear what points at what."""
    pa, pb = _point_of(a), _point_of(b)
    start = _edge_toward(a, pb) if isinstance(a, Mobject) else pa
    end = _edge_toward(b, pa) if isinstance(b, Mobject) else pb
    start, end = _drawn_end(a, start, end), _drawn_end(b, end, start)
    length = float(np.linalg.norm(end - start))
    kw.setdefault("max_tip_length_to_length_ratio", 0.3)
    kw.setdefault("max_stroke_width_to_length_ratio", 12)
    if length < 2 * buff + 0.25:  # too close for a gap at both ends: keep the arrow visible
        buff = max(0.02, (length - 0.25) / 2)
    out = Arrow(start, end, buff=buff, color=color, stroke_width=stroke_width, **kw)
    out._vtma_attached = True  # it goes from a to b: placing it anywhere else would point it at nothing
    if isinstance(a, Mobject):
        out._vtma_owner = weakref.ref(a)  # and it goes when either end goes
    if isinstance(b, Mobject):
        out._vtma_owner2 = weakref.ref(b)
    out._vtma_remake = (color, buff, stroke_width, dict(kw))  # to aim it again if an end is moved before it shows
    return out


def _reaim(arr) -> None:
    ends = [r() if r is not None else None for r in (getattr(arr, "_vtma_owner", None), getattr(arr, "_vtma_owner2", None))]
    if None in ends or not hasattr(arr, "_vtma_remake"):
        return
    color, buff, sw, kw = arr._vtma_remake
    new = arrow(ends[0], ends[1], color=color, buff=buff, stroke_width=sw, **kw)
    arr.become(new)


def _fmt(v) -> str:
    """A value as it is written on the board: strings as given, numbers without trailing zeros."""
    if isinstance(v, str):
        return v
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(f - round(f)) < 1e-9 and abs(f) < 1e6:
        return str(int(round(f)))
    return f"{f:.4g}"


def _what(m) -> str:
    """A few words that name an object for a message to the animator."""
    for attr in ("tex_string", "text", "original_text"):
        v = getattr(m, attr, None)
        if isinstance(v, str) and v.strip():
            return f'"{v.strip()[:30]}"'
    texts = [getattr(f, "tex_string", "") for f in m.get_family() if getattr(f, "tex_string", "")]
    return f'the {type(m).__name__.lower()} with "{texts[0][:30]}"' if texts else f"a {type(m).__name__.lower()}"


def _clashing(anims) -> str | None:
    """Two animations in one self.play that act on the same object at the same time: Manim lets the later one
    overwrite the earlier one, so a value faded in while its circle is indicated stays invisible, a moved dot that
    is also recoloured does not move. Two that only bring something in (or only take it out) are harmless."""
    leaves = []

    def walk(group, path, seq):
        for i, a in enumerate(group):
            here = path + ((seq, i),) if seq else path  # its place inside a group that plays one after another
            if isinstance(a, AnimationGroup):
                walk(a.animations, here, id(a) if getattr(a, "lag_ratio", 0) >= 1 else None)
            elif isinstance(a, (Wait, UpdateFromFunc, UpdateFromAlphaFunc)) or getattr(a, "mobject", None) is None:
                continue
            else:
                fam = {id(f) for f in a.mobject.get_family() if len(f.points)}
                leaves.append((a, fam, here, i))
    walk(list(anims), (), None)
    for j, (b, fb, pb, _ib) in enumerate(leaves):
        for a, fa, pa, _ia in leaves[:j]:
            if not (fa & fb) or (a.is_introducer() and b.is_introducer()) or (a.is_remover() and b.is_remover()):
                continue
            if any(x[0] == y[0] and x[1] != y[1] for x in pa for y in pb):
                continue  # inside a Succession: one after the other
            small = a.mobject if len(fa) <= len(fb) else b.mobject
            return (f"{_what(small)} gets two animations at once in one self.play ({type(a).__name__} and "
                    f"{type(b).__name__}): Manim shows only the last one, so the first is lost (a value faded in "
                    "while it is indicated stays invisible). Play them one after the other (two self.play calls), "
                    "or animate different objects")
    return None


def _drop_inner_twins(args) -> tuple:
    """``self.play(Create(view), Create(view_surface))``: both bring the surface in, but Manim starts the outer one
    first, which empties the surface, so the inner one copies an empty surface and the surface never appears. Two
    animations that both bring something in (or both take it out), one on a part of the other's object: the outer
    one already does it, so the inner one is left out."""
    def fam(a):
        m = getattr(a, "mobject", None)
        return {id(f) for f in m.get_family() if len(f.points)} if isinstance(m, Mobject) else set()

    def kind(a):
        if isinstance(a, AnimationGroup) or not isinstance(a, Animation):
            return None
        return "in" if a.is_introducer() else "out" if a.is_remover() else None

    drop = set()
    for i, a in enumerate(args):
        fa, ka = fam(a), kind(a)
        if not fa or ka is None:
            continue
        for j, b in enumerate(args):
            fb = fam(b)
            if i != j and j not in drop and kind(b) == ka and (fa < fb or (fa == fb and j < i)):
                drop.add(i)  # a's object is (a part of) b's: b brings it in (takes it out) already
                break
    return tuple(a for i, a in enumerate(args) if i not in drop) if drop else args


def _leaf_animations(anims):
    for a in anims:
        if isinstance(a, AnimationGroup):
            yield from _leaf_animations(a.animations)
        else:
            yield a


def _box_gap(a, b) -> float:
    """The distance between two boxes (0 when they touch or overlap)."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return float(math.hypot(dx, dy))


def _view_moves(args) -> tuple:
    """``ball.animate.move_to(v.dot(1, 2))`` makes a second dot at (1, 2) and moves the ball to it in a straight
    line, while the view still has the ball at its old point (a turn of the view would put it back there). The
    fresh dot was only a place: it is dropped, and the ball slides there along the surface (``v.move_dot``)."""
    def fix(a):
        if isinstance(a, AnimationGroup):
            a.animations = [fix(b) for b in a.animations]
            return a
        m = getattr(a, "mobject", None)
        v = (_VIEW_OF.get(id(m)) or _none)() if isinstance(a, MoveToTarget) else None
        if v is None or v._point_of(m) is None:
            return a
        to = getattr(a, "target_mobject", None)
        if not isinstance(to, Mobject):
            return a
        for d, kind, data in list(v._items):
            if kind == "dot" and d is not m and getattr(d, "_vtma_fresh", False) \
                    and np.linalg.norm(d.get_center() - to.get_center()) < 0.03:
                v._forget(d)
                x, y, z = data[0]
                on = abs(z - v.z_at(x, y)) < 1e-6
                return v.move_dot(m, x, y, None if on else z, run_time=a.run_time)
        for pt, (x, y, z) in reversed(getattr(v, "_asked", [])):  # move_to(v.c2p(1, 2)): the same, by a point
            if np.linalg.norm(pt - to.get_center()) < 0.03:
                on = abs(z - v.z_at(x, y)) < 1e-6
                return v.move_dot(m, x, y, None if on else z, run_time=a.run_time)
        return a
    return tuple(fix(a) for a in args)


def _views_after(args) -> None:
    """After a play: a view item that was replaced or faded out is forgotten by its view (it would otherwise be
    moved back onto the board, as its old self, the next time the view turns); a label that replaced one takes its
    point. A dot that has been shown is no longer only a place."""
    for a in _leaf_animations(args):
        m = getattr(a, "mobject", None)
        v = (_VIEW_OF.get(id(m)) or _none)() if isinstance(m, Mobject) else None
        if v is None:
            continue
        if getattr(a, "replace_mobject_with_target_in_scene", False):
            tgt = getattr(a, "target_mobject", None)
            xyz = v._point_of(m)
            if isinstance(tgt, Mobject) and xyz is not None and _VIEW_OF.get(id(tgt)) is None:
                off = tuple(np.array(tgt.get_center()) - v.p(*xyz))
                tgt._vtma_attached = True
                v._track(tgt, "near", (tuple(xyz), off, v._scale()), own=False)
            v._forget(m)
        elif getattr(a, "remover", False):
            v._forget(m)
        if getattr(m, "_vtma_fresh", False):
            m._vtma_fresh = False
    for a in _leaf_animations(args):  # a view played as a whole: its dots are on show
        m = getattr(a, "mobject", None)
        if isinstance(m, View3D):
            for d, kind, _data in m._items:
                if kind == "dot":
                    d._vtma_fresh = False


def _place_replacements(anims, shown_ids) -> list:
    """``Transform(eq[2], M("0"))`` with the new "0" never placed: it is made at the centre of the screen, so the old
    part would fly there and leave a gap in its equation. A replacement nobody placed takes the place of what it
    replaces. Returns the (source, target) pairs of plain Transforms, whose text follows their new look."""
    pairs = []
    for a in _leaf_animations(anims):
        if not isinstance(a, Transform) or isinstance(a, MoveToTarget):
            continue
        src, tgt = a.mobject, getattr(a, "target_mobject", None)
        if not isinstance(tgt, Mobject) or tgt is src or not len(tgt.get_all_points()):
            continue
        if id(tgt) not in shown_ids and np.linalg.norm(tgt.get_center()) < 1e-6 \
                and np.linalg.norm(src.get_center()) > 0.5 and len(src.get_all_points()):
            tgt.move_to(src.get_center())
        elif id(src) in shown_ids and id(tgt) not in shown_ids and not isinstance(src, MathTexPart) \
                and _same_name(src, tgt):  # a placed copy of the new value would land somewhere else
            if src.height > 1e-3 and abs(tgt.height / src.height - 1) > 0.15:
                tgt.scale(src.height / tgt.height)  # the same size as the old value: it is the same label
            if not getattr(tgt, "_vtma_attached", False):
                tgt.align_to(src, LEFT).set_y(src.get_y())
        if not getattr(a, "replace_mobject_with_target_in_scene", False):
            pairs.append((src, tgt))
    return pairs


def _same_name(a, b) -> bool:
    """"w_1 = 2" and "w_1 = 5": the same name with a new value."""
    def name(m):
        t = getattr(m, "tex_string", None) or getattr(m, "text", None) or ""
        if not isinstance(t, str) or t.count("=") != 1:
            return ""
        return re.sub(r"[\s{}\\$]", "", t.split("=")[0]).lower()
    na = name(a)
    return bool(na) and na == name(b)


def _take_text(src, tgt) -> None:
    """After ``Transform(src, tgt)`` the drawing of src is tgt's: so is the text the checks read from it."""
    text = getattr(tgt, "tex_string", None)
    if isinstance(src, MathTexPart):
        if isinstance(text, str):
            src.tex_string = text
        elif isinstance(getattr(tgt, "text", None), str):
            src.tex_string = tgt.text
        return
    for attr in ("tex_string", "tex_strings", "text", "original_text"):
        if hasattr(tgt, attr):
            try:
                setattr(src, attr, getattr(tgt, attr))
            except Exception:
                pass
    if isinstance(src, (CMMath, _SSMT)):  # the runtime's own equations and Manim's (with LaTeX installed)
        src._vtma_whole = True  # read as a whole from now on: its parts were re-shaped together


def _eq_part(mob):
    """The "=" of an equation written in parts (``M("L", "=", "0.64")``), or None."""
    for p in getattr(mob, "submobjects", []):
        t = getattr(p, "tex_string", None)
        if isinstance(t, str) and t.strip() == "=":
            return p
    return None


def _is_calc(mob) -> bool:
    """Arithmetic on numbers ("12 - 10 = 2", "(12 - 10)^2", "2 \\cdot 3"): a step of working, wherever it was put.
    A name with its value ("w_1 = 3", "t = 10") or a formula in letters ("L = (y - t)^2") is not one."""
    if not isinstance(mob, (CMMath, _SSMT, _RealText, MarkupText)):
        t = _row_text(mob)  # written piece by piece on one row
        if not t:
            return False
    else:
        tex = str(getattr(mob, "tex_string", None) or getattr(mob, "original_text", None) or getattr(mob, "text", "")
                  or "")
        try:
            t = tex_to_unicode(tex) if isinstance(mob, (CMMath, _SSMT)) else tex
        except Exception:
            t = tex
    t = re.sub(r"(?<=\d)\s+(?=\d)", "", t)
    if len(re.findall(r"(?<![^\W\d_])\d+(?:\.\d+)?", t)) < 2:  # two numbers of their own (not w1, x2)
        return False
    return bool(re.search(r"[\d)]\s*[-+−·×*/÷^]\s*[(\d]", t) or re.search(r"[\d)][²³]", t))


def _row_text(mob) -> str:
    """The words of a statement written piece by piece on one row (VGroup(T("w₂"), T("="), T("2"), ...)
    .arrange(RIGHT)), or "" if ``mob`` is not one: it is then read like a single formula."""
    parts = getattr(mob, "submobjects", None)
    if type(mob) not in (VGroup, Group) or not parts or len(parts) > 30 \
            or not all(isinstance(p, (CMMath, _SSMT, _RealText, MarkupText)) for p in parts):
        return ""
    try:
        if max(float(p.get_bottom()[1]) for p in parts) > min(float(p.get_top()[1]) for p in parts) + 0.05:
            return ""  # one piece above another: a stack, not one row
        out = []
        for p in sorted(parts, key=lambda q: float(q.get_center()[0])):
            t = getattr(p, "tex_string", None)
            out.append(tex_to_unicode(t) if isinstance(t, str) and isinstance(p, (CMMath, _SSMT))
                       else str(getattr(p, "original_text", None) or getattr(p, "text", "") or ""))
        return " ".join(out)
    except Exception:  # a convenience
        return ""


def _is_equation(mob) -> bool:
    """A statement with "=" in it: a step of working, as opposed to a name or a word."""
    if isinstance(mob, (CMMath, _SSMT)):
        t = getattr(mob, "tex_string", "") or ""
        return isinstance(t, str) and "=" in t
    if isinstance(mob, (_RealText, MarkupText)):
        t = getattr(mob, "original_text", None) or getattr(mob, "text", "") or ""
        return isinstance(t, str) and "=" in t and any(c.isdigit() for c in t)
    t = _row_text(mob)
    return "=" in t and any(c.isdigit() for c in t)


def _rhs_is_number(mob) -> bool:
    t = getattr(mob, "tex_string", None) or getattr(mob, "text", None) or ""
    if not isinstance(t, str) or t.count("=") != 1:
        return False
    rhs = re.sub(r"[\s{}$]|\\,|\\;|\\!", "", t.split("=")[1])
    return bool(re.fullmatch(r"[-+−]?\d+(\.\d+)?%?", rhs))


def _value_update(src, tgt) -> bool:
    """"w_1 = 0.5" becoming "w_1 = 0.66": the same name with a new number. Every other change of an equation is a
    step of working, which stays on the board under the one before it."""
    return _same_name(src, tgt) and _rhs_is_number(src) and _rhs_is_number(tgt)


def _statement(m) -> str:
    """What a line says, spaces aside, however it was written (one formula, a text, a row of pieces)."""
    t = getattr(m, "tex_string", None)
    try:
        if isinstance(t, str) and isinstance(m, (CMMath, _SSMT)):
            t = tex_to_unicode(t)
        else:
            t = getattr(m, "original_text", None) or getattr(m, "text", None) or _row_text(m) or ""
    except Exception:  # a convenience
        return ""
    return re.sub(r"\s", "", str(t))


def _restyle(src, tgt) -> bool:
    """The same line made bigger or recoloured (Transform(eq, M(<the same formula>, size=52))): not a new step."""
    a = _statement(src)
    return bool(a) and a == _statement(tgt)


def _shared_parts(a, b) -> int:
    def parts(m):
        return [re.sub(r"\s", "", getattr(p, "tex_string", "") or "") for p in getattr(m, "submobjects", [])]
    pa, pb = parts(a), parts(b)
    return sum(1 for t in set(pa) if t and t != "=" and t in pb)


def _col_move(m, run_time: float) -> Animation:
    a = MoveToTarget(m, run_time=run_time)
    a._vtma_col = True  # the column itself makes room: not a move to undo
    return a


class Steps:
    """The lesson's working column, ``work = self.steps()``: every step of a calculation is written under the one
    before it, always in the same place (the right of the board, from the top), and the steps stay on the board, so
    the eye never hunts for the next step and can look back at the last one. As in 3Blue1Brown's own scenes, a step
    that rewrites the one above grows out of a copy of it (``TransformMatchingTex``), and a line written in parts
    lines up its "=" under the "=" above. When the column is full it shrinks a little (never below a readable size);
    only when it cannot shrink more do its first lines leave. ``work.clear()`` ends a calculation: the next one starts
    at the top of the column again."""

    def __init__(self, scene, where="side", buff: float = 0.35, align=LEFT):
        self.scene, self.area, self.buff, self.align = scene, _region(where), buff, align
        self.items: list[Mobject] = []
        self.top: float | None = None  # where the first line goes: the same place for the whole lesson
        self.k = 1.0  # how much the column has shrunk to make room
        self.notes: list[str] = []

    @staticmethod
    def _geo(m):
        return getattr(m, "_vtma_next", None) or m  # where a line is going, if it is about to move

    def _make_whole(self) -> None:
        """A step written part by part (Write(eq[0]), Write(eq[1]) ...) puts its parts on screen, not the step: the
        step takes their place, as one, so it stays a line of the column (nothing changes on screen)."""
        mobs = self.scene.mobjects
        for m in self.items:
            if not m.submobjects or any(x is m for x in mobs):
                continue
            at = [j for j, x in enumerate(mobs) if any(x is p for p in m.submobjects)]
            if len(at) == len(m.submobjects):
                for j in reversed(at):
                    mobs.pop(j)
                mobs.insert(at[0], m)

    def _prune(self) -> None:
        self._make_whole()
        shown = {id(f) for f in self.scene.get_mobject_family_members()}
        self.items = [m for m in self.items if (id(m) in shown and _opacity(m) >= 0.05) or getattr(m, "_vtma_coming", False)]
        if not self.items:
            self.k = 1.0

    def _settle(self) -> None:
        """A new narration line: a line that was put in the column but never shown gives its place back."""
        self._make_whole()
        shown = {id(f) for f in self.scene.get_mobject_family_members()}
        for m in self.items:
            if id(m) in shown:
                m._vtma_coming = False
        self.items = [m for m in self.items if id(m) in shown]

    def _min_scale(self, mobs) -> float:
        lo = 0.0
        try:
            for it in _layout_items(list(mobs)):
                if it.get("size"):
                    lo = max(lo, (MAIN_EQ_SIZE if it.get("symbols", 0) >= 7 else LABEL_SIZE) / it["size"])
        except Exception:  # sizes unknown: do not shrink
            return 1.0
        return min(lo, 1.0)

    def _slot(self, mob, run_time: float = 1.0) -> list:
        """Put ``mob`` under the last line; returns the animations that make room for it (play them with it)."""
        x0, y0, x1, y1 = self.area
        xl, floor = x0 + 0.2, y0 + 0.1
        self._prune()
        anims: list = []
        if self.items and all(getattr(m, "_vtma_carried", False) for m in self.items):
            # this part's first step: the previous part's working (on screen as the part began) leaves, and this
            # part's working starts at the top of the column, at full size
            shown = {id(f) for f in self.scene.get_mobject_family_members()}
            anims += [FadeOut(m, run_time=run_time * 0.6) for m in self.items if id(m) in shown]
            self._leaving = list(self.items)  # still on screen while they fade: not in the new step's way
            self.items, self.k = [], 1.0
        if self.k < 0.999:
            mob.scale(self.k)  # the same size as the lines above it
        tucked = self._auto_tuck(mob, run_time)
        if tucked:
            anims += tucked
            x0, y0, x1, y1 = self.area
            xl, floor = x0 + 0.2, y0 + 0.1
        elif mob.width > (x1 - x0 - 0.4) / 0.8:
            self._tuck_hint()
        fit(mob, x1 - x0 - 0.4, y1 - y0 - 0.2)
        if self.top is None:  # the first line of the lesson's working: the first free row from the top
            self.scene.place(mob, self.area, at="top")
            self.top = min(y1 - 0.15, float(mob.get_top()[1]))
        if self.items:
            # where the column starts now: below its top when something was there first (a formula put at the top
            # of the side by hand moves the column down as one block), so a column that shrinks or whose rows move
            # up stays under that, not on it
            start = min(self.top, float(self._geo(self.items[0]).get_top()[1]))
            used = start - self._geo(self.items[-1]).get_bottom()[1]
            need, avail = used + self.buff * self.k + mob.height, start - floor
            if need > avail + 1e-6:  # full: shrink the column, as far as it stays readable
                f = max(avail / need, self._min_scale([*self.items, mob]))
                if f < 0.995:
                    about = np.array([xl, start, 0.0])
                    for m in self.items:
                        m.target = self._geo(m).copy().scale(f, about_point=about)
                        m._vtma_next = m.target
                    mob.scale(f)
                    self.k *= f
                    anims += [_col_move(m, run_time * 0.6) for m in self.items]
            gone = []
            while self.items and (start - self._geo(self.items[-1]).get_bottom()[1]) + self.buff * self.k \
                    + mob.height > avail + 1e-6:  # still full: the first lines leave, the rest move up
                old = self.items.pop(0)
                gone.append(old)
                anims = [a for a in anims if getattr(a, "mobject", None) is not old]
                anims.append(FadeOut(old, run_time=run_time * 0.6))
                if self.items:
                    dy = start - self._geo(self.items[0]).get_top()[1]
                    for m in self.items:
                        m.target = self._geo(m).copy().shift(UP * dy)
                        m._vtma_next = m.target
                    anims = [a for a in anims if not isinstance(a, MoveToTarget)]
                    anims += [_col_move(m, run_time * 0.6) for m in self.items]
            if gone and self.scene._probing():
                self.notes.append(f"the working column was full, so {len(gone)} of its first lines left: end a "
                                  "calculation with work.clear() before the next one, or write fewer, shorter steps")
        y_top = (self._geo(self.items[-1]).get_bottom()[1] - self.buff * self.k) if self.items else self.top
        mob.move_to([xl + mob.width / 2, y_top - mob.height / 2, 0])
        mine = _eq_part(mob)
        above = next((e for m in reversed(self.items) if (e := _eq_part(self._geo(m))) is not None), None)
        if mine is not None and above is not None:  # the "=" under the "=" above
            dx = float(above.get_center()[0] - mine.get_center()[0])
            if 0 < dx and mob.get_right()[0] + dx <= x1 - 0.1:
                mob.shift(RIGHT * dx)
        try:  # something else in the column's way (a picture's note, a brace): the column moves as one block
            taken = self.scene._taken_for(mob, also_skip=(*self.items, *getattr(self, "_leaving", ())))
            if _clash(_mbox(mob), taken, 0.1) > 1e-9:
                anims += self._move_block(mob, taken, run_time)
        except Exception:  # the check is a convenience
            pass
        mob._vtma_coming = True
        mob._vtma_work = True
        mob._vtma_home = mob.get_center().copy()  # where the column wrote it: it stays there
        self.items.append(mob)
        self.scene._reserve(mob)
        return anims

    def _auto_tuck(self, mob, run_time: float) -> list:
        """A step too wide for the column beside a picture would be shrunk past easy reading: the picture is tucked
        into a framed thumbnail in the corner first (as self.tuck() does), so the column widens and the step is
        written at full size, with the picture still in view. Not after the model brought a picture back itself
        (self.untuck) in this part, and only when tucking gives the step clearly more room."""
        sc = self.scene
        x0, y0, x1, y1 = self.area
        room = x1 - x0 - 0.4
        if mob.width <= room / 0.8 or getattr(sc, "_tuck_area", None) is not None \
                or getattr(sc, "_no_autotuck", False) or not hasattr(sc, "_tuck_group"):
            return []
        if any(getattr(m, "_vtma_tuck_frame", None) is not None for m in sc.mobjects):
            return []
        group = sc._tuck_group([])
        if not group or not any(isinstance(m, _PICTURES) or m.width > 2.5 for m in group):
            return []
        widest = REGIONS["full"][0] + sc.TUCK_W + 2 * 0.18 + 0.35  # the column's left edge once tucked, at most
        now, then = room / mob.width, min(1.0, (x1 - min(x0, widest) - 0.4) / mob.width)
        if then < 1.25 * now:
            return []
        return [sc.tuck(run_time=run_time)]  # the screen report tells the model, which can bring it back (untuck)

    def _tuck_hint(self) -> None:
        """A step was too wide for the column while a picture fills the left of the board: say how to keep both."""
        sc = self.scene
        if not sc._probing() or any(getattr(m, "_vtma_tuck_frame", None) is not None for m in sc.mobjects):
            return
        if any(isinstance(m, _PICTURES) or (m.get_center()[0] < REGIONS["side"][0] and m.width > 2.5)
               for m in sc.mobjects if not getattr(m, "_vtma_work", False) and _opacity(m) >= 0.05):
            self.notes.append("a step was too wide for the working column beside the picture, so it was shrunk: "
                              "for long steps, tuck the picture into a corner first (self.play(self.tuck(picture)) "
                              "shrinks it into a framed thumbnail and the column widens into the room it leaves), "
                              "and bring it back with self.play(self.untuck(picture)) when the picture is needed again")

    def _shift_to(self, area, run_time: float, about=None) -> list:
        """The column moves to ``area`` (a picture was tucked or comes back), its lines together, in order. Lines
        too wide for the new area shrink with the column, as far as they stay readable; past that the column is
        cleared (the calculation was done)."""
        old, self.area = self.area, tuple(float(v) for v in area)
        rows = [self._geo(m) for m in self.items]
        if not rows:
            return []
        dx = self.area[0] - old[0]
        left = min(float(r.get_left()[0]) for r in rows) + dx
        right = max(float(r.get_right()[0]) for r in rows) + dx
        room = self.area[2] - 0.1 - left
        f = min(1.0, room / max(right - left, 1e-6))
        if f < 0.999 and f < self._min_scale(self.items):
            items, self.items, self.k = self.items, [], 1.0
            if self.scene._probing():
                self.notes.append("the picture came back while the working column was wider than the right of the "
                                  "board, so the column was cleared: bring the picture back after the calculation "
                                  "is done (self.play(work.clear()), then self.untuck(...)), or keep its lines short")
            return [FadeOut(m, run_time=run_time * 0.6) for m in items]
        top = max(float(r.get_top()[1]) for r in rows)
        anchor = np.array([left, top, 0.0])
        for m in self.items:
            m.target = self._geo(m).copy().shift(RIGHT * dx)
            if f < 0.999:
                m.target.scale(f, about_point=anchor)
            m._vtma_next = m.target
        if f < 0.999:
            self.k *= f
        return [_col_move(m, run_time) for m in self.items]

    def _tuck_for_room(self, mob, blockers, decoration, run_time: float) -> list:
        """The next step would land on a picture (a column grown down into a histogram below it) and the column fits
        nowhere else: the picture is tucked into a framed thumbnail in the corner, with its labels, as a long
        calculation in 3Blue1Brown's videos makes room, and the step is written under the column in the room left.
        Not after the model brought a picture back itself (self.untuck) in this part."""
        sc = self.scene
        if getattr(sc, "_no_autotuck", False) or not hasattr(sc, "_tuck_group"):
            return []  # (a picture already tucked is fine: a second thumbnail goes under the first)
        big = [m for m in blockers if (isinstance(m, _PICTURES) or max(m.width, m.height) > 2.0) and not decoration(m)
               and not isinstance(m, Student) and not getattr(m, "_vtma_bubble", False)]
        if not big:
            return []
        edge = REGIONS["side"][0] - 0.15
        if not all(m.get_center()[0] < edge for m in big):
            return []  # (a thumbnail of one thing could land on the rest of the left of the board)
        try:
            anim = sc.tuck(run_time=run_time)  # everything on the picture's part of the board, together
        except Exception:
            return []
        if isinstance(anim, Wait):
            return []
        x0, y0, x1, y1 = self.area
        rows = [self._geo(m) for m in self.items]
        y_top = (float(rows[-1].get_bottom()[1]) - self.buff * self.k) if rows else (self.top or y1 - 0.15)
        fit(mob, x1 - x0 - 0.4, y1 - y0 - 0.2)
        mob.move_to([x0 + 0.2 + mob.width / 2, y_top - mob.height / 2, 0])
        if self.scene._probing():
            self.notes.append("the next step of the working column would have been written on the picture, so the "
                              "picture was tucked into the top-left corner: keep the right of the board free for the "
                              "working, or tuck the picture yourself before a long calculation")
        return [anim]

    def _move_block(self, mob, taken, run_time: float) -> list:
        """Something stands where the next step goes. Sliding that step on below it would split the working in two
        places, and the eye would jump between them; instead the whole column (its steps and the new one, as they
        are laid out) moves to the nearest place where it fits, right or down, and stays one block."""
        x0, y0, x1, y1 = self.area
        rows = [self._geo(m) for m in self.items]
        boxes = np.array([_mbox(m) for m in (*rows, mob)], dtype=float)
        lo_y, hi_x, hi_y = boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()
        dxs = np.arange(0.0, max(0.0, x1 - 0.1 - hi_x) + 1e-9, 0.15)
        dys = np.arange(0.0, min(0.0, y0 + 0.1 - lo_y) - 1e-9, -0.15)
        if hi_y < y1 - 0.15:
            dys = np.concatenate([dys, np.arange(0.15, y1 - 0.15 - hi_y + 1e-9, 0.15)])
        offs = sorted(((float(dx), float(dy)) for dx in dxs for dy in dys), key=lambda o: abs(o[0]) + abs(o[1]))
        best = next((o for o in offs if all(_clash((b[0] + o[0], b[1] + o[1], b[2] + o[0], b[3] + o[1]), taken, 0.4)
                                                <= 1e-9 for b in boxes)), None)  # (closer, labels read as one)
        blockers = [m for m in self.scene.mobjects if not any(m is r for r in self.items) and m is not mob
                    and _clash(_mbox(mob), np.array([_mbox(m)], dtype=float), 0.1) > 1e-9]
        what = ", ".join(f'"{d}"' for d in dict.fromkeys(
            next((it["desc"] for it in _layout_items([m])), type(m).__name__) for m in blockers[:3]))
        pics = {id(f) for p in self.scene.mobjects if isinstance(p, _PICTURES) for f in p.get_family()}

        def decoration(m):  # a brace, line, arrow or box drawn earlier: no words, not part of a picture
            return isinstance(m, (Brace, Line, SurroundingRectangle)) and id(m) not in pics \
                and not getattr(m, "_vtma_attached", False) and not any(isinstance(f, _TEXTISH) for f in m.get_family())
        if best is None and blockers and all(decoration(m) for m in blockers):
            rest = self.scene._taken_for(mob, also_skip=(*self.items, *getattr(self, "_leaving", ()), *blockers))
            if _clash(_mbox(mob), rest, 0.1) <= 1e-9:  # it has done its work: it makes way for the working
                if self.scene._probing():
                    self.notes.append(f"{what} stood where the next step goes and there was no room for the working "
                                      "column anywhere else, so it was taken away: keep the right of the board free "
                                      "for the working")
                return [FadeOut(m, run_time=run_time * 0.6) for m in blockers]
        if best is None:  # nowhere for the whole column: a picture in the way is tucked into the corner
            tucked = self._tuck_for_room(mob, blockers, decoration, run_time)
            if tucked:
                return tucked
        if best is None:  # nowhere for the whole column: the step goes on below what is in the way
            y = mob.get_y()
            while _clash(_mbox(mob), taken, 0.1) > 1e-9 and mob.get_bottom()[1] - 0.1 > y0 + 0.1:
                mob.shift(DOWN * 0.1)
            if _clash(_mbox(mob), taken, 0.1) > 1e-9:
                mob.set_y(y)  # no free row below: the check reports it
            if what and self.scene._probing():
                self.notes.append(f"{what} stood in the working column's way, so a step was written away from the "
                                  "steps before it: take it away first (self.play(FadeOut(x))) or move it off the "
                                  "right of the board, and keep the right of the board free for the working")
            return []
        dx, dy = best
        mob.shift(np.array([dx, dy, 0.0]))
        anims = []
        if self.items and (abs(dx) > 1e-6 or abs(dy) > 1e-6):
            for m in self.items:
                m.target = self._geo(m).copy().shift(np.array([dx, dy, 0.0]))
                m._vtma_next = m.target
            anims = [_col_move(m, run_time * 0.6) for m in self.items]
        if what and self.scene._probing():
            self.notes.append(f"{what} stood where the next step goes, so the working column moved, all its steps "
                              "together: keep the right of the board free for the working (put that elsewhere, e.g. "
                              'self.place(x, "main"), or beside its picture)')
        return anims

    def _next_is_a_step(self) -> bool:
        """Does the part write the next step of the same calculation next (in the same self.play, or the next one)?
        Read from the part's own code, after the call that asked for ``work.clear()``: a step that uses the numbers
        of the steps on screen ("12 - 10 = 2", then "(12 - 10)^2") goes on the same calculation. Clearing the column
        and then writing it would take the steps away one by one; the eye wants them to stay, one under the other.
        A step with none of their numbers starts a new calculation, which may start at the top."""
        def numbers(text: str) -> set:
            return set(re.findall(r"\d+(?:\.\d+)?", text))
        mine = numbers(" ".join(it["desc"] for it in _layout_items(self.items)))
        src = self._next_step_source()
        return src is not None and bool(mine & numbers(src))

    def _next_step_source(self) -> str | None:
        """The text written by the part's next step of working (see _next_is_a_step), or None."""
        import ast
        import inspect
        f = inspect.currentframe()
        while f is not None and f.f_code.co_filename == __file__:
            f = f.f_back
        if f is None:
            return False
        lines, start = inspect.getsourcelines(f.f_code)
        tree = ast.parse(textwrap.dedent("".join(lines)))
        here = f.f_lineno - max(start, 1) + 1
        simple = sorted((n for n in ast.walk(tree) if isinstance(n, ast.stmt) and not hasattr(n, "body")),
                        key=lambda n: n.lineno)
        cols = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and "self.steps(" in ast.unparse(n.value)
                for t in n.targets if isinstance(t, ast.Name)}

        def writes_a_step(n) -> bool:
            for c in ast.walk(n):
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "add":
                    owner = ast.unparse(c.func.value)
                    if owner in cols or owner.startswith("self.steps("):
                        return True
            return False

        def written(ns) -> str:  # the text in the code's strings: M("12", "-", "10"), not run_time=0.3
            return " ".join(c.value for n in ns for c in ast.walk(n)
                            if isinstance(c, ast.Constant) and isinstance(c.value, str))
        i = next((k for k, n in enumerate(simple) if n.lineno <= here <= (n.end_lineno or n.lineno)), None)
        if i is None:
            return None
        if writes_a_step(simple[i]):
            return written([simple[i]])
        made = []
        for n in simple[i + 1:]:
            code = ast.unparse(n)
            if re.match(r"self\.(wait|at)\(", code) or (not isinstance(n, ast.Expr) and "self.play(" not in code
                                                         and "self.add(" not in code):
                made.append(n)  # a pause, the next narration line, or a new object being made: look further
                continue
            return written([*made, n]) if writes_a_step(n) else None
        return None

    def add(self, mob, run_time: float = 1.0) -> Animation:
        """Write ``mob`` under the last line. Returns the animation."""
        whole, parts = self._whole_of(mob)
        if whole is not None:
            if getattr(whole, "_vtma_row", None) is not None or len(parts) < len(whole.submobjects):
                return self._add_parts(whole, parts, run_time)
            mob = whole  # all of it at once: an ordinary line
        self._prune()
        prev_line = self.items[-1] if self.items else None
        if prev_line is not None and self._continues(prev_line, mob):
            return self._continue_row(prev_line, mob, run_time)
        anims = self._slot(mob, run_time)
        if prev_line is not None and any(m is prev_line for m in self.items) and isinstance(prev_line, _SSMT) \
                and isinstance(mob, _SSMT) and _shared_parts(prev_line, mob) >= 2:
            src = self._geo(prev_line).copy()  # the step grows out of a copy of the one above, which stays
            show = TransformMatchingTex(src, mob, run_time=run_time)
        else:
            show = Write(mob, run_time=run_time) if isinstance(mob, _TEXTISH) \
                else FadeIn(mob, shift=UP * 0.2, run_time=run_time)
        return AnimationGroup(*anims, show) if anims else show

    _OPEN_END = ("=", "+", "-", "\\cdot", "\\times", "\\approx", "×", "·", "−")
    _GOES_ON = ("+", "\\cdot", "\\times", "×", "·")

    @staticmethod
    def _tail(row):
        ref = getattr(row, "_vtma_tail", None)
        tail = ref() if ref is not None else None
        return tail if tail is not None else row

    def _continues(self, row, mob) -> bool:
        """``work.add(M("\\hat y ="))``, then ``work.add(M("w_1 x_1"))``, ``work.add(M("+"))``: pieces of one formula
        written as the narration reaches them. A piece finishes the row above when that row is left open (it ends in
        "=", "+", "·" ...) or the piece goes on from it ("+ w_2 x_2"); a step that starts with "=" is a step of its
        own, under the one before."""
        if not isinstance(mob, (CMMath, _SSMT)) or not isinstance(self._tail(row), (CMMath, _SSMT)):
            return False
        on = {id(f) for m in self.scene.mobjects for f in m.get_family()}
        if id(row) not in on:
            return False
        a = (getattr(self._tail(row), "tex_string", "") or "").strip()
        b = (getattr(mob, "tex_string", "") or "").strip()
        return bool(a and b) and (a.endswith(self._OPEN_END) or b.startswith(self._GOES_ON))

    def _continue_row(self, row, mob, run_time: float) -> Animation:
        tail = self._tail(row)
        if self.k < 0.999:
            mob.scale(self.k)  # the same size as the row it finishes
        mob.next_to(tail, RIGHT, buff=0.15)
        mob.shift(UP * (tail.get_center()[1] - mob.get_center()[1]))
        mob._vtma_work = True
        self.scene._extend_step(mob, row)
        row._vtma_tail = weakref.ref(mob)
        if self.scene._probing():
            self.notes.append("a piece that finishes the step above was written on the same row, after it: write a "
                              "formula as one step, e.g. work.add(M(\"\\\\hat y\", \"=\", \"w_1 x_1\", \"+\", \"w_2 x_2\")), "
                              "and show its parts one by one with work.add(eq[0:2]), then work.add(eq[2:])")
        return Write(mob, run_time=run_time)

    def _whole_of(self, mob):
        """``eq[0:2]`` or ``eq[2]`` of an equation ``eq = M("L", "=", "2^2", "+", "2^2")``: (eq, its parts given)."""
        def whole(p):
            ref = getattr(p, "_vtma_eq", None)
            w = ref() if ref is not None else None
            return w if w is not None and w is not mob and any(p is q for q in w.submobjects) else None
        w = whole(mob)
        if w is not None:
            return w, [mob]
        subs = list(getattr(mob, "submobjects", []))
        if subs and type(mob) in (VGroup, Group) and (w := whole(subs[0])) is not None \
                and all(whole(p) is w for p in subs):
            return w, subs
        row = getattr(mob, "_vtma_row", None)
        if row is not None and any(m is row for m in self.items):  # the whole, after some of its parts
            return mob, list(mob.submobjects)
        return None, []

    def _add_parts(self, whole, parts, run_time: float) -> Animation:
        """Parts of one equation written one after another (``work.add(eq[0:2])``, then ``work.add(eq[2])``, as the
        narration reaches them) go on one row, each in its place, not on rows of their own. The row is laid out for
        the whole equation; a holder in the column collects the parts written so far (the equation itself is left
        as it is, so ``eq[3:5]`` still means what it did)."""
        self._prune()
        row = getattr(whole, "_vtma_row", None)
        anims, first = [], row is None or not any(m is row for m in self.items)
        if first:
            anims = self._slot(whole, run_time)
            row = VGroup()
            for k in ("_vtma_coming", "_vtma_work", "_vtma_home"):
                setattr(row, k, getattr(whole, k))
            row._vtma_whole_eq = weakref.ref(whole)
            whole._vtma_row = row
            self.items[self.items.index(whole) if any(m is whole for m in self.items) else -1] = row
        have = {id(p) for p in row.submobjects}
        new = [p for p in parts if id(p) not in have]
        keep = have | {id(p) for p in new}
        row.submobjects = [p for p in whole.submobjects if id(p) in keep]
        row._vtma_home = row.get_center().copy() if row.submobjects else None  # it grows: not moved by hand
        line = row
        if len(row.submobjects) == len(whole.submobjects):  # complete: the equation itself is the line from now on
            line = whole
            i = next((i for i, m in enumerate(self.items) if m is row), None)
            if i is not None:
                self.items[i] = whole
            for k in ("_vtma_coming", "_vtma_work"):
                setattr(whole, k, getattr(row, k, False))
            whole._vtma_home, whole._vtma_row = whole.get_center().copy(), None
            mobs = self.scene.mobjects
            j = next((j for j, m in enumerate(mobs) if m is row), None)
            if j is not None:  # (same parts, same picture: nothing changes on screen)
                mobs[j] = whole
        if not new:
            return AnimationGroup(*anims) if anims else Wait(0.05)
        show = Write(line, run_time=run_time) if first else AnimationGroup(*[Write(p) for p in new], run_time=run_time)
        return AnimationGroup(*anims, show) if anims else show

    def replace(self, i: int, new, run_time: float = 1.0) -> Animation:
        """Correct line ``i`` in place (a typo, not a new step: a new step goes under it with ``add``)."""
        old = self.items[i]
        fit(new, self.area[2] - self.area[0] - 0.4, 10)
        new.move_to([old.get_left()[0] + new.width / 2, old.get_center()[1], 0])
        new._vtma_work = True
        self.items[i] = new
        return TransformMatchingTex(old, new, run_time=run_time) if isinstance(old, _SSMT) and isinstance(new, _SSMT) \
            else ReplacementTransform(old, new, run_time=run_time)

    def clear(self, run_time: float = 0.6) -> Animation:
        """The calculation is done: every line leaves, and the next one starts at the top of the column. When the
        part writes the next step right after (a "clear" that only replaces the last step), the steps stay."""
        self._prune()
        mine = [m for m in self.items if not getattr(m, "_vtma_carried", False)]
        try:
            keep = bool(mine) and self._next_is_a_step()
        except Exception:  # the code cannot be read: do as asked
            keep = False
        if keep:
            if self.scene._probing():
                self.notes.append("work.clear() was followed by the next step, so the steps were kept: each step "
                                  "stays under the one before it until the calculation is done (then clear)")
            return Wait(run_time)
        items, self.items, self.k = self.items, [], 1.0
        rows = {id(m) for m in items}
        for m in self.scene.mobjects:  # the rest of a step, written beside it, leaves with it
            ref = getattr(m, "_vtma_ext_of", None)
            if ref is not None and ref() is not None and id(ref()) in rows:
                items.append(m)
        return AnimationGroup(*[FadeOut(m) for m in items], run_time=run_time) if items else Wait(0.05)


# --------------------------------------------------------------------------- ready-made teaching pictures
# Each one lays out its own labels (inside the picture, never on top of each other) and keeps them attached when a
# value changes, so the model only says what to show. They can be moved and scaled as a whole: methods that compute
# a point use the picture's current position.

def _num(v, color=INK, size: float = 34) -> Mobject:
    return M(_fmt(v), size=size, color=color)


def _keep_place(old: Mobject, new: Mobject) -> Mobject:
    return new.move_to(old.get_center())


class Network(VGroup):
    """A layered network (neurons as circles, weights as lines) with its values written in, e.g.
    ``Network([["x"], ["h"], ["y"]], edges={"w_1": ("x", "h"), "w_2": ("h", "y")},
              values={"x": 2, "h": 1.0, "y": 0.2, "w_1": 0.5, "w_2": 0.2},
              colors={"x": C.BLUE, "h": C.TEAL, "y": C.YELLOW, "w_1": C.GOLD, "w_2": C.GOLD})``.
    A node with a value shows the value inside and its name above; an edge shows "name = value" above its middle."""

    def __init__(self, layers, edges=None, values=None, colors=None, width: float = 7.5, height: float = 4.2,
                 radius: float | None = None, size: float = 34, **kw):
        super().__init__(**kw)
        self.values = dict(values or {})
        self.colors = dict(colors or {})
        self.size = size
        self.layers = [[str(n) for n in layer] for layer in layers]
        names = [n for layer in self.layers for n in layer]
        inside = [_num(self.values[n], size=size) for n in names if n in self.values]
        r = radius or max(0.42, max((m.width / 2 + 0.2 for m in inside), default=0.42))
        self.radius = r
        self.nodes, self.inner, self.names = {}, {}, {}
        nl = len(self.layers)
        for i, layer in enumerate(self.layers):
            x = -width / 2 + (width * i / (nl - 1) if nl > 1 else width / 2)
            for j, n in enumerate(layer):
                y = (height / 2 - height * (j + 0.5) / len(layer)) if len(layer) > 1 else 0.0
                col = self.colors.get(n, ACCENTS["blue"])
                circle = shaded(Circle(radius=r), col, fill=0.22).move_to([x, y, 0])
                self.nodes[n] = circle
                if n in self.values:
                    self.inner[n] = _num(self.values[n], size=size).move_to(circle)
                    self.names[n] = M(n, size=size, color=col).next_to(circle, UP, buff=0.14)
                else:
                    self.inner[n] = M(n, size=size, color=col).move_to(circle)
        self.edges, self.weights = {}, {}
        pairs = []
        if edges:
            for name, (a, b) in edges.items():
                pairs.append((str(name), str(a), str(b)))
        else:
            for i in range(nl - 1):
                for a in self.layers[i]:
                    for b in self.layers[i + 1]:
                        pairs.append((f"{a}->{b}", a, b))
        self._ends = {}
        for name, a, b in pairs:
            ca, cb = self.nodes[a], self.nodes[b]
            d = cb.get_center() - ca.get_center()
            u = d / max(np.linalg.norm(d), 1e-6)
            line = Line(ca.get_center() + u * r, cb.get_center() - u * r, stroke_width=3,
                        color=self.colors.get(name, MUTED))
            self.edges[name] = line
            self._ends[name] = (a, b)
            if name in self.values or not name.count("->"):
                self.weights[name] = self._weight_label(name)
        self.add(*self.edges.values(), *self.weights.values(), *self.nodes.values(), *self.inner.values(),
                 *self.names.values())
        self._tags: dict[str, list[Mobject]] = {}

    # --- parts ------------------------------------------------------------
    def _key(self, name) -> str:
        if isinstance(name, tuple):
            for k, ends in self._ends.items():
                if ends == tuple(str(x) for x in name):
                    return k
        name = str(name)
        if name in self.nodes or name in self.edges:
            return name

        def bare(x):  # "w_2", "w_{2}", "w2" and "W2" name the same weight
            return re.sub(r"[_{}\\\s]", "", str(x)).lower()
        same = [k for k in (*self.nodes, *self.edges) if bare(k) == bare(name)]
        if len(same) == 1:
            return same[0]
        raise KeyError(f'the network has no node or edge "{name}"; nodes: {", ".join(self.nodes)}; '
                       f'edges: {", ".join(self.edges)}')

    def node(self, name) -> VGroup:
        """The circle of a node with what is written in it."""
        k = self._key(name)
        return VGroup(self.nodes[k], self.inner[k])

    def edge(self, name) -> Line:
        return self.edges[self._key(name)]

    def value(self, name) -> Mobject:
        """The number shown for a node (inside it) or an edge (its label)."""
        k = self._key(name)
        return self.inner[k] if k in self.nodes else self.weights[k]

    def _normal(self, k: str) -> np.ndarray:
        line = self.edges[k]
        d = line.get_end() - line.get_start()
        n = np.array([-d[1], d[0], 0.0]) / max(np.linalg.norm(d), 1e-6)
        return n if n[1] >= 0 else -n  # the side above the line

    def _weight_label(self, k: str) -> Mobject:
        col = self.colors.get(k, ACCENTS["gold"])
        tex = f"{k} = {_fmt(self.values[k])}" if k in self.values else k
        lab = M(tex, size=self.size * 0.9, color=col)
        line = self.edges[k]
        n = self._normal(k)
        return lab.move_to(line.get_center() + n * (lab.height / 2 + 0.16) + np.array([0, 0, 0]))

    # --- changes ------------------------------------------------------------
    def set_value(self, name, value, color=None, run_time: float = 1.0) -> Animation:
        """Write a new value for a node or an edge in place. Returns the animation."""
        k = self._key(name)
        if isinstance(value, str) and value.count("=") == 1:  # set_value("x", "x = 2"): the name is shown already
            left, right = value.split("=")
            if re.sub(r"[\s{}\\_$]", "", left).lower() == re.sub(r"[\s{}\\_$]", "", str(k)).lower() and right.strip():
                value = right.strip()
        self.values[k] = value
        if k in self.nodes:
            old = self.inner[k]
            new = _num(value, color=color or INK, size=self.size).move_to(self.nodes[k])
            if k not in self.names:  # it showed its name: the name moves above, the value goes inside
                self.names[k] = M(k, size=self.size, color=self.colors.get(k, ACCENTS["blue"])).next_to(
                    self.nodes[k], UP, buff=0.14)
                self.inner[k] = new
                self.remove(old)
                self.add(new, self.names[k])
                return AnimationGroup(FadeOut(old), FadeIn(new), FadeIn(self.names[k]), run_time=run_time)
        else:
            old = self.weights.get(k)
            col = color or self.colors.get(k, ACCENTS["gold"])
            new = self._weight_label(k).set_color(col)
            if old is None:
                self.weights[k] = new
                self.add(new)
                return FadeIn(new, run_time=run_time)
        if any(x is old for x in self.submobjects):
            self.submobjects[[i for i, x in enumerate(self.submobjects) if x is old][0]] = new
        else:  # it was faded out earlier
            self.add(new)
        if k in self.nodes:
            self.inner[k] = new
        else:
            self.weights[k] = new
        return AnimationGroup(FadeOut(old, shift=UP * 0.15), FadeIn(new, shift=UP * 0.15), run_time=run_time)

    def set_opacity(self, opacity: float, family: bool = True):
        """Dim (0.3) or bring back (1) the whole network in its own look: the circles keep their light fill, so
        what is written in them stays readable (a full fill would hide a name written in the same colour)."""
        circles = {id(c) for c in self.nodes.values()}
        for m in self.submobjects:
            if id(m) in circles:
                m.set_fill(opacity=0.22 * opacity, family=False)
                m.set_stroke(opacity=opacity, family=False)
            else:
                m.set_opacity(opacity)
        return self

    def set_values(self, values: dict, run_time: float = 1.0) -> Animation:
        return AnimationGroup(*[self.set_value(k, v, run_time=run_time) for k, v in values.items()])

    def tag(self, name, text, color=INK, side=None, size: float = 32) -> Mobject:
        """A note attached to a node or an edge ("target = 1", "blame = -0.8"), outside the circles and lines: right of
        an output node, left of an input node, below a middle node, below an edge. Returns it; show it with Write."""
        k = self._key(name)
        echo = None if isinstance(text, Mobject) else self._echo(k, text)
        if echo is not None:
            return echo
        lab = text if isinstance(text, Mobject) else (M(text, size=size, color=color) if ("=" in text or "\\" in text
                                                      or "_" in text or "^" in text) else T(text, size=size * 0.75, color=color))
        lab._vtma_attached = True
        lab._vtma_owner = weakref.ref(self)
        others = self._tags.setdefault(k, [])
        if k in self.nodes:
            layer = next(i for i, layer in enumerate(self.layers) if k in layer)
            d = side if side is not None else (RIGHT if layer == len(self.layers) - 1 and len(self.layers) > 1
                                               else LEFT if layer == 0 and len(self.layers) > 1 else DOWN)
            anchor = VGroup(self.nodes[k], *others) if others else self.nodes[k]
            if others and side is None:
                d = DOWN
            lab.next_to(anchor, d, buff=0.25)
        else:
            line = self.edges[k]
            n = -self._normal(k)  # below the line: its name and value sit above
            base = others[-1].get_center() + n * (others[-1].height / 2 + 0.12) if others else line.get_center() + n * 0.16
            lab.move_to(base + n * (lab.height / 2))
            d = n
        # clear of the circles, lines, labels and the other notes: slide it further out until nothing is near
        taken = _occupied([self, *[t for ts in self._tags.values() for t in ts]], {id(f) for f in lab.get_family()})
        step = np.array(d, dtype=float) / max(np.linalg.norm(d), 1e-6) * 0.1
        for _ in range(20):
            if _clash(_mbox(lab), taken, 0.2) <= 1e-9:
                break
            lab.shift(step)
        others.append(lab)
        return lab

    def _shown(self, k):
        """The text that shows the value of a node (inside its circle) or an edge (its "w = 3" label), if any."""
        return (self.inner.get(k) if k in self.nodes else self.weights.get(k)) if k in self.values else None

    def _echo(self, k: str, text: str):
        """``tag("y", "y = 12")`` after ``set_value("y", 12)`` says again what the node shows already: a second
        "12" beside the node is clutter. The tag becomes the shown value itself (a copy on top of it that keeps
        following it), so FadeIn or Indicate on it light up the number in the node and nothing is drawn twice."""
        src = self._shown(k)
        if src is None or text.count("=") != 1:
            return None
        left, right = text.split("=")

        def norm(t):
            t = re.sub(r"\\(?:mathrm|text|mathbf)\{([^}]*)\}", r"\1", str(t))
            t = re.sub(r"[\s{}\\_$]", "", t).lower()
            try:
                return f"{float(t):g}"
            except ValueError:
                return t
        if norm(left) != norm(k) or norm(right) != norm(_fmt(self.values[k])):
            return None
        echo = src.copy()
        echo._vtma_attached, echo._vtma_echo = True, True
        echo._vtma_owner = weakref.ref(self)
        echo._vtma_src = src

        def follow(m):
            now = self._shown(k)
            if now is not None and (now is not m._vtma_src or np.linalg.norm(now.get_center() - m.get_center()) > 1e-3):
                m.become(now.copy())
                m._vtma_src = now
        echo.add_updater(follow)
        return echo

    # --- motion ---------------------------------------------------------------
    def _flash(self, names, color, run_time) -> Animation:
        anims = [ShowPassingFlash(self.edges[n].copy().set_stroke(color, width=8), time_width=0.5) for n in names]
        return LaggedStart(*anims, lag_ratio=0.6, run_time=run_time) if anims else Wait(0.05)

    def forward(self, color=ACCENTS["yellow"], run_time: float = 1.5, through=None) -> Animation:
        """A pulse along the edges from inputs to outputs (only the named edges if ``through`` is given)."""
        names = [self._key(n) for n in through] if through else list(self.edges)
        return self._flash(names, color, run_time)

    def backward(self, color=ACCENTS["red"], run_time: float = 1.5, through=None) -> Animation:
        """A pulse along the edges from outputs back to inputs: the blame flowing back."""
        names = [self._key(n) for n in through] if through else list(self.edges)
        flows = []
        for n in reversed(names):
            line = self.edges[n].copy().set_stroke(color, width=8)
            line.put_start_and_end_on(self.edges[n].get_end(), self.edges[n].get_start())
            flows.append(ShowPassingFlash(line, time_width=0.5))
        return LaggedStart(*flows, lag_ratio=0.6, run_time=run_time) if flows else Wait(0.05)

    def highlight(self, *names, color=ACCENTS["yellow"], run_time: float = 1.0) -> Animation:
        """Draw the eye to nodes or edges (the circle or the line only, so a value written at the same time shows)."""
        parts = [self.nodes[k] if (k := self._key(n)) in self.nodes else self.edge(n) for n in names]
        return AnimationGroup(*[Indicate(p, color=color, scale_factor=1.12) for p in parts], run_time=run_time)


def _axis_numbers(lo: float, hi: float, step: float, length: float, skip_zero: bool) -> list[float]:
    """Numbers for an axis, spaced so they read apart (about one per 0.9 units): a fine tick step such as 0.1 on a
    short axis would otherwise crowd twenty numbers into one unreadable row."""
    step = abs(float(step)) or 1.0
    room = max(2, int(length / 0.9) + 1)
    vals: list[float] = []
    for m in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):  # not 2.5: on a whole-number axis it would read "2"
        s = step * m
        first = np.ceil(lo / s - 1e-9) * s
        vals = [round(float(v), 9) for v in np.arange(first, hi + s * 1e-6, s)]
        if len(vals) <= room:
            break
    return [v for v in vals if not (skip_zero and abs(v) < 1e-9)]


class Plot(VGroup):
    """Axes with a curve: ``Plot(lambda x: (x - 1) ** 2, x_range=[-1, 3, 1], y_range=[0, 4, 1], x_label="w",
    y_label="L", color=C.YELLOW)``. Mark points on the curve, draw a tangent or the rise and run of a step."""

    def __init__(self, f=None, x_range=(-3, 3, 1), y_range=(0, 9, 1), x_label="x", y_label="y", color=ACCENTS["yellow"],
                 width: float = 6.0, height: float = 4.2, numbers: bool = True, **kw):
        given = kw.pop("axis_config", None) or {}  # Axes' own way of saying it
        numbers = bool(kw.pop("include_numbers", given.get("include_numbers", numbers)))
        for k in ("x_length", "y_length", "tips", "x_axis_config", "y_axis_config"):
            kw.pop(k, None)
        super().__init__(**kw)
        self.f = f
        self.curve_color = color
        x_range, y_range = (list(x_range) + [1])[:3], (list(y_range) + [1])[:3]
        both0 = x_range[0] <= 0 <= x_range[1] and y_range[0] <= 0 <= y_range[1]  # the zeros would meet at the corner
        self.axes = Axes(x_range=x_range, y_range=y_range, x_length=width, y_length=height, tips=False,
                         axis_config={"include_numbers": numbers, "font_size": 28, "color": MUTED, "stroke_width": 2,
                                      "line_to_number_buff": 0.18},
                         x_axis_config={"numbers_to_include": _axis_numbers(*x_range, width, both0)} if numbers else {},
                         y_axis_config={"numbers_to_include": _axis_numbers(*y_range, height, both0)} if numbers else {})
        self.add(self.axes)
        # axis names beyond the ends of the axes, clear of the end numbers (which sit under / left of the axes)
        self.x_label = M(x_label, size=34, color=MUTED).next_to(self.axes.x_axis.get_end(), RIGHT, buff=0.3)
        self.y_label = M(y_label, size=34, color=MUTED).next_to(self.axes.y_axis.get_end(), UP, buff=0.3)
        self.add(self.x_label, self.y_label)
        self.curve = None
        self._xs = np.linspace(x_range[0], x_range[1], 200)
        self._ys = None
        if f is not None:
            self.curve = self.axes.plot(f, x_range=[x_range[0], x_range[1]], color=color, stroke_width=4)
            self._ys = np.array([float(f(x)) for x in self._xs])
            self.add(self.curve)
        self._marks: list[Mobject] = []

    def at(self, x) -> float:
        """The curve's height at x."""
        if self.f is not None:
            return float(self.f(x))
        if self._ys is not None:
            return float(np.interp(x, self._xs, self._ys))
        return 0.0

    def c2p(self, x, y=None) -> np.ndarray:
        """The screen point of (x, y); y defaults to the curve's height at x."""
        return self.axes.c2p(x, self.at(x) if y is None else y)

    def _label_spot(self, lab, p, avoid=()) -> Mobject:
        """Beside ``p`` on the side where the label touches nothing the plot shows (curve, numbers, other marks)."""
        taken = _occupied([self, *self._marks, *avoid], {id(f) for f in lab.get_family()})
        ax = _mbox(self.axes)
        best, score = None, None
        for buff in (0.15, 0.35, 0.6):
            for d in (UR, UL, DR, DL, RIGHT, LEFT, UP, DOWN):
                lab.next_to(p, d, buff=buff)
                box = _mbox(lab)
                s = _clash(box, taken, 0.08) + 2 * _outside(box, (ax[0] - 0.6, ax[1] - 0.6, ax[2] + 0.6, ax[3] + 0.6))
                if score is None or s < score - 1e-9:
                    best, score = lab.get_center().copy(), s
            if score is not None and score <= 1e-9:
                break
        return lab.move_to(best)

    def dot(self, x, y=None, color=ACCENTS["yellow"], label=None, label_color=None, size: float = 32) -> VGroup:
        """A dot on the curve at x (or at (x, y)), with an optional label beside it on the side away from the curve."""
        p = self.c2p(x, y)
        d = Dot(p, radius=0.09, color=color)
        g = VGroup(d)
        if label is not None:
            lab = label if isinstance(label, Mobject) else M(label, size=size, color=label_color or color)
            self._label_spot(lab, d)
            g.add(lab)
        g._vtma_owner = weakref.ref(self)  # it leaves with the plot (Scene._orphans)
        self._marks.append(g)
        return g

    def move_dot(self, mark: VGroup, x, run_time: float = 1.5) -> Animation:
        """Slide a dot made by ``dot`` along the curve to x (its label goes along)."""
        start = self.axes.p2c(mark[0].get_center())[0]
        lab = mark[1] if len(mark) > 1 else None
        off = (lab.get_center() - mark[0].get_center()) if lab is not None else None

        def upd(m, a):
            xx = start + (x - start) * a
            m[0].move_to(self.c2p(xx))
            if off is not None:
                m[1].move_to(m[0].get_center() + off)
        return UpdateFromAlphaFunc(mark, upd, run_time=run_time)

    def tangent(self, x, length: float = 3.0, color=ACCENTS["green"]) -> Line:
        """The straight line touching the curve at x: its steepness is the slope there."""
        h = 1e-4
        k = (self.at(x + h) - self.at(x - h)) / (2 * h)
        p0, p1 = self.c2p(x - 1, self.at(x) - k), self.c2p(x + 1, self.at(x) + k)
        u = (p1 - p0) / max(np.linalg.norm(p1 - p0), 1e-6)
        c = self.c2p(x)
        return Line(c - u * length / 2, c + u * length / 2, color=color, stroke_width=4)

    def step(self, x, dx, color=ACCENTS["green"], labels=None, size: float = 30) -> VGroup:
        """The run (dx across) and rise (the change in height) of a step from x to x + dx, with optional labels
        such as ("\\Delta w", "\\Delta L")."""
        a, b = self.c2p(x), self.c2p(x + dx)
        corner = np.array([b[0], a[1], 0])
        run = Line(a, corner, color=color, stroke_width=3)
        rise = Line(corner, b, color=color, stroke_width=3)
        g = VGroup(run, rise)
        if labels:
            lr, ls = M(labels[0], size=size, color=color), M(labels[1], size=size, color=color)
            for lab, leg, sides in ((lr, run, (DOWN, UP)), (ls, rise, (RIGHT, LEFT))):
                taken = _occupied([self, g, *self._marks], {id(f) for f in lab.get_family()})
                spots = []
                for d in sides:
                    lab.next_to(leg, d, buff=0.12)
                    spots.append((_clash(_mbox(lab), taken, 0.06), lab.get_center().copy()))
                lab.move_to(min(spots, key=lambda t: t[0])[1])
                g.add(lab)
        return g

    def vline(self, x, color=MUTED) -> DashedLine:
        """A dashed line from the x axis up to the curve at x."""
        return DashedLine(self.c2p(x, 0), self.c2p(x), color=color, stroke_width=2)

    def hline(self, x, color=MUTED) -> DashedLine:
        """A dashed line from the y axis across to the curve at x."""
        return DashedLine(self.axes.c2p(self.axes.x_range[0], self.at(x)), self.c2p(x), color=color, stroke_width=2)

    def add_curve(self, f, color=ACCENTS["blue"], x_range=None) -> ParametricFunction:
        """Another curve on the same axes (returned, not shown: Create it)."""
        xr = x_range or [self.axes.x_range[0], self.axes.x_range[1]]
        return self.axes.plot(f, x_range=list(xr), color=color, stroke_width=4)


class ValueLine(VGroup):
    """A number line with named marks, for comparing values: ``ValueLine([0, 1.2, 0.2], marks={"y": (0.2, C.YELLOW),
    "t": (1, C.GREEN)})``. Names sit above the marks, numbers below; ``gap(a, b)`` braces the distance between two."""

    def __init__(self, x_range=(0, 1, 0.1), marks=None, length: float = 9.0, numbers: bool = True, size: float = 34, **kw):
        super().__init__(**kw)
        x_range = list(x_range) + [1] * (3 - len(x_range))
        shown = _axis_numbers(x_range[0], x_range[1], x_range[2], length, False) if numbers else None
        self.line = NumberLine(x_range=x_range, length=length, include_numbers=numbers, font_size=28,
                               color=MUTED, stroke_width=2, line_to_number_buff=0.2,
                               **({"numbers_to_include": shown} if numbers else {}))
        self.add(self.line)
        # room above the line for the names of marks added later, so a placed line keeps them on the board
        self.add(Line(self.line.get_left() + UP * 0.95, self.line.get_right() + UP * 0.95, stroke_opacity=0,
                      stroke_width=0))
        self.size = size
        self.marks: dict[str, VGroup] = {}
        for name, spec in (marks or {}).items():
            v, col = spec if isinstance(spec, (tuple, list)) else (spec, ACCENTS["yellow"])
            self.add(self.mark(name, v, col))

    def mark(self, name, value, color=ACCENTS["yellow"]) -> VGroup:
        """A named mark (returned; it is not added to the line: show it)."""
        p = self.line.n2p(value)
        tick = Line(p + DOWN * 0.22, p + UP * 0.22, color=color, stroke_width=5)
        dot = Dot(p, radius=0.1, color=color)
        lab = M(_mark_text(name, value), size=self.size, color=color).next_to(dot, UP, buff=0.3)
        # names of marks that are close together are stacked so they do not touch
        for other in self.marks.values():
            if abs(other[2].get_center()[0] - lab.get_center()[0]) < (other[2].width + lab.width) / 2 + 0.3 and \
                    abs(other[2].get_center()[1] - lab.get_center()[1]) < 0.5:
                lab.next_to(other[2], UP, buff=0.15).set_x(p[0])
        g = VGroup(tick, dot, lab)
        self.marks[str(name)] = g
        return g

    def gap(self, a, b, text=None, color=ACCENTS["red"]) -> VGroup:
        """A brace under the line between two marks, with an optional label under it."""
        pa, pb = self.marks[str(a)][1].get_center(), self.marks[str(b)][1].get_center()
        seg = Line(pa, pb)
        brace = Brace(seg, DOWN, color=color, buff=0.55)
        g = VGroup(brace)
        if text:
            g.add(M(text, size=self.size * 0.9, color=color).next_to(brace, DOWN, buff=0.12))
        return g

    def move_mark(self, name, value, run_time: float = 1.5) -> Animation:
        """Slide a mark to a new value; its number is rewritten."""
        g = self.marks[str(name)]
        p = self.line.n2p(value)
        col = g[1].get_color()
        new_lab = M(_mark_text(name, value), size=self.size, color=col).move_to(
            g[2].get_center() + (p - g[1].get_center()))
        return AnimationGroup(g[0].animate.move_to(p), g[1].animate.move_to(p), Transform(g[2], new_lab),
                              run_time=run_time)


    def set_value(self, value, name=None, color=ACCENTS["yellow"], run_time: float = 1.5) -> Animation:
        """Show a value on the line, like a slider: the mark moves there (or appears, the first time). With several
        marks, name the one to move. Returns the animation: self.play(line.set_value(5))."""
        if name is None and len(self.marks) == 1:
            name = next(iter(self.marks))
        if name is not None and str(name) in self.marks:
            return self.move_mark(name, value, run_time=run_time)
        g = self.mark("" if name is None else name, value, color)
        self.add(g)
        return FadeIn(g, run_time=run_time)


def _mark_text(name, value) -> str:
    return f"{name} = {_fmt(value)}" if str(name or "").strip() else _fmt(value)


def _drawable_piece(m) -> bool:
    """A piece of a picture brought back on its own: a bare Mobject (a holder that draws nothing) is left out, so
    ``VGroup(*self.mobjects)`` in the next part does not fail on it."""
    return isinstance(m, VMobject) or type(m) is not Mobject


def _share_text(v: float) -> str:
    """A share as a percentage that never reads as more exact than it is: 98%, 1.8%, 0.03%."""
    p = float(v) * 100
    if 99.5 <= abs(p) < 100 - 1e-9:  # 99.7% is not 100%: the point of such a share is the little left over
        return f"{p:.2f}".rstrip("0") if abs(p) >= 99.95 else f"{p:.1f}"
    if abs(p) >= 10 or abs(p - round(p)) < 1e-9:
        return f"{round(p):d}"
    if abs(p) >= 1:
        return f"{p:.1f}"
    return f"{p:.2g}"


def _word(text, size: float, color) -> Mobject:
    """A name as text, or as maths when it is a symbol ("K_1", "x^2", "q", "\\sigma")."""
    t = str(text)
    if re.search(r"[_^\\]", t) or re.fullmatch(r"[A-Za-z]\d*", t):
        return M(t, size=size, color=color)
    return T(t, size=size, color=color)


class Bars(VGroup):
    """Bars whose heights show values that change: ``Bars({"K_1": 0.64, "K_2": 0.03, "K_3": 0.09, "K_4": 0.24},
    percent=True)``. Each bar has its name under it and its value above it. ``set_values({...})`` grows and shrinks
    the bars and rewrites their numbers in one animation, so a height never disagrees with its number."""

    def __init__(self, values, colors=None, percent: bool = False, max_value=None, height: float = 3.0,
                 width: float = 0.8, gap: float = 0.5, color=ACCENTS["green"], size: float = 30, **kw):
        super().__init__(**kw)
        if not isinstance(values, dict):
            values = {str(i + 1): v for i, v in enumerate(values)}
        self.names = [str(k) for k in values]
        self.vals = {str(k): float(v) for k, v in values.items()}
        self.percent, self.size, self.bar_height = percent, size, height
        # given as 64 rather than 0.64: the whole set is in percent (0.03 next to 98.2 is 0.03%, not 3%)
        self._in_percent = bool(percent and any(v > 1.0 for v in self.vals.values()))
        if self._in_percent:
            self.vals = {k: v / 100 for k, v in self.vals.items()}
        self.max_value = float(max_value) if max_value else (1.0 if percent else
                                                              max([abs(v) for v in self.vals.values()] + [1e-9]))
        self.colors = {k: (colors or {}).get(k, color) for k in self.names}
        n = len(self.names)
        span = n * width + (n - 1) * gap
        self.base = Line(LEFT * (span / 2 + 0.25), RIGHT * (span / 2 + 0.25), color=MUTED, stroke_width=2)
        self._base_w0 = float(self.base.width)
        self.add(self.base)
        # room above the tallest possible bar for its number, so a placed picture keeps it on the board
        self.add(Line(LEFT * span / 2 + UP * (height + 0.6), RIGHT * span / 2 + UP * (height + 0.6),
                      stroke_opacity=0, stroke_width=0))
        self.bars, self.labels, self.tags = {}, {}, {}
        for i, k in enumerate(self.names):
            x = -span / 2 + width / 2 + i * (width + gap)
            bar = shaded(Rectangle(width=width, height=self._h(self.vals[k])), self.colors[k], fill=0.7, stroke=2)
            bar.move_to([x, 0, 0], aligned_edge=DOWN)
            self.bars[k] = bar
            self.labels[k] = self._label(k).next_to(bar, UP, buff=0.12)
            self.tags[k] = _word(k, size, MUTED).next_to(self.base, DOWN, buff=0.15).set_x(x)
            self.add(bar, self.labels[k], self.tags[k])

    def _h(self, v: float) -> float:
        return max(0.03, abs(v) / self.max_value * self.bar_height)

    def _label(self, k: str, color=None) -> Mobject:
        v = self.vals[k]
        tex = _share_text(v) + r"\%" if self.percent else _fmt(v)
        return M(tex, size=self.size, color=color or self.colors[k])

    def bar(self, name) -> Rectangle:
        return self.bars[str(name)]

    def value(self, name) -> Mobject:
        """The number shown above a bar."""
        return self.labels[str(name)]

    def set_values(self, values, run_time: float = 1.0) -> Animation:
        """New values for some or all bars (a dict, or a list in order): heights and numbers change together."""
        if not isinstance(values, dict):
            values = dict(zip(self.names, values))
        values = {str(k): float(v) for k, v in values.items()}
        # one unit for the whole set, as when the bars were made: 98.2, 1.8, 0.03 are all percents
        in_percent = self.percent and (getattr(self, "_in_percent", False) or any(v > 1.0 for v in values.values()))
        for k in values:
            if k not in self.bars:
                raise KeyError(f'the bars have no "{k}"; they are: {", ".join(self.names)}')
        for k, v in values.items():
            self.vals[k] = v / 100 if in_percent else v
        # a value past the top of the scale: the scale changes, so the tallest bar stays in the room the picture
        # was placed in instead of growing through what is above it
        top = max(abs(v) for v in self.vals.values())
        rescale = top > self.max_value * 1.0001
        if rescale:
            self.max_value = top
        shrink = self.base.width / getattr(self, "_base_w0", self.base.width)  # the picture as placed (fitted)
        anims = []
        for k in (self.names if rescale else list(values)):
            bar = self.bars[k]
            target = bar.copy().stretch_to_fit_height(self._h(self.vals[k]) * shrink)
            target.move_to(bar.get_bottom(), aligned_edge=DOWN)
            label = self._label(k)
            if shrink < 0.999:
                label.scale(shrink)
            label.next_to(target, UP, buff=0.12 * shrink)
            anims += [Transform(bar, target), Transform(self.labels[k], label)]
        return AnimationGroup(*anims, run_time=run_time)

    def set_value(self, name, value, run_time: float = 1.0) -> Animation:
        return self.set_values({name: value}, run_time=run_time)

    def highlight(self, *names, color=ACCENTS["yellow"], run_time: float = 1.0) -> Animation:
        return AnimationGroup(*[Indicate(self.bars[str(n)], color=color, scale_factor=1.08) for n in names],
                              run_time=run_time)


class Grid(VGroup):
    """A table of values with named rows and columns, so every number has an address:
    ``Grid([[0.9, 0.1], [0.2, 0.8]], rows=["fluffy", "blue"], cols=["creature", "forest"], col_title="queries")``.
    ``cell(r, c)`` is one cell (by name or index), ``set_value(r, c, v)`` rewrites one number in place,
    ``set_values(matrix)`` all of them, ``focus_col(c)`` / ``focus_row(r)`` dim the rest (``focus_col(None)`` lights
    everything again) and ``frame_col(c)`` / ``frame_row(r)`` return a frame to show around one. With ``dots=True``
    each value is a dot whose size shows it."""

    def __init__(self, values, rows=None, cols=None, row_title=None, col_title=None, colors=None, decimals: int = 2,
                 dots: bool = False, cell_h: float = 0.68, size: float = 28, **kw):
        super().__init__(**kw)
        self.table = [list(r) for r in values]
        nr, nc = len(self.table), max(len(r) for r in self.table)
        self.row_names = [str(x) for x in (rows or [str(i + 1) for i in range(nr)])]
        self.col_names = [str(x) for x in (cols or [str(j + 1) for j in range(nc)])]
        self.decimals, self.dots, self.size, self.colors = decimals, dots, size, dict(colors or {})
        self.vmax = max([abs(float(v)) for r in self.table for v in r if self._isnum(v)] + [1e-9])
        heads_r = [_word(n, size, self.colors.get(n, INK)) for n in self.row_names]
        heads_c = [_word(n, size, self.colors.get(n, INK)) for n in self.col_names]
        sample = [self._content(v) for r in self.table for v in r]
        cw = max([m.width for m in sample + heads_c] + [0.6]) + 0.35
        rw = max([m.width for m in heads_r] + [0.6]) + 0.4
        self.cell_w, self.cell_h = cw, cell_h
        width, height = rw + nc * cw, cell_h * (nr + 1)
        x0, y0 = -width / 2, height / 2
        self.cells: dict[tuple[int, int], Mobject] = {}
        self.boxes: dict[tuple[int, int], Rectangle] = {}
        self.row_heads, self.col_heads = [], []
        for j, h in enumerate(heads_c):
            h.move_to([x0 + rw + (j + 0.5) * cw, y0 - cell_h / 2, 0])
            self.col_heads.append(h)
        for i, h in enumerate(heads_r):
            h.move_to([x0 + rw - 0.2 - h.width / 2, y0 - (i + 1.5) * cell_h, 0])
            self.row_heads.append(h)
        lines = VGroup()
        for i in range(nr + 1):
            y = y0 - (i + 1) * cell_h
            lines.add(Line([x0 + rw - 0.1, y, 0], [x0 + width, y, 0], stroke_width=1.5, color=MUTED))
        for j in range(nc + 1):
            x = x0 + rw + j * cw
            lines.add(Line([x, y0 - cell_h + 0.05, 0], [x, y0 - height, 0], stroke_width=1.5, color=MUTED))
        self.lines = lines
        self.add(lines, *self.col_heads, *self.row_heads)
        for i in range(nr):
            for j in range(nc):
                center = np.array([x0 + rw + (j + 0.5) * cw, y0 - (i + 1.5) * cell_h, 0])
                box = Rectangle(width=cw, height=cell_h, stroke_width=0, fill_opacity=0).move_to(center)
                self.boxes[(i, j)] = box
                v = self.table[i][j] if j < len(self.table[i]) else ""
                self.cells[(i, j)] = self._content(v).move_to(center)
                self.add(box, self.cells[(i, j)])
        if col_title:
            self.col_title = T(str(col_title), size=size * 0.9, color=MUTED).next_to(VGroup(*self.col_heads), UP, buff=0.2)
            self.add(self.col_title)
        if row_title:
            self.row_title = T(str(row_title), size=size * 0.9, color=MUTED).move_to(
                [x0 + rw / 2, y0 - cell_h / 2, 0])
            self.add(self.row_title)

    @staticmethod
    def _isnum(v) -> bool:
        try:
            float(v)
            return not isinstance(v, bool)
        except (TypeError, ValueError):
            return False

    def _content(self, v, color=None) -> Mobject:
        if self.dots and self._isnum(v):
            r = max(0.03, (abs(float(v)) / self.vmax) ** 0.5 * min(self.cell_h, 0.9) * 0.42)
            return Dot(radius=r, color=color or (INK if float(v) >= 0 else ACCENTS["red"]))
        if self._isnum(v):
            f = float(v)
            tex = (f"{f:.{self.decimals}f}" if not float(f).is_integer() or isinstance(v, float) else str(int(f)))
            if f > 0 and isinstance(v, str) and v.strip().startswith("+"):
                tex = "+" + tex
            return M(tex, size=self.size, color=color or (INK if f >= 0 else ACCENTS["red"]))
        return _word(v, self.size, color or INK) if str(v).strip() else VectorizedPoint()

    def _index(self, which, names) -> int:
        if isinstance(which, int) and not isinstance(which, bool):
            return which
        w = str(which)
        if w in names:
            return names.index(w)
        raise KeyError(f'no row or column "{w}"; there are: {", ".join(names)}')

    def cell(self, r, c) -> Mobject:
        return self.cells[(self._index(r, self.row_names), self._index(c, self.col_names))]

    def row(self, r) -> VGroup:
        i = self._index(r, self.row_names)
        return VGroup(self.row_heads[i], *[self.cells[(i, j)] for j in range(len(self.col_names))])

    def col(self, c) -> VGroup:
        j = self._index(c, self.col_names)
        return VGroup(self.col_heads[j], *[self.cells[(i, j)] for i in range(len(self.row_names))])

    def set_value(self, r, c, value, color=None, run_time: float = 1.0) -> Animation:
        i, j = self._index(r, self.row_names), self._index(c, self.col_names)
        while len(self.table[i]) <= j:
            self.table[i].append("")
        self.table[i][j] = value
        old = self.cells[(i, j)]
        new = self._content(value, color).move_to(self.boxes[(i, j)])
        return Transform(old, new, run_time=run_time)

    def set_values(self, values, run_time: float = 1.0) -> Animation:
        return AnimationGroup(*[self.set_value(i, j, v, run_time=run_time) for i, r in enumerate(values)
                                for j, v in enumerate(r)])

    def _focus(self, keep: set, run_time: float) -> Animation:
        anims = [a for (i, j), m in self.cells.items()
                 if (a := _dimmed(m, 1 if (not keep or (i, j) in keep) else DIM)) is not None]
        return AnimationGroup(*anims, run_time=run_time) if anims else Wait(run_time)

    def focus_col(self, c, run_time: float = 0.8) -> Animation:
        """Dim every column but this one (None: light all again), the way 3Blue1Brown keeps the eye on one column."""
        if c is None:
            return self._focus(set(), run_time)
        j = self._index(c, self.col_names)
        return self._focus({(i, j) for i in range(len(self.row_names))}, run_time)

    def focus_row(self, r, run_time: float = 0.8) -> Animation:
        if r is None:
            return self._focus(set(), run_time)
        i = self._index(r, self.row_names)
        return self._focus({(i, j) for j in range(len(self.col_names))}, run_time)

    def _frame(self, group: VGroup, color) -> Mobject:
        fr = SurroundingRectangle(group, color=color, buff=0.06, stroke_width=3)
        fr._vtma_owner = weakref.ref(self)  # it leaves with the grid
        return fr

    def frame_col(self, c, color=ACCENTS["yellow"]) -> Mobject:
        """A frame around one column and its name (returned: show it with Create)."""
        return self._frame(self.col(c), color)

    def frame_row(self, r, color=ACCENTS["yellow"]) -> Mobject:
        return self._frame(self.row(r), color)


class VectorGrid(VGroup):
    """A coordinate grid for vectors and linear maps: ``grid = VectorGrid([-4, 4, 1], [-3, 3, 1])``,
    ``v = grid.vector([2, 1], C.YELLOW, "v")``, then ``self.play(grid.apply([[2, 0], [1, 1]], v))``."""

    def __init__(self, x_range=(-4, 4, 1), y_range=(-3, 3, 1), unit: float = 0.85, numbers: bool = False, **kw):
        super().__init__(**kw)
        self.plane = NumberPlane(x_range=list(x_range), y_range=list(y_range),
                                 x_length=unit * (x_range[1] - x_range[0]), y_length=unit * (y_range[1] - y_range[0]),
                                 background_line_style={"stroke_color": ACCENTS["blue"], "stroke_width": 1.5,
                                                        "stroke_opacity": 0.45},
                                 axis_config={"stroke_color": MUTED, "stroke_width": 2})
        self.add(self.plane)
        if numbers:
            self.add(self.plane.get_coordinate_labels(font_size=24))
        self._vectors: list[VGroup] = []

    def c2p(self, x, y) -> np.ndarray:
        return self.plane.c2p(x, y)

    def vector(self, xy, color=ACCENTS["yellow"], label=None, size: float = 36) -> VGroup:
        """An arrow from the origin to xy, with an optional label just past its tip (returned; show it)."""
        o, p = self.plane.c2p(0, 0), self.plane.c2p(*xy[:2])
        a = Arrow(o, p, buff=0, color=color, stroke_width=5, max_tip_length_to_length_ratio=0.2)
        g = VGroup(a)
        if label is not None:
            lab = label if isinstance(label, Mobject) else M(label, size=size, color=color)
            u = (p - o) / max(np.linalg.norm(p - o), 1e-6)
            lab.move_to(p + u * (0.25 + max(lab.width, lab.height) / 2))
            g.add(lab)
        self._vectors.append(g)
        return g

    def apply(self, matrix, *vectors, run_time: float = 2.5) -> Animation:
        """Apply the 2x2 ``matrix`` to the grid and the given vectors (labels ride along at the tips)."""
        mat = np.array(matrix, dtype=float)
        o = self.plane.c2p(0, 0)
        anims = [ApplyMatrix(mat, self.plane, about_point=o)]
        for v in vectors:
            anims.append(ApplyMatrix(mat, v[0], about_point=o))
            if len(v) > 1:
                tip = v[0].get_end()
                new_tip = o + np.append(mat @ (tip - o)[:2], 0)
                u = (new_tip - o) / max(np.linalg.norm(new_tip - o), 1e-6)
                anims.append(v[1].animate.move_to(new_tip + u * (0.25 + max(v[1].width, v[1].height) / 2)))
        return AnimationGroup(*anims, run_time=run_time)


def _cut_below(poly, cap: float) -> list:
    """The part of a flat polygon of 3D points that lies at or below the height ``cap`` (one clipping pass)."""
    out = []
    for k, p in enumerate(poly):
        q = poly[(k + 1) % len(poly)]
        p_in, q_in = p[2] <= cap, q[2] <= cap
        if p_in:
            out.append(np.array(p, dtype=float))
        if p_in != q_in:
            t = (cap - p[2]) / (q[2] - p[2])
            out.append(np.array(p, dtype=float) + t * (np.array(q, dtype=float) - np.array(p, dtype=float)))
    return out


class View3D(VGroup):
    """A 3D view drawn on the flat board (so labels and the layout check work as usual): axes, surfaces, points,
    arrows and paths in 3D, seen from a fixed angle that can be turned. ``v = View3D([-2, 2, 1], [-2, 2, 1],
    [0, 8, 2], labels=("w_1", "w_2", "L"))``, ``surf = v.surface(lambda x, y: x**2 + y**2)``,
    ``p = v.dot(1, 1)``, ``self.play(v.rotate_view(40))``."""

    def __init__(self, x_range=(-3, 3, 1), y_range=(-3, 3, 1), z_range=(0, 4, 1), size: float = 5.0,
                 phi: float = 68, theta: float = -50, labels=("x", "y", "z"), equal: bool = False, grid: bool = True,
                 **kw):
        super().__init__(**kw)
        self.x_range, self.y_range, self.z_range = tuple(x_range), tuple(y_range), tuple(z_range)
        self.phi, self.theta = float(phi), float(theta)
        sx, sy, sz = (x_range[1] - x_range[0]), (y_range[1] - y_range[0]), (z_range[1] - z_range[0])
        self._u = size / max(sx, sy, 1e-6)
        self._uz = self._u if equal else size * 0.62 / max(sz, 1e-6)
        self._mid = np.array([(x_range[0] + x_range[1]) / 2, (y_range[0] + y_range[1]) / 2,
                              (z_range[0] + z_range[1]) / 2])
        self._ref = VGroup(Dot(ORIGIN, radius=0.01), Dot(RIGHT, radius=0.01)).set_opacity(0)
        self.add(self._ref)
        self._items: list[tuple[Mobject, str, tuple]] = []  # (drawn object, kind, data) redrawn when the view turns
        self._drawn_at = (np.array(self._ref[0].get_center()), 1.0)
        self._labels = labels
        self._grid = grid
        self.frame_lines = self._track(VGroup(), "axes", ())
        self.add(self.frame_lines)

    # --- projection -----------------------------------------------------------
    def _basis(self):
        ph, th = math.radians(self.phi), math.radians(self.theta)
        right = np.array([-math.sin(th), math.cos(th), 0.0])
        up = np.array([-math.cos(ph) * math.cos(th), -math.cos(ph) * math.sin(th), math.sin(ph)])
        cam = np.array([math.sin(ph) * math.cos(th), math.sin(ph) * math.sin(th), math.cos(ph)])
        return right, up, cam

    def _world(self, x, y, z) -> np.ndarray:
        return np.array([(x - self._mid[0]) * self._u, (y - self._mid[1]) * self._u, (z - self._mid[2]) * self._uz])

    def _raw(self, x, y, z):
        w = self._world(x, y, z)
        right, up, cam = self._basis()
        return np.array([w @ right, w @ up, 0.0]), float(w @ cam)

    def p(self, x, y, z) -> np.ndarray:
        """Where the 3D point (x, y, z) is drawn on the board."""
        o = self._ref[0].get_center()
        s = float(np.linalg.norm(self._ref[1].get_center() - o)) or 1.0
        return o + self._raw(x, y, z)[0] * s

    def c2p(self, x, y=None, z=None) -> np.ndarray:
        """The screen point of (x, y, z), as Axes.c2p; z defaults to the height of the surface there."""
        if y is None:
            x, y, *rest = list(x)
            z = rest[0] if rest else z
        z = self.z_at(x, y) if z is None else z
        out = self.p(x, y, z)
        asked = self.__dict__.setdefault("_asked", [])  # a point asked for may be where a dot is sent
        asked.append((out.copy(), (float(x), float(y), float(z))))
        del asked[:-8]
        return out

    coords_to_point = c2p

    def _scale(self) -> float:
        return float(np.linalg.norm(self._ref[1].get_center() - self._ref[0].get_center())) or 1.0

    # --- items ------------------------------------------------------------------
    def _track(self, mob: Mobject, kind: str, data: tuple, own: bool = True) -> Mobject:
        self._items.append((mob, kind, data))
        self._draw(mob, kind, data)
        _VIEW_OF[id(mob)] = weakref.ref(self)
        if kind not in ("axes", "surface", "sheet"):
            mob._vtma_attached = True  # at its 3D point: placing it anywhere else would leave the point unlabelled
        if not own:  # followed when the view turns, drawn by itself (a note put beside a dot)
            if getattr(mob, "_vtma_owner", None) is None:
                mob._vtma_owner = weakref.ref(self)
        elif kind != "axes":  # part of the view: it shows, moves and is saved with it; surfaces behind the rest
            if kind in ("surface", "sheet"):
                at = max((i + 1 for i, m in enumerate(self.submobjects) if m is self.frame_lines
                          or getattr(m, "_vtma_backdrop", False)), default=len(self.submobjects))
                self.submobjects.insert(at, mob)
            else:
                self.add(mob)
        return mob

    def _forget(self, mob) -> None:
        """``mob`` left the board or was replaced: the view no longer draws or moves it."""
        self._items = [it for it in self._items if it[0] is not mob]
        if any(m is mob for m in self.submobjects):
            self.remove(mob)
        _VIEW_OF.pop(id(mob), None)

    def _point_of(self, mob):
        return next((d[0] for m, k, d in self._items if m is mob and k in ("dot", "label", "near")), None)

    def follow(self, mob, target) -> None:
        """``mob`` (already placed beside ``target``, a dot or label of the view) keeps its place beside it when the
        view turns or the dot moves."""
        xyz = self._point_of(target)
        if xyz is not None and mob is not target:
            self._items = [it for it in self._items if it[0] is not mob]
            off = tuple(np.array(mob.get_center()) - self.p(*xyz))
            self._track(mob, "near", (tuple(xyz), off, self._scale()), own=False)

    def _make_near(self, xyz, off, scale):
        return self.p(*xyz) + np.array(off) * (self._scale() / max(scale, 1e-6))

    def refresh(self) -> None:
        """Redraw the items if the view was moved or scaled after they were made (they follow it)."""
        o, s = self._ref[0].get_center(), self._scale()
        if np.allclose(o, self._drawn_at[0], atol=1e-4) and abs(s - self._drawn_at[1]) < 1e-4:
            return
        self._drawn_at = (np.array(o), s)
        for mob, kind, data in self._items:
            if mob is not self.frame_lines:  # the frame lines moved with the view already
                self._draw(mob, kind, data)

    def _draw(self, mob: Mobject, kind: str, data: tuple) -> None:
        new = getattr(self, "_make_" + kind)(*data)
        if kind in ("dot", "label", "near"):
            mob.move_to(new)  # a dot or label keeps its own look; only its place follows the view
            return
        mob.become(new)
        if kind in ("surface", "sheet"):  # text may sit on a surface (with its dark outline): not a clash
            for f in mob.get_family():
                f._vtma_backdrop = True

    def _make_axes(self):
        (x0, x1, xs), (y0, y1, ys), (z0, z1, _zs) = self.x_range, self.y_range, self.z_range
        bx, by, bz = (min(max(0, x0), x1), min(max(0, y0), y1), min(max(0, z0), z1))
        g = VGroup()
        if self._grid:
            for x in np.arange(x0, x1 + 1e-9, xs):
                g.add(Line(self.p(x, y0, bz), self.p(x, y1, bz), stroke_width=1, color=MUTED, stroke_opacity=0.35))
            for y in np.arange(y0, y1 + 1e-9, ys):
                g.add(Line(self.p(x0, y, bz), self.p(x1, y, bz), stroke_width=1, color=MUTED, stroke_opacity=0.35))
        ends = [((x0, by, bz), (x1 + 0.12 * (x1 - x0), by, bz)), ((bx, y0, bz), (bx, y1 + 0.12 * (y1 - y0), bz)),
                ((bx, by, z0), (bx, by, z1 + 0.12 * (z1 - z0)))]
        centre = self.p(*self._mid)
        for (a, b), name in zip(ends, self._labels):
            pa, pb = self.p(*a), self.p(*b)
            g.add(Arrow(pa, pb, buff=0, stroke_width=2.5, color=MUTED, max_tip_length_to_length_ratio=0.06,
                        tip_length=0.18))
            if name:
                lab = M(name, size=34, color=MUTED)
                u = pb - centre
                u = u / max(np.linalg.norm(u), 1e-6)
                lab.move_to(pb + u * (0.2 + max(lab.width, lab.height) / 2))
                g.add(lab)
        return g

    def surface(self, f, color=ACCENTS["blue"], resolution: int = 18, opacity: float = 0.8, colors=None,
                x_range=None, y_range=None) -> VGroup:
        """The surface z = f(x, y) over the view's floor, shaded so its shape reads. Like everything a view draws, it
        is part of the view: it shows with it, or on its own with Create or FadeIn once the view is on screen.
        ``colors=[C.BLUE, C.YELLOW]`` colours it by height instead."""
        xr = x_range or self.x_range[:2]
        yr = y_range or self.y_range[:2]
        us, vs = np.linspace(xr[0], xr[1], resolution + 1), np.linspace(yr[0], yr[1], resolution + 1)
        zz = np.array([[float(f(x, y)) for x in us] for y in vs])
        self._last = (us, vs, zz)
        g = self._track(VGroup(), "surface", (us, vs, zz, color, tuple(colors) if colors else None, opacity))
        g._vtma_fn = ("surface", f, tuple(xr), tuple(yr), tuple(self._labels or ()))
        return g

    def parametric_surface(self, fn, u_range=(0, TAU), v_range=(0, PI), color=ACCENTS["blue"], resolution: int = 18,
                           opacity: float = 0.8) -> VGroup:
        """A surface given by fn(u, v) -> (x, y, z): a sphere, a torus, any curved sheet."""
        us = np.linspace(u_range[0], u_range[1], resolution + 1)
        vs = np.linspace(v_range[0], v_range[1], resolution + 1)
        pts = np.array([[np.array(fn(u, v), dtype=float) for u in us] for v in vs])
        return self._track(VGroup(), "sheet", (pts, color, opacity))

    def _faces(self, grid: np.ndarray, color, colors, opacity: float, cap: float | None = None) -> VGroup:
        """Quads of a grid of 3D points, back to front, lit from above the viewer. With ``cap``, the parts above that
        height are left out (a bowl cut off at the top of the view, as plots do), so it stays inside its axes."""
        right, up, cam = self._basis()
        light = (cam + np.array([0, 0, 1.0])) / np.linalg.norm(cam + np.array([0, 0, 1.0]))
        s = self._scale()
        o = self._ref[0].get_center()
        zs = grid[:, :, 2]
        zmin, zmax = float(zs.min()), float(zs.max())
        if cap is not None:
            zmax = min(zmax, cap)
        faces = []
        for i in range(grid.shape[0] - 1):
            for j in range(grid.shape[1] - 1):
                corners = [grid[i, j], grid[i, j + 1], grid[i + 1, j + 1], grid[i + 1, j]]
                if cap is not None and max(c[2] for c in corners) > cap:
                    corners = _cut_below(corners, cap)  # the part of the tile under the top of the view
                    if len(corners) < 3:
                        continue
                w = [self._world(*c) for c in corners]
                n = np.cross(w[1] - w[0], w[-1] - w[0])
                if np.linalg.norm(n) < 1e-9:
                    n = np.cross(w[2] - w[1], w[-1] - w[1])
                n = n / max(np.linalg.norm(n), 1e-9)
                if n @ cam < 0:
                    n = -n
                shade = 0.45 + 0.55 * max(0.0, float(n @ light))
                if colors:
                    t = (float(np.mean([c[2] for c in corners])) - zmin) / max(zmax - zmin, 1e-9)
                    base = interpolate_color(ManimColor(colors[0]), ManimColor(colors[-1]), t)
                else:
                    base = ManimColor(color)
                fill = interpolate_color(ManimColor(BG), base, shade)
                pts = [o + np.array([x @ right, x @ up, 0.0]) * s for x in w]
                depth = float(np.mean([x @ cam for x in w]))
                faces.append((depth, Polygon(*pts, fill_color=fill, fill_opacity=opacity, stroke_color=base,
                                             stroke_width=0.6, stroke_opacity=0.5)))
        faces.sort(key=lambda t: t[0])
        return VGroup(*[f for _d, f in faces])

    def _make_surface(self, us, vs, zz, color, colors, opacity):
        grid = np.array([[[u, v, zz[i, j]] for j, u in enumerate(us)] for i, v in enumerate(vs)])
        cap = float(self.z_range[1])
        if zz.max() > cap:  # cut at the top of the view: at one height all round, so the rim is one clean curve
            rim, lo = float(min(zz[0].min(), zz[-1].min(), zz[:, 0].min(), zz[:, -1].min())), float(zz.min())
            if lo < rim < cap and rim - lo >= 0.6 * (cap - lo):  # (not lobes where the corners stick out)
                cap = rim
        return self._faces(grid, color, colors, opacity, cap=cap)

    def _make_sheet(self, pts, color, opacity):
        return self._faces(pts, color, None, opacity)

    def z_at(self, x, y) -> float:
        """The height of the last surface at (x, y)."""
        us, vs, zz = getattr(self, "_last", (None, None, None))
        if us is None:
            return 0.0
        i = float(np.interp(y, vs, np.arange(len(vs))))
        j = float(np.interp(x, us, np.arange(len(us))))
        i0, j0 = min(int(i), len(vs) - 2), min(int(j), len(us) - 2)
        a, b = i - i0, j - j0
        return float((1 - a) * ((1 - b) * zz[i0, j0] + b * zz[i0, j0 + 1]) + a * ((1 - b) * zz[i0 + 1, j0]
                                                                                   + b * zz[i0 + 1, j0 + 1]))

    def _inside(self, call: str, *points) -> None:
        """A point outside the view's box is drawn off the view, often off the screen: say so where it is made."""
        names = [str(n) if n else a for n, a in zip(tuple(self._labels or ()) + (None,) * 3, "xyz")]
        for pt in points:
            for k, (v, rng) in enumerate(zip(pt, (self.x_range, self.y_range, self.z_range))):
                lo, hi = float(rng[0]), float(rng[1])
                slack = 0.05 * (hi - lo)
                if v is None or lo - slack <= float(v) <= hi + slack:
                    continue
                where = ", ".join(f"{float(c):g}" for c in pt if c is not None)
                if k == 2:
                    raise ValueError(f"{call}: the point ({where}) is at height {float(v):g}, outside this view's "
                                     f"{names[2]} range {lo:g}..{hi:g}: pick a point where the surface is lower, or "
                                     f"make the view taller (z_range=[{lo:g}, {float(v) * 1.2:.3g}, ...])")
                raise ValueError(f"{call}: the point ({where}) is outside this view, whose floor runs {names[0]} "
                                 f"{float(self.x_range[0]):g}..{float(self.x_range[1]):g} and {names[1]} "
                                 f"{float(self.y_range[0]):g}..{float(self.y_range[1]):g}: use a point inside it "
                                 "(a direction can be shown shorter: scale it down)")

    def dot(self, x, y, z=None, color=ACCENTS["yellow"], radius: float = 0.1) -> Dot:
        """A dot at (x, y, z); on the last surface when z is left out."""
        self._inside("v.dot", (x, y, None))
        z = self.z_at(x, y) if z is None else z
        self._inside("v.dot", (x, y, z))
        d = self._track(Dot(radius=radius, color=color), "dot", ((x, y, z),))
        d._vtma_fresh = True  # not shown yet: used as a place to move to, it is only a place
        return d

    def _make_dot(self, xyz):
        return self.p(*xyz)

    def axis_label(self, name) -> Mobject:
        """The name written at the end of an axis ("w_1", "L"), to point at it or light it up."""
        def bare(t):
            return re.sub(r"[_{}\\\s$]", "", str(t)).lower()
        fresh = self._make_axes()  # the drawn axes are a copy (become) that kept the shapes but not the names
        drawn = self.frame_lines.submobjects
        for i, f in enumerate(fresh.submobjects):
            if getattr(f, "tex_string", "") and bare(f.tex_string) == bare(name) and i < len(drawn) \
                    and len(fresh.submobjects) == len(drawn):
                return drawn[i]
        raise KeyError(f'the view has no axis named "{name}"; its axes are {", ".join(map(str, self._labels))}')

    def label(self, text, x=None, y=None, z=None, color=INK, side=UR, size: float = 32) -> Mobject:
        """A label beside the 3D point (x, y, z) that stays beside it when the view turns. With only a name, the
        name already written at the end of that axis."""
        if isinstance(x, (tuple, list, np.ndarray)) and y is None:  # label("A", (1, 2)) or label("A", (1, 2, 3))
            pt = list(x)
            x, y, z = pt[0], pt[1], (pt[2] if len(pt) > 2 else z)
        if x is None or y is None:
            try:
                return self.axis_label(text)
            except KeyError:
                raise TypeError(f'View3D.label needs the point it labels: v.label("{text}", x, y) (on the surface) or '
                                f'v.label("{text}", x, y, z); the names at the ends of the axes are '
                                f'v.axis_label(name) for {", ".join(map(str, self._labels))}') from None
        self._inside("v.label", (x, y, None))
        z = self.z_at(x, y) if z is None else z
        self._inside("v.label", (x, y, z))
        lab = text if isinstance(text, Mobject) else M(text, size=size, color=color)
        lab.set_stroke(BG, width=6, background=True)
        sd = tuple(float(v) for v in np.array(side, dtype=float))
        k = sum(1 for _m, kind, d in self._items if kind == "label" and np.allclose(d[0], (x, y, z)) and d[1] == sd)
        return self._track(lab, "label", ((x, y, z), sd, lab.width, lab.height, k))  # the k-th at this point

    def _make_label(self, xyz, side, w, h, k=0):
        d = np.array(side)
        at = self.p(*xyz) + d * (0.15 + np.array([w / 2, h / 2, 0]) * np.abs(np.sign(d)))
        return at + (UP if d[1] > 0 else DOWN) * k * (h + 0.12)  # labels of one point stack, never on each other

    def move_dot(self, dot, x, y, z=None, run_time: float = 1.5) -> Animation:
        """Slide a dot made with ``v.dot`` to (x, y, z), along the surface when it sits on it (z left out), with
        its labels: ``self.play(v.move_dot(ball, 1, 2))``."""
        i = next((j for j, (m, k, _d) in enumerate(self._items) if m is dot and k == "dot"), None)
        if i is None:
            raise ValueError("View3D.move_dot moves a dot made with v.dot(x, y): ball = v.dot(2, 2)")
        self._inside("v.move_dot", (x, y, None))
        x0, y0, z0 = self._items[i][2][0]
        on = z is None and abs(z0 - self.z_at(x0, y0)) < 1e-6
        z1 = self.z_at(x, y) if z is None else z
        self._inside("v.move_dot", (x, y, z1))
        riders = [m for m, k, d in self._items if k in ("label", "near") and np.allclose(d[0], (x0, y0, z0))]

        def upd(_m, a):
            xa, ya = x0 + (x - x0) * a, y0 + (y - y0) * a
            pt = (xa, ya, self.z_at(xa, ya) if on else z0 + (z1 - z0) * a)
            for j, (m, k, d) in enumerate(self._items):
                if m is dot or any(m is r for r in riders):
                    self._items[j] = (m, k, (pt, *d[1:]))
                    self._draw(m, k, self._items[j][2])
        return AnimationGroup(UpdateFromAlphaFunc(dot, upd), *[UpdateFromAlphaFunc(r, lambda _m, _a: None)
                                                               for r in riders], run_time=run_time)

    def arrow(self, a, b, color=ACCENTS["yellow"], stroke_width: float = 5) -> Arrow:
        """A 3D arrow from point a to point b, e.g. a step down the surface."""
        self._inside("v.arrow", tuple(a), tuple(b))
        return self._track(Arrow(ORIGIN, RIGHT), "arrow", (tuple(a), tuple(b), color, stroke_width))

    def _make_arrow(self, a, b, color, sw):
        return Arrow(self.p(*a), self.p(*b), buff=0, color=color, stroke_width=sw, max_tip_length_to_length_ratio=0.25)

    def vector(self, xyz, color=ACCENTS["yellow"]) -> Arrow:
        """An arrow from the origin to xyz."""
        return self.arrow((0, 0, 0), xyz, color)

    def path(self, points, color=ACCENTS["yellow"], stroke_width: float = 4, on_surface: bool = False) -> VMobject:
        """A line through 3D points (on the last surface when ``on_surface`` and the points are (x, y))."""
        self._inside("v.path", *[(q[0], q[1], None) for q in points])
        pts = [(p[0], p[1], self.z_at(p[0], p[1])) if on_surface or len(p) == 2 else tuple(p) for p in points]
        self._inside("v.path", *pts)
        return self._track(VMobject(), "path", (tuple(pts), color, stroke_width))

    def _make_path(self, pts, color, sw):
        return VMobject(stroke_color=color, stroke_width=sw).set_points_as_corners([self.p(*q) for q in pts])

    def drop(self, x, y, z=None, color=MUTED) -> DashedLine:
        """A dashed line from the floor straight up to the point above (x, y): how high the surface is there."""
        self._inside("v.drop", (x, y, None))
        z = self.z_at(x, y) if z is None else z
        self._inside("v.drop", (x, y, z))
        return self._track(DashedLine(ORIGIN, RIGHT), "drop", ((x, y, z), color))

    def _make_drop(self, xyz, color):
        base = min(max(0, self.z_range[0]), self.z_range[1])
        return DashedLine(self.p(xyz[0], xyz[1], base), self.p(*xyz), color=color, stroke_width=2.5)

    def rotate_view(self, theta: float = 40, phi: float = 0, run_time: float = 3.0) -> Animation:
        """Turn the view by ``theta`` degrees around the vertical (and tilt it by ``phi``), redrawing everything."""
        t0, p0 = self.theta, self.phi
        items = list(self._items)

        def upd(_m, a):
            self.theta, self.phi = t0 + theta * a, p0 + phi * a
            self._drawn_at = (np.array(self._ref[0].get_center()), self._scale())
            for mob, kind, data in items:
                self._draw(mob, kind, data)
        others = [mob for mob, _k, _d in items if mob is not self.frame_lines and _opacity(mob) >= 0.05]
        return AnimationGroup(UpdateFromAlphaFunc(self, upd), *[UpdateFromAlphaFunc(m, lambda _m, _a: None)
                                                                 for m in others], run_time=run_time)


_PICTURES = (Network, Plot, ValueLine, VectorGrid, View3D, Bars, Grid)


_MAKING = [0]  # how deep inside picture methods we are: only the outermost call is the model's own


def _report_unplayed(cls, *names) -> None:
    """``net.set_value("w_1", 2)`` on its own line returns an animation and changes nothing until it is played: the
    probe reports such a call instead of letting the line pass with nothing changed."""
    for n in names:
        f = getattr(cls, n)

        @functools.wraps(f)
        def made(self, *a, _f=f, _n=n, **k):
            _MAKING[0] += 1
            try:
                anim = _f(self, *a, **k)
            finally:
                _MAKING[0] -= 1
            scene = _ACTIVE_SCENE() if _ACTIVE_SCENE is not None else None
            if _MAKING[0] == 0 and scene is not None and isinstance(anim, Animation):
                try:
                    if scene._probing():
                        args = ", ".join([repr(x)[:24] for x in a] + [f"{key}={v!r}"[:24] for key, v in k.items()])
                        scene._made.append((anim, f"{type(self).__name__}.{_n}({args})"))
                except Exception:  # advice only
                    pass
            return anim
        setattr(cls, n, made)


_report_unplayed(Network, "set_value", "set_values", "highlight", "forward", "backward")
_report_unplayed(Plot, "move_dot")
_report_unplayed(ValueLine, "move_mark", "set_value")
_report_unplayed(VectorGrid, "apply")
_report_unplayed(Bars, "set_values", "set_value", "highlight")
_report_unplayed(Grid, "set_value", "set_values", "focus_col", "focus_row")
_report_unplayed(View3D, "rotate_view", "move_dot")


def _animate_as_itself(cls, *names) -> None:
    """``net.animate.set_value("w_2", 0.6)`` plays ``net.set_value("w_2", 0.6)``: these methods already return their
    animation, and through .animate Manim would morph a changed copy instead (the picture's own record of its values
    and labels then no longer matches what is drawn). Uses Manim's own hook for this (``_override_animate``)."""
    for n in names:
        def over(self, *a, anim_args=None, _n=n, **k):
            anim = getattr(self, _n)(*a, **k)
            if anim_args and "run_time" in anim_args:
                anim.run_time = anim_args["run_time"]
            return anim
        getattr(cls, n)._override_animate = over


_animate_as_itself(Network, "set_value", "set_values", "highlight", "forward", "backward")
_animate_as_itself(Plot, "move_dot")
_animate_as_itself(ValueLine, "move_mark", "set_value")
_animate_as_itself(VectorGrid, "apply")
_animate_as_itself(Bars, "set_values", "set_value", "highlight")
_animate_as_itself(Grid, "set_value", "set_values", "focus_col", "focus_row")
_animate_as_itself(View3D, "rotate_view", "move_dot")
_VIEW_OF: dict[int, "weakref.ref[View3D]"] = {}  # a View3D item -> its view, to follow the view when it moves


def _refresh_views(mobs) -> None:
    done = set()
    for m in mobs:
        v = m if isinstance(m, View3D) else (_VIEW_OF.get(id(m)) or (lambda: None))()
        if v is not None and id(v) not in done:
            done.add(id(v))
            v.refresh()


def _none():
    return None


def _bind(fn, obj):
    return types.MethodType(fn, obj)


class _BoardPickler(pickle.Pickler):
    """Saves the board for the next part. Anything that cannot come back in another run becomes None: a lambda or
    a function the scene defined (a curve's formula; the drawing keeps its points), a weak reference. A runtime
    function set on one object (an equation's own arrange) is saved as itself, bound to that object again."""

    def reducer_override(self, obj):
        if isinstance(obj, types.MethodType):
            fn = obj.__func__
            if globals().get(getattr(fn, "__name__", "")) is fn:
                return (_bind, (fn, obj.__self__))
            return NotImplemented
        if isinstance(obj, types.FunctionType):
            mod, qual = getattr(obj, "__module__", "") or "", getattr(obj, "__qualname__", "") or ""
            if "<" in qual or not (mod == __name__ or mod.split(".")[0] in ("manim", "numpy", "math", "builtins")):
                return (_none, ())
            return NotImplemented
        if isinstance(obj, weakref.ref):
            return (_none, ())
        return NotImplemented


class LessonScene(Scene):
    def setup(self):
        global _ACTIVE_SCENE
        _ACTIVE_SCENE = weakref.ref(self)  # for helpers made outside the scene, like a speech bubble
        self._made: list = []  # (animation, call) made by picture methods while the probed line plays
        self._played: set = set()  # ids of every animation played, groups and their parts
        self.camera.background_color = BG
        self._cue: int | None = None
        self._issues: dict[tuple[str, str], tuple[float, dict]] = {}
        # probe mode (the builder checks one narration line): what it measures while that line plays
        self._born: dict[int, int] = {}
        self._during: dict[tuple[str, str], tuple[float, dict]] = {}
        self._seen: set[str] = set()  # texts readable at some moment of the probed line
        self._plays = 0
        self._clashes: list[str] = []  # two animations on one object in one play: only the last one shows
        self._asked = self._given = 0.0
        self._names: dict = {}
        self._inherited: set | None = None  # problems already on screen when the checked line starts
        self._reserved: list = []  # placed by place()/beside() in this line, perhaps not shown yet
        self._work: Steps | None = None  # the lesson's working column (self.steps())
        self._pending: list = []  # room the working column makes for a line placed into it: played with the next play

    def _measure(self) -> None:
        """Record layout problems in the frame on screen now (first time each one shows up)."""
        try:
            for kind, subject, details in frame_issues([*self.mobjects, *self.foreground_mobjects]):
                self._issues.setdefault((kind, subject), (self.now(), details))
                if self._probing():
                    self._during.setdefault((kind, subject), (self.now(), details))
            if self._probing():  # what the viewer could read at some moment of the checked line
                self._seen.update(it["desc"] for it in _layout_items([*self.mobjects, *self.foreground_mobjects]))
        except Exception:  # the check is advice; never break a render on it
            pass

    def _issue_keys(self) -> set:
        """The problems on screen right now, as keys that survive renaming (see _ikey)."""
        mobs = [*self.mobjects, *self.foreground_mobjects]
        keys = set()
        try:
            keys |= {_ikey(k, s) for k, s, _ in frame_issues(mobs)}
            keys |= {_ikey(k, s) for k, s, _ in describe_screen(mobs, {}, self._born, [])[1]}
        except Exception:  # the check is advice
            pass
        return keys

    def _eye_jumps(self, step: int, mobs) -> list[str]:
        """A step of working written somewhere else than the working column: the viewer's eye has to hunt for it."""
        work = self._work
        if work is None or work.top is None:
            return []
        out = []
        for m in mobs:
            if self._born.get(id(m)) != step or getattr(m, "_vtma_work", False) or getattr(m, "_vtma_attached", False) \
                    or not _is_equation(m) or _opacity(m) < 0.05 or m.get_center()[0] >= work.area[0] - 0.3:
                continue
            t = getattr(m, "tex_string", None) or getattr(m, "text", None) or _row_text(m) or ""
            if not any(c.isdigit() for c in str(t)):
                continue
            desc = next((it["desc"] for it in _layout_items([m])), str(t))
            out.append(f'"{desc}" is a step of working written away from the working column on the right, so the eye '
                       "has to jump to find it: write it under the last step with work.add(...) (work = self.steps()), "
                       "or, if it is the value of something in the picture, put it beside that with self.beside(...)")
        return out

    def _probing(self) -> bool:
        return PROBE is not None and self._cue is not None and self._cue == PROBE.get("step")

    def _note_born(self) -> None:
        line = self._cue if self._cue is not None else 0
        for m in [*self.mobjects, *self.foreground_mobjects]:
            self._born.setdefault(id(m), line)
            for k in m.submobjects:
                self._born.setdefault(id(k), line)

    def _vtma_probe_names(self, names: dict) -> None:  # called by the builder's own last line, never by lesson code
        self._names = dict(names)
        if PROBE and PROBE.get("carry_out"):
            try:
                self._carry_out(self._names, PROBE["carry_out"])
            except Exception as exc:  # the next part then starts on an empty board
                print(f"vtma: could not keep the board for the next part: {exc}", file=sys.stderr)

    # --- one board for the whole lesson ---------------------------------------
    def _carry_out(self, names: dict, path: str) -> None:
        """Save the board for the next part: every named object on screen now, and every named teaching picture
        (Network, Plot, ...) even if it is not on screen, so a later part can bring it back exactly as it was."""
        mobs = [*self.mobjects, *self.foreground_mobjects]
        order = {id(m): i for i, m in enumerate(mobs)}
        on = {id(f) for m in mobs for f in m.get_family()}
        keep, info = {}, {}
        for n, v in names.items():
            if n == "self" or n.startswith("_") or not isinstance(v, Mobject) or not len(v.get_all_points()):
                continue
            shown = id(v) in on and _opacity(v) >= 0.05
            pieces = [] if shown else _shown_pieces(v, on)
            if pieces:  # shown piece by piece (FadeIn(net.node("x")), Create(net.edge("w_1"))): those pieces come back
                fam = {}
                for i, f in enumerate(v.get_family()):
                    fam.setdefault(id(f), i)
                keep[n], info[n] = v, {"shown": True, "pieces": [fam[id(p)] for p in pieces]}
            elif shown or isinstance(v, _PICTURES):
                keep[n], info[n] = v, {"shown": shown}
        for f in self._tuck_frames():  # a tucked picture's frame stays with it
            keep[f"__tuck_{f._vtma_tuck_frame}__"], info[f"__tuck_{f._vtma_tuck_frame}__"] = f, {"shown": True}
        work = self._work
        lines = [m for m in (work.items if work is not None else []) if id(m) in on and _opacity(m) >= 0.05]
        if lines:  # the working column goes on in the next part, in the same place
            keep["__column__"], info["__column__"] = Group(*lines), {"shown": True}
        covered: set[int] = set()  # a named part of a named object comes back as that part, not as a second copy
        for n in sorted(keep, key=lambda k: (id(keep[k]) not in order, -len(keep[k].get_family()))):
            v = keep[n]
            info[n]["top"] = info[n]["shown"] and id(v) not in covered
            info[n]["order"] = order.get(id(v), min((order.get(id(m), 10**6) for m in mobs
                                                       if id(v) in {id(f) for f in m.get_family()}), default=10**6))
            if info[n]["top"]:
                covered |= {id(f) for f in v.get_family()}
        snap = copy.deepcopy(keep)  # one copy for all, so shared parts stay shared
        for v in snap.values():
            for f in v.get_family():
                f.clear_updaters()
                for attr, val in list(vars(f).items()):
                    if isinstance(val, types.MethodType) and getattr(val.__func__, "__name__", "") in globals():
                        delattr(f, attr)  # a runtime method set on this object (an equation's arrange): set again on load
                        f._vtma_rebind = {**getattr(f, "_vtma_rebind", {}), attr: val.__func__.__name__}
                    elif isinstance(val, (types.FunctionType, types.LambdaType, types.MethodType, weakref.ref)):
                        setattr(f, attr, None)
        out = {}
        for n, v in snap.items():
            try:
                _BoardPickler(io.BytesIO()).dump(v)
            except Exception:  # something unusual inside it: it does not carry over
                continue
            out[n] = {"mob": v, **info[n]}
        if "__column__" in out:
            out["__column__"]["column"] = {"top": work.top, "area": list(work.area), "buff": work.buff, "k": work.k}
        with open(path, "wb") as fh:
            _BoardPickler(fh).dump(out)
        summary = [{"name": n, "kind": _kind(e["mob"]) if not isinstance(e["mob"], _PICTURES) else type(e["mob"]).__name__,
                    "shown": e["shown"], "top": e["top"]} for n, e in out.items() if not n.startswith("__")]
        if "__column__" in out:
            summary.append({"column": True, "lines": len(out["__column__"]["mob"].submobjects)})
        with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False)

    def carried(self, *names):
        """The board as the previous part left it (the builder writes this line before line 0): each named object
        comes back exactly as it was, on screen if it was on screen."""
        if getattr(self, "_board", None) is not None:  # asked again: the same objects, where the code has left them
            out = [self._board[n]["mob"] if n in self._board else VGroup() for n in names]
            return out[0] if len(out) == 1 else tuple(out)
        got = {}
        path = _SPEC.get("carry_in")
        if path and os.path.exists(path):
            try:
                with open(path, "rb") as fh:
                    got = pickle.load(fh)
            except Exception as exc:  # said out loud: the builder then starts this part on an empty board instead
                raise RuntimeError(f"the board the previous part left could not be restored ({exc})") from exc
        for e in got.values():
            for f in e["mob"].get_family():
                for attr, fn in (getattr(f, "_vtma_rebind", None) or {}).items():
                    if callable(globals().get(fn)):
                        setattr(f, attr, types.MethodType(globals()[fn], f))
        col = got.pop("__column__", None)
        frames = [got.pop(n)["mob"] for n in [k for k in got if k.startswith("__tuck_")]]
        self._board = got
        out = [got[n]["mob"] if n in got else VGroup() for n in names]
        for e in sorted((got[n] for n in names if n in got), key=lambda e: e.get("order", 0)):
            if e.get("top") and e.get("shown"):
                fam = e["mob"].get_family()
                self.add(*([fam[i] for i in e["pieces"] if i < len(fam) and _drawable_piece(fam[i])]
                           if e.get("pieces") else [e["mob"]]))
        tucked = {f._vtma_tucked["id"]: f for e in got.values() for f in e["mob"].get_family()
                  if getattr(f, "_vtma_tucked", None) is not None}
        for fr in frames:  # a picture tucked in the last part: still tucked, in its frame, with the room it left
            if fr._vtma_tuck_frame in tucked:
                fr._vtma_owner = weakref.ref(tucked[fr._vtma_tuck_frame])
                self.add(fr)
                self._tuck_area = tuple(fr._vtma_tuck_area)
                self._tuck_count = max(getattr(self, "_tuck_count", 0), fr._vtma_tuck_frame)
        if col is not None:  # the working column, where the last part left it: the next step goes under it
            meta = col.get("column") or {}
            work = self.steps(tuple(meta["area"]) if meta.get("area") else "side")
            work.items = list(col["mob"].submobjects)
            work.top, work.k = meta.get("top"), float(meta.get("k", 1.0))
            for m in work.items:
                m._vtma_work, m._vtma_coming, m._vtma_next = True, False, None
                m._vtma_carried = True  # the previous part's working
                self.add(m)
        return out[0] if len(out) == 1 else tuple(out)

    # --- placing things (the renderer works out where they fit) ------------------
    def _reserve(self, mob) -> None:
        self._reserved = [r for r in self._reserved if r is not mob] + [mob]

    def _taken_for(self, mob, also_skip=()) -> np.ndarray:
        on = [*self.mobjects, *self.foreground_mobjects]
        on_ids = {id(f) for m in on for f in m.get_family()}
        extra = [r for r in self._reserved if id(r) not in on_ids]
        skip = {id(f) for x in (mob, *also_skip) for f in x.get_family()}
        return _occupied([*on, *extra], skip)

    def beside(self, mob, target, side=None, buff: float = PLACE_GAP):
        """Put ``mob`` right next to ``target``: on ``side`` (RIGHT, LEFT, UP, DOWN, UR...) if nothing is in the way
        there, else on the nearest side that is free. Returns ``mob`` (not shown yet)."""
        if self._in_work(mob):  # a step of the working column stays in the column
            return mob
        mob._vtma_attached = True  # a label of something: it belongs beside it, not in the working column
        if isinstance(target, Mobject):
            mob._vtma_owner = weakref.ref(target)  # ... and goes when it goes
        try:
            got = self._beside(mob, target, side, buff)
            if self._in_work(target) and isinstance(mob, (CMMath, _SSMT)) \
                    and mob.get_left()[0] >= target.get_right()[0] - 0.05 \
                    and abs(mob.get_center()[1] - target.get_center()[1]) < 0.3:  # the rest of the step, on its row
                self._extend_step(mob, target)
            return got
        finally:
            try:  # beside a dot of a 3D view: it stays beside it when the view turns or the dot moves
                self._follow_view(mob, target)
            except Exception:  # a convenience
                pass

    def _beside(self, mob, target, side, buff):
        if isinstance(side, str):
            side = _SIDES.get(side.lower().strip())
        taken = self._taken_for(mob)
        order = ([np.array(side, dtype=float)] if side is not None else []) + [RIGHT, LEFT, DOWN, UP, UR, DR, UL, DL]
        if _slanted(target) and self._beside_line(mob, target, order, taken, buff):
            return mob
        best = None
        for extra in (0.0, 0.25, 0.6, 1.0):
            for d in order:
                mob.next_to(target, d, buff=buff + extra)
                box = _mbox(mob)
                cost = _clash(box, taken, 0.15) + 4 * _outside(box, REGIONS["full"])
                if cost <= 1e-9:
                    self._reserve(mob)
                    return mob
                if best is None or cost < best[0] - 1e-9:
                    best = (cost, mob.get_center().copy())
        mob.move_to(best[1])
        self._reserve(mob)
        return mob

    def _follow_view(self, mob, target) -> None:
        v = (_VIEW_OF.get(id(target)) or _none)()
        if v is not None:
            v.follow(mob, target)

    def _beside_line(self, mob, target, order, taken, buff) -> bool:
        """Beside a slanted line, arrow or curve: next to a point of the line itself (an end first, the end toward
        ``side``, then the middle), never across it. Beside its bounding box would leave the label far from it."""
        own = _occupied([target], {id(f) for f in mob.get_family()})
        both = np.vstack([taken, own]) if len(taken) else own
        pts = np.vstack([_outline(f) for f in target.family_members_with_points()])
        ends = sorted([pts[-1], pts[0]], key=lambda q: -float(np.dot(q[:2] - pts.mean(axis=0)[:2], order[0][:2])))
        anchors = ends + [pts[len(pts) // 2], pts[len(pts) // 4], pts[3 * len(pts) // 4]]
        for extra in (0.0, 0.2):
            for a in anchors:
                for d in order:
                    mob.next_to(a, d, buff=buff + extra)
                    box = _mbox(mob)
                    if _clash(box, both, 0.1) + 4 * _outside(box, REGIONS["full"]) <= 1e-9:
                        self._reserve(mob)
                        return True
        return False

    def _part_of_picture(self, mob) -> bool:
        """``mob`` is drawn by a picture (a surface of a View3D, a curve of a Plot, a node of a Network)."""
        if isinstance(mob, _PICTURES):
            return False
        view = _VIEW_OF.get(id(mob))
        if view is not None and view() is not None and any(m is mob for m in view().submobjects):
            return True
        return any(mob is not p and any(f is mob for f in p.get_family())
                   for p in self.mobjects if isinstance(p, _PICTURES))

    def place(self, mob, where="free", at=None, buff: float = PLACE_GAP):
        """Put ``mob`` where nothing is, inside a part of the board: "main" (the big picture, left 60%), "side"
        (right 40%: formulas and working), "left", "right", "top", "bottom", "center", "top left", "top right",
        "bottom left", "bottom right", "full", or "free" (the emptiest part). It is shrunk if it does not fit.
        ``at="top"`` (or "bottom", "left", "right") starts from that edge of the part, so things placed one after
        another stack up. An equation placed anywhere but the picture's half of the board ("main", "left", ...)
        is a step of working: it goes in the working column, under the step before it (an equation that belongs to the
        picture goes beside it, or in "main"). Returns ``mob`` (not shown yet)."""
        if (getattr(mob, "_vtma_attached", False) and np.linalg.norm(mob.get_center()) > 1e-6) or self._in_work(mob):
            self._reserve(mob)  # already beside what it belongs to (a picture's tag, beside(), arrow()), or a line
            return mob  # of the working column: it stays where it is
        if self._part_of_picture(mob):
            return mob  # a view's surface, a plot's curve: drawn where its picture has it, never pulled out of it
        if isinstance(where, str) and _is_equation(mob):
            key = " ".join(where.lower().replace("_", " ").replace("-", " ").split())
            if _REGION_ALIASES.get(key, key) in ("side", "right", "top right", "bottom right", "free", "top", "bottom",
                                                 "center", "full"):
                self._pending += self.steps()._slot(mob)
                return mob
            mob._vtma_main = True  # asked for in the picture's half: it belongs to the picture
        taken = self._taken_for(mob)
        w = self._work
        if w is not None and w.items:  # the rows the working column writes next stay free
            try:
                last = min(float(w._geo(m).get_bottom()[1]) for m in w.items)
                band = np.array([[w.area[0], max(w.area[1], last - 1.6), w.area[2], last]], dtype=float)
                taken = np.vstack([taken, band]) if len(taken) else band
            except Exception:  # a convenience
                pass
        area = None
        if where in (None, "free"):
            free = _free_areas(_used_grid(taken), 1)
            area = free[0] if free and (free[0][2] - free[0][0]) >= 1.5 else REGIONS["full"]
        else:
            area = _region(where)
        x0, y0, x1, y1 = area
        fit(mob, max(x1 - x0 - 0.2, 0.6), max(y1 - y0 - 0.2, 0.4))
        w, h = mob.width, mob.height
        ax, ay, wx, wy = (x0 + x1) / 2, (y0 + y1) / 2, 1.0, 1.0
        edge = str(at or "").lower()
        if edge.startswith("top"):
            ay, wx = y1 - h / 2 - 0.05, 3.0
        elif edge.startswith("bottom"):
            ay, wx = y0 + h / 2 + 0.05, 3.0
        elif edge.startswith("left"):
            ax, wy = x0 + w / 2 + 0.05, 3.0
        elif edge.startswith("right"):
            ax, wy = x1 - w / 2 - 0.05, 3.0
        xs = np.arange(x0 + w / 2 + 0.05, x1 - w / 2 - 0.05 + 1e-9, 0.1)
        ys = np.arange(y0 + h / 2 + 0.05, y1 - h / 2 - 0.05 + 1e-9, 0.1)
        xs = xs if len(xs) else np.array([(x0 + x1) / 2])
        ys = ys if len(ys) else np.array([(y0 + y1) / 2])
        gx, gy = np.meshgrid(xs, ys)
        cands = np.stack([gx.ravel(), gy.ravel()], axis=1)
        cands = cands[np.argsort((wx * (cands[:, 0] - ax)) ** 2 + (wy * (cands[:, 1] - ay)) ** 2, kind="stable")]
        best = None
        for cx, cy in cands:
            c = _clash((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), taken, buff)
            if c <= 1e-9:
                best = (0.0, cx, cy)
                break
            if best is None or c < best[0]:
                best = (c, cx, cy)
        if best[0] > 1e-9 and self._shrink_into_free(mob, area, taken, buff):
            return mob
        mob.move_to([float(best[1]), float(best[2]), 0])
        self._reserve(mob)
        return mob

    def _shrink_into_free(self, mob, area, taken, buff) -> bool:
        """No room at full size: the free part of the board nearest the asked part, with ``mob`` shrunk to fit it
        (never below half its size, or below a readable size for text). Landing on the picture is worse."""
        try:
            free = _free_areas(_used_grid(taken), 4)
        except Exception:
            return False
        x0, y0, x1, y1 = area

        def inside(r):  # how much of the free rectangle lies in the asked part of the board
            ix, iy = min(r[2], x1) - max(r[0], x0), min(r[3], y1) - max(r[1], y0)
            return max(ix, 0) * max(iy, 0)
        lo = 0.5
        if isinstance(mob, _TEXTISH):  # text stays readable; a picture's small print (tick numbers) is already small
            try:
                lo = max(lo, Steps._min_scale(None, [mob]))
            except Exception:
                pass
        w, h = mob.width, mob.height
        for r in sorted(free, key=lambda r: -inside(r)):
            f = min((r[2] - r[0] - 2 * buff) / max(w, 1e-6), (r[3] - r[1] - 2 * buff) / max(h, 1e-6), 1.0)
            if f < lo:
                continue
            box = ((r[0] + r[2]) / 2 - w * f / 2, (r[1] + r[3]) / 2 - h * f / 2,
                   (r[0] + r[2]) / 2 + w * f / 2, (r[1] + r[3]) / 2 + h * f / 2)
            if _clash(box, taken, buff * 0.5) > 1e-9:
                continue
            mob.scale(f).move_to([(r[0] + r[2]) / 2, (r[1] + r[3]) / 2, 0])
            self._reserve(mob)
            return True
        return False

    @staticmethod
    def _extend_step(mob, step) -> None:
        """``self.beside(rest, step, RIGHT)``: the rest of a step of working ("= 16" after "4 · 2 · 2"). It belongs to
        the step: it stays while the step stays (see _keep_step_parts), and moves with it when the column moves."""
        mob._vtma_ext_of = weakref.ref(step)
        off = mob.get_center() - step.get_center()

        def follow(m):
            st = m._vtma_ext_of()
            if st is not None:
                m.shift(st.get_center() + off - m.get_center())
        mob.add_updater(follow)

    def _in_work(self, mob) -> bool:
        return self._work is not None and any(m is mob for m in self._work.items)

    def keep_only(self, *keep, run_time: float = 0.6) -> Animation:
        """Fade out everything on screen except ``keep`` (and the groups they are part of, and the labels and arrows
        attached to them): clear the board for the next idea while the main picture stays."""
        ids = {id(f) for k in keep for f in k.get_family()}
        for m in [*self.mobjects, *self.foreground_mobjects]:  # a kept thing keeps its labels
            owners = [o() for o in (getattr(m, "_vtma_owner", None), getattr(m, "_vtma_owner2", None)) if o is not None]
            if owners and all(o is not None and id(o) in ids for o in owners):
                ids |= {id(f) for f in m.get_family()}
        gone = [m for m in [*self.mobjects, *self.foreground_mobjects]
                if not any(id(f) in ids for f in m.get_family()) and _opacity(m) >= 0.05]
        return AnimationGroup(*[FadeOut(m) for m in gone], run_time=run_time) if gone else Wait(0.05)

    def steps(self, where="side", buff: float = 0.35, align=LEFT) -> Steps:
        """The lesson's one working column: ``work = self.steps()``, then ``self.play(work.add(M(...)))``. Asked
        again (in a later line or part) it is the same column, so the working always goes in the same place."""
        if getattr(self, "_work", None) is None:
            wide = getattr(self, "_tuck_area", None)  # a picture is tucked: the column has the room it left
            where = wide if wide is not None and where in (None, "side") else where
            self._work = Steps(self, where if where is not None else "side", buff, align)
        return self._work

    # --- a picture kept in a corner while a long calculation needs the room -----------------
    TUCK_W, TUCK_H = 3.6, 2.5  # the largest thumbnail: about a quarter of the board's width

    def _tuck_frames(self) -> list:
        return [m for m in [*self.mobjects, *self.foreground_mobjects] if getattr(m, "_vtma_tuck_frame", None) is not None]

    def _tuck_group(self, mobs) -> list:
        """What a tuck takes: the objects named and the labels, notes and arrows that belong to them; with none
        named, everything on the picture's part of the board (not the working column, students or bubbles)."""
        on = [m for m in [*self.mobjects, *self.foreground_mobjects] if _opacity(m) >= 0.05 and len(m.get_all_points())]
        work = {id(f) for m in (self._work.items if self._work is not None else []) for f in m.get_family()}

        def skip(m):
            return id(m) in work or getattr(m, "_vtma_work", False) or isinstance(m, Student) \
                or getattr(m, "_vtma_bubble", False) or getattr(m, "_vtma_tuck_frame", None) is not None \
                or getattr(m, "_vtma_tucked", None) is not None
        if mobs:
            out = [m for m in mobs if isinstance(m, Mobject) and not skip(m)]
        else:
            edge = REGIONS["side"][0] - 0.15
            out = [m for m in on if not skip(m) and m.get_center()[0] < edge
                   and not (m.width > FW * 0.95 and m.height > FH * 0.95)]
        ids = {id(f) for k in out for f in k.get_family()}
        out = [m for m in out if not any(id(m) in {id(f) for f in o.get_family()} for o in out if o is not m)]
        grew = True
        while grew:  # a tucked thing takes its labels, notes and arrows with it
            grew = False
            for m in on:
                if id(m) in ids or skip(m):
                    continue
                owners = [r() for r in (getattr(m, "_vtma_owner", None), getattr(m, "_vtma_owner2", None)) if r is not None]
                if owners and all(o is not None and id(o) in ids for o in owners):
                    out.append(m)
                    ids |= {id(f) for f in m.get_family()}
                    grew = True
        return out

    def tuck(self, *mobs, corner=UL, run_time: float = 1.2) -> Animation:
        """Keep a picture in view while a long calculation needs the room, as 3Blue1Brown keeps a small copy of a
        scene on the side: the picture shrinks into a framed thumbnail in a corner of the board (UL, or DL), its
        labels and arrows with it, and the working column widens into the room it leaves. ``self.play(self.tuck(
        net))``; ``self.play(self.untuck(net))`` brings it back, as it is then, to where it was. With nothing named,
        everything on the picture's part of the board is tucked together. A second tuck goes beside the first."""
        group = self._tuck_group(list(mobs))
        if not group:
            return Wait(0.05)
        boxes = np.array([_mbox(m) for m in group], dtype=float)
        bx0, by0, bx1, by1 = boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()
        w, h = max(bx1 - bx0, 1e-6), max(by1 - by0, 1e-6)
        s = min(self.TUCK_W / w, self.TUCK_H / h, 1.0)
        pad = 0.18
        fw, fh = w * s + 2 * pad, h * s + 2 * pad
        x0, y0, x1, y1 = REGIONS["full"]
        frames = self._tuck_frames()
        down = float(np.array(corner, dtype=float)[1]) < 0
        if down:  # bottom left, above any thumbnail already there
            base = max([y0] + [float(f.get_top()[1]) + 0.25 for f in frames if f.get_center()[1] < 0])
            cy = base + fh / 2
        else:  # top left, under any thumbnail already there
            base = min([y1] + [float(f.get_bottom()[1]) - 0.25 for f in frames if f.get_center()[1] >= 0])
            cy = base - fh / 2
        at = np.array([x0 + fw / 2, cy, 0.0])
        home = np.array([(bx0 + bx1) / 2, (by0 + by1) / 2, 0.0])
        key = getattr(self, "_tuck_count", 0) + 1
        self._tuck_count = key
        anims = []
        for m in group:
            m._vtma_tucked = {"id": key, "s": float(s), "home": home.copy(), "at": at.copy()}
            m.generate_target()
            m.target.scale(s, about_point=home).shift(at - home)
            anims.append(_col_move(m, run_time))  # (a move the scene makes: not one to undo)
        frame = Rectangle(width=fw, height=fh, stroke_color=INK, stroke_width=2, stroke_opacity=0.7,
                          fill_opacity=0).move_to(at)
        frame._vtma_tuck_frame = key
        frame._vtma_owner = weakref.ref(group[0])  # it leaves when the picture leaves
        work = self._work
        prev = tuple(work.area) if work is not None else (getattr(self, "_tuck_area", None) or REGIONS["side"])
        right = max([float(frame.get_right()[0])] + [float(f.get_right()[0]) for f in frames])
        area = (min(prev[0], right + 0.35), prev[1], prev[2], prev[3])
        frame._vtma_tuck_area = area
        frame._vtma_tuck_prev = tuple(getattr(frames[0], "_vtma_tuck_prev", prev)) if frames else prev
        self._tuck_area = area
        if work is not None:
            anims += work._shift_to(area, run_time)
        self._reserve(frame)
        draw = Create(frame, rate_func=lambda t: smooth(min(1.0, max(0.0, 2 * t - 1))))  # once the picture is small
        return AnimationGroup(*anims, draw, run_time=run_time)

    def untuck(self, *mobs, run_time: float = 1.2) -> Animation:
        """Bring a tucked picture back, full size, to where it was (as it is now: values changed while it was tucked
        stay changed). With nothing named, every tucked picture comes back. The working column goes back to the
        right of the board."""
        on = [*self.mobjects, *self.foreground_mobjects]
        tucked = {id(f): f for m in on for f in m.get_family() if getattr(f, "_vtma_tucked", None) is not None}
        tucked.update({id(m): m for m in mobs if getattr(m, "_vtma_tucked", None) is not None})
        if mobs:
            fam = {id(f) for k in mobs for f in k.get_family()}
            keys = {m._vtma_tucked["id"] for i, m in tucked.items() if i in fam}
        else:
            keys = {m._vtma_tucked["id"] for m in tucked.values()}
        if not keys:
            return Wait(0.05)
        self._no_autotuck = True  # brought back on purpose: the runtime does not tuck it again in this part
        anims = []
        for m in tucked.values():
            info = m._vtma_tucked
            if info["id"] not in keys:
                continue
            del m._vtma_tucked
            m.generate_target()
            m.target.shift(info["home"] - info["at"]).scale(1 / info["s"], about_point=info["home"])
            anims.append(_col_move(m, run_time))
        frames = self._tuck_frames()
        leaving = [f for f in frames if f._vtma_tuck_frame in keys]
        rest = [f for f in frames if f._vtma_tuck_frame not in keys]
        anims += [FadeOut(f) for f in leaving]
        prev = tuple(getattr(leaving[0], "_vtma_tuck_prev", REGIONS["side"])) if leaving else tuple(REGIONS["side"])
        if rest:  # another picture is still tucked: the column keeps the room beside it
            right = max(float(f.get_right()[0]) for f in rest)
            area = (min(prev[0], right + 0.35), prev[1], prev[2], prev[3])
        else:
            area = prev
        self._tuck_area = area if rest else None
        if self._work is not None:
            anims += self._work._shift_to(area, run_time)
        return AnimationGroup(*anims, run_time=run_time)

    # --- narration timing -------------------------------------------------
    def now(self) -> float:
        return float(self.renderer.time)

    def start(self, i: int) -> float:
        if i < 0:
            return 0.0
        return LINES[i]["start"] if i < len(LINES) else DURATION

    def dur(self, i: int) -> float:
        """Spoken length of line i in seconds."""
        if 0 <= i < len(LINES):
            return max(0.3, LINES[i]["end"] - LINES[i]["start"])
        return 1.0

    def _limit(self) -> float | None:
        if self._cue is None:
            return None
        return self.start(self._cue + 1) - self.now()

    def until(self, t: float) -> None:
        dt = t - self.now()
        if dt > 1 / max(config.frame_rate, 1):
            Scene.wait(self, dt)

    def at(self, i: int, offset: float = 0.0) -> None:
        """Wait until narration line ``i`` begins (plus ``offset`` seconds)."""
        if i > 0 and self._cue is not None:
            try:
                self._make_way()
            except Exception:  # a repair: never stops the scene
                pass
        self._measure()
        self._note_born()
        if PROBE is not None and i == PROBE.get("step") and self._inherited is None:
            self._inherited = self._issue_keys()  # left by earlier lines: not this line's doing
        self.until(self.start(i) + offset)
        self._cue = min(i, len(LINES)) if i >= 0 else None
        self._reserved = []
        if self._work is not None:
            self._work._settle()
        for m in self.mobjects:  # a dot of a view made in an earlier line is a dot, not just a place
            if isinstance(m, View3D):
                for d, kind, _data in m._items:
                    if kind == "dot":
                        d._vtma_fresh = False

    def left(self) -> float:
        """Seconds left in the current line (until the next one starts)."""
        lim = self._limit()
        return max(0.0, lim if lim is not None else DURATION - self.now())

    # --- automatic sync -----------------------------------------------------
    def play(self, *args, **kwargs):
        lim = self._limit()
        rt = kwargs.get("run_time")
        if rt is None:
            rts = [getattr(a, "run_time", 1.0) for a in args if hasattr(a, "run_time")]
            rt = max(rts) if rts else 1.0
        given = rt
        if lim is not None and rt > lim:
            given = kwargs["run_time"] = max(lim, 0.25)
        try:
            moving = [m for a in args if isinstance(m := getattr(a, "mobject", None), Mobject)]
            for a in args:  # the parts of a group animation (AnimationGroup, LaggedStart)
                moving += [m for sub in getattr(a, "animations", []) if isinstance(m := getattr(sub, "mobject", None), Mobject)]
            _refresh_views(moving + list(self.mobjects))
            _aim_tails(moving + list(self.mobjects))
        except Exception:  # a cosmetic fix must never stop the scene
            pass
        try:  # `x.animate...` made into its animation once, here, so the check below sees what will play
            args = tuple(a if isinstance(a, Animation) else prepare_animation(a) for a in args)
        except Exception:  # Manim reports a wrong argument itself, in its own words
            pass
        try:
            args = _drop_inner_twins(args)
        except Exception:  # a convenience: never stops the scene
            pass
        try:
            args = self._keep_steps(args)
        except Exception:  # a convenience: never stops the scene
            pass
        try:
            args = _view_moves(args)
        except Exception:  # a convenience: never stops the scene
            pass
        try:
            self._sweep_into_column(args)
        except Exception:  # a convenience: never stops the scene
            pass
        if self._pending:  # room made in the working column for a line placed into it
            args, self._pending = (*self._pending, *args), []
        try:
            args = (*args, *self._orphans(args))
        except Exception:  # a convenience: never stops the scene
            pass
        try:
            self._hold_column(args)
            args = self._column_fades(args)
            self._hold_pictures(args)
            self._off_the_steps(args)
        except Exception:  # a convenience: never stops the scene
            pass
        try:
            stack = list(args)
            while stack:
                a = stack.pop()
                self._played.add(id(a))
                stack.extend(getattr(a, "animations", None) or [])
        except Exception:
            pass
        morphs = []
        try:
            morphs = _place_replacements(args, {id(f) for f in self.get_mobject_family_members()})
        except Exception:  # a convenience: never stops the scene
            morphs = []
        clash = None
        if self._probing():
            try:  # advice only: never stops the scene
                clash = _clashing(args)
            except Exception:
                clash = None
        result = super().play(*args, **kwargs)
        for src, tgt in morphs:  # it now looks like the target: it reads like it too (for the screen checks)
            _take_text(src, tgt)
        try:
            _views_after(args)
        except Exception:  # a convenience: never stops the scene
            pass
        if self._work is not None:
            shown = {id(f) for f in self.get_mobject_family_members()}
            for m in self._work.items:
                m._vtma_next = None
                m._vtma_home = m.get_center().copy()
                if id(m) in shown:
                    m._vtma_coming = False
        if self._probing():
            if clash and clash not in self._clashes:
                self._clashes.append(clash)
            if not getattr(self, "_quiet", False):  # the runtime's own repairs are not the model's plays
                if not all(isinstance(a, Wait) for a in args):  # a wait is time, not a visible change
                    self._plays += 1
                self._asked += float(rt)
                self._given += float(given)
            self._measure()
        return result

    def _arrow_through(self, it, whole) -> bool:
        """Whether an arrow is among what runs through the text of ``it``."""
        for m in self.mobjects:
            if m is whole or _opacity(m) < 0.2:
                continue
            arrows = [f for f in m.get_family() if isinstance(f, (Arrow, DoubleArrow, CurvedArrow, Vector))]
            if not arrows:
                continue
            for a in arrows:
                pts = _strokes([a])
                if not pts:
                    continue
                pts = np.vstack(pts)
                for x0, y0, x1, y1 in it["glyphs"]:
                    dx, dy = (x1 - x0) * 0.15, (y1 - y0) * 0.15
                    if ((pts[:, 0] > x0 + dx) & (pts[:, 0] < x1 - dx) & (pts[:, 1] > y0 + dy)
                            & (pts[:, 1] < y1 - dy)).any():
                        return True
        return False

    def _make_way(self, run_time: float = 0.4) -> None:
        """A label that a line, arrow or shape outline now runs through (bars grown into the title above them, an
        arrow drawn across a note) moves to the nearest free spot by itself at the end of the line, the way it is
        reported to the model: the slip a smaller model keeps making even when told the measured move. Only a label
        standing on its own moves (a picture's text, a step of the working column and the text inside a chip stay)."""
        mobs = [m for m in self.mobjects if _opacity(m) >= 0.05]
        issues = frame_issues(mobs)
        crossed = [it for kind, _d, it in issues if kind == "crossed" and it.get("mob") is not None]
        pairs = [(d["a"], d["b"]) for kind, _d, d in issues if kind == "overlap"]
        if not crossed and not pairs:
            return
        top = {}
        for m in self.mobjects:
            for f in m.get_family():
                top.setdefault(id(f), m)
        pics = {id(f) for m in self.mobjects if isinstance(m, _PICTURES) for f in m.get_family()}
        items = [it for it in _layout_items(mobs) if not it["tucked"]]
        strokes = _strokes(mobs)
        pts = np.vstack(strokes) if strokes else None
        z = {}
        for i, m in enumerate(self.mobjects):
            for f in m.get_family():
                z.setdefault(id(f), i)

        def movable(it):
            whole = top.get(id(it["mob"]))
            return whole is not None and id(it["mob"]) not in pics and not getattr(whole, "_vtma_work", False) \
                and not getattr(whole, "_vtma_bubble", False) and not isinstance(whole, Student)
        jobs = [(it, 3.0) for it in crossed]
        for a, b in pairs:  # two labels written over each other: the later one moves, a short way
            for p in [o for o in items if o["desc"] == a and o.get("mob") is not None]:
                for q in [o for o in items if o["desc"] == b and o.get("mob") is not None]:
                    pb, qb = p["box"], q["box"]
                    if p is q or min(pb[2], qb[2]) <= max(pb[0], qb[0]) or min(pb[3], qb[3]) <= max(pb[1], qb[1]) \
                            or not _glyphs_collide(p["glyphs"], q["glyphs"]):
                        continue
                    if top.get(id(p["mob"])) is top.get(id(q["mob"])):
                        continue  # one group: moving it would not part them (the report asks the model)
                    later, earlier = (p, q) if z.get(id(p["mob"]), 0) >= z.get(id(q["mob"]), 0) else (q, p)
                    jobs.append((later if movable(later) else earlier, 1.5))
        anims, moved = [], set()
        for it, reach in jobs:
            mob = it["mob"]
            whole = top.get(id(mob))
            if whole is None or id(whole) in moved or id(mob) in pics or getattr(whole, "_vtma_work", False) \
                    or getattr(whole, "_vtma_bubble", False) or isinstance(whole, Student):
                continue
            texts = [f for f in whole.get_family() if isinstance(f, (_RealText, MarkupText, CMMath, _SSMT))]
            shapes = [f for f in whole.get_family() if isinstance(f, VMobject) and len(f.points)
                      and not isinstance(f, (_RealText, MarkupText, CMMath, _SSMT, MathTexPart))
                      and not any(f in t.get_family() for t in texts)]
            if shapes:  # a chip or a box with its text: moving the text would take it out of its box
                continue
            if reach > 1.5 and self._arrow_through(it, whole):  # an arrow ending on its label points at it
                continue
            box = (whole.get_left()[0], whole.get_bottom()[1], whole.get_right()[0], whole.get_top()[1])
            own = {"box": box, "desc": it["desc"]}
            mine = [o for o in items if o.get("mob") is not None and top.get(id(o["mob"])) is whole]
            mv = _clear_move(own, [o for o in items if o not in mine], pts)
            if not mv or (mv[0] == "far" and mv[1] > reach):
                continue
            nb = mv[2]
            shift = np.array([(nb[0] + nb[2] - box[0] - box[2]) / 2, (nb[1] + nb[3] - box[1] - box[3]) / 2, 0.0])
            anims.append(whole.animate.shift(shift))
            moved.add(id(whole))
            items.append({"box": nb, "desc": it["desc"], "mob": None})  # the next label keeps clear of it
        if anims:
            self._quiet = True
            try:
                self.play(*anims, run_time=run_time)
            finally:
                self._quiet = False

    def _column_fades(self, args) -> tuple:
        """Steps of working stay on the board until the calculation is done, so the viewer can look back:
        - a step of this part faded out on its own (``FadeOut(step)``) stays where it is;
        - the previous part's working, which this part starts with, leaves all together as soon as any of it is
          faded out, and the lines of this part move up to the top of the column;
        - every line at once (``work.clear()``, ``self.keep_only(...)``) is a clear, as asked."""
        w = self._work
        if w is None:
            return args
        shown = {id(f) for f in self.get_mobject_family_members()}

        def gone(a):  # a line that already left (with the previous part's working): fading it would flash it back
            if isinstance(a, AnimationGroup):
                a.animations = [b for b in a.animations if not gone(b)]
                return not a.animations
            m = getattr(a, "mobject", None)
            return bool(getattr(a, "remover", False) and getattr(m, "_vtma_work", False) and id(m) not in shown)
        args = tuple(a for a in args if not gone(a)) or (Wait(0.05),)
        lines = [m for m in w.items if id(m) in shown and _opacity(m) >= 0.05]
        if not lines:
            return args
        args = self._keep_step_parts(args, lines)
        leaving = set()
        for a in _leaf_animations(args):
            if getattr(a, "remover", False) and isinstance(getattr(a, "mobject", None), Mobject):
                fam = {id(f) for f in a.mobject.get_family()}
                leaving |= {id(m) for m in lines if id(m) in fam}
        writing = any(getattr(m, "_vtma_coming", False) and id(m) not in shown for m in w.items)
        if not leaving or (len(leaving) == len(lines) and not writing):  # every line, and no next step: a clear
            return args
        old = [m for m in lines if getattr(m, "_vtma_carried", False)]
        go = {id(m) for m in old} if any(id(m) in leaving for m in old) else set()
        kept = [m for m in lines if id(m) in leaving and id(m) not in go]

        def keep(a):
            if isinstance(a, AnimationGroup):
                a.animations = [b for b in a.animations if keep(b)]
                return bool(a.animations)
            return not (getattr(a, "remover", False) and any(getattr(a, "mobject", None) is m for m in kept))
        out = [a for a in args if keep(a)]
        if go:
            rt = max([getattr(a, "run_time", 1.0) for a in out] or [1.0])
            out += [FadeOut(m, run_time=rt) for m in old if id(m) not in leaving]
            stay = [m for m in lines if id(m) not in go]
            if stay and w.top is not None:
                dy = w.top - Steps._geo(stay[0]).get_top()[1]
                if dy > 0.05:
                    for m in stay:
                        m.target = Steps._geo(m).copy().shift(UP * dy)
                        m._vtma_next = m.target
                    out += [_col_move(m, rt) for m in stay]
        if kept and self._probing():
            for m in kept:
                desc = next((it["desc"] for it in _layout_items([m])), "a step")
                w.notes.append(f'"{desc}" was faded out in the middle of the calculation, so it was kept: the steps '
                               "stay until the calculation is done, then self.play(work.clear()) takes them all")
        return tuple(out) if out else (Wait(0.05),)

    def _off_the_steps(self, args) -> None:
        """A new label put by hand on a step of the working (``label.next_to(step, UP)`` lands it on the step above)
        would hide the calculation: it goes to the nearest free place before it is drawn. Steps come first."""
        w = self._work
        if w is None or not w.items:
            return
        shown = {id(f) for f in self.get_mobject_family_members()}
        rows = [m for m in w.items if id(m) in shown]
        if not rows:
            return
        boxes = np.array([_mbox(m) for m in rows], dtype=float)
        pics = {id(f) for p in self.mobjects if isinstance(p, _PICTURES) for f in p.get_family()}
        for a in _leaf_animations(args):
            m = getattr(a, "mobject", None)
            if not isinstance(m, _TEXTISH) or id(m) in shown or id(m) in pics or getattr(m, "_vtma_work", False) \
                    or getattr(m, "_vtma_ext_of", None) is not None or any(m is r for r in w.items) \
                    or getattr(a, "remover", False) or not len(m.get_all_points()):
                continue
            if _clash(_mbox(m), boxes, 0.05) <= 1e-9:
                continue
            got = _clear_move({"box": _mbox(m), "desc": "\0"}, [], None, extra=list(map(tuple, self._taken_for(m))))
            if got is None:
                continue
            box = got[2]
            m.shift(np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 0.0]) - m.get_center())
            if self._probing():
                desc = next((it["desc"] for it in _layout_items([m])), "a label")
                w.notes.append(f'"{desc}" was put on a step of the working, so it went to the nearest free place: '
                               "a step is never covered (to name a step, put the name beside it, not on the one above)")

    def _keep_step_parts(self, args, lines) -> tuple:
        """A part of a step taken out of it (``FadeOut(step[6])``, ``ReplacementTransform(step[6], label)``, to show
        the result elsewhere) would leave a broken step in the column ("4 · 6 =" for "4 · 6 = 24"). The part stays,
        and a copy of it goes where it was sent (3Blue1Brown's TransformFromCopy)."""
        part_of = {}
        for line in lines:
            for f in line.get_family()[1:]:
                part_of[id(f)] = line
        by_id = {id(x): x for x in lines}
        for m in self.mobjects:  # the rest of a step written beside it (_extend_step) belongs to it too
            ref = getattr(m, "_vtma_ext_of", None)
            line = by_id.get(id(ref())) if ref is not None and ref() is not None else None
            if line is not None:
                for f in m.get_family():
                    part_of[id(f)] = line
        whole_out = set()
        for a in _leaf_animations(args):
            m = getattr(a, "mobject", None)
            if getattr(a, "remover", False) and isinstance(m, Mobject):
                fam = {id(f) for f in m.get_family()}
                whole_out |= {id(x) for x in lines if id(x) in fam}
        hit = []

        def fix(a):
            if isinstance(a, AnimationGroup):
                a.animations = [b for b in a.animations if fix(b)]
                return bool(a.animations)
            m = getattr(a, "mobject", None)
            line = part_of.get(id(m)) if isinstance(m, Mobject) else None
            if line is None or id(line) in whole_out:
                return True
            if getattr(a, "remover", False):  # faded out of its step: it stays
                hit.append(m)
                return False
            if isinstance(a, Transform) and getattr(a, "replace_mobject_with_target_in_scene", False):
                a.mobject = m.copy()  # a copy goes; the step keeps its part
                hit.append(m)
            return True
        out = tuple(a for a in args if fix(a))
        if hit and self._probing():
            for m in hit:
                desc = next((it["desc"] for it in _layout_items([m])), "a part")
                whole = next((it["desc"] for it in _layout_items([part_of[id(m)]])), "a step")
                self._work.notes.append(f'"{desc}" is part of the step "{whole}" and was taken out of it, so it was '
                                        "kept (a step with a part missing reads wrong): to show it elsewhere as well, "
                                        "use TransformFromCopy(step[k], label)")
        return out or (Wait(0.05),)

    def _hold_pictures(self, args) -> None:
        """A node, edge or label of a Network moved by hand (``net.node("x").animate.shift(DOWN)``) goes back: the
        picture lays out its own parts, and a moved node leaves its edges and names behind."""
        parts = {}
        for n in self.mobjects:
            if isinstance(n, Network):
                for sm in n.submobjects:
                    for f in sm.get_family():
                        parts[id(f)] = n
        moved = []
        for a in _leaf_animations(args):
            m = getattr(a, "mobject", None)
            if not isinstance(a, MoveToTarget) or getattr(a, "_vtma_col", False) or not isinstance(m, Mobject) \
                    or isinstance(m, Network):  # the whole picture may move
                continue
            if id(m) not in parts and not (m.submobjects and all(id(sm) in parts for sm in m.submobjects)):
                continue  # (net.node("x") is a new group of the circle and its value: still the picture's parts)
            tgt = getattr(a, "target_mobject", None)
            if isinstance(tgt, Mobject) and np.linalg.norm(tgt.get_center() - m.get_center()) > 0.05:
                tgt.shift(m.get_center() - tgt.get_center())
                moved.append(m)
        if moved and self._probing():  # (the column's notes are where the line's report collects such advice)
            self.steps().notes.append("a part of the Network was moved by hand, so the move was undone: the picture "
                                      "keeps its nodes, edges and names where it laid them out. To make room, move or "
                                      "shorten what you are adding, or move the whole picture (self.place(net, ...))")

    def _sweep_into_column(self, args) -> None:
        """An equation with numbers that comes onto the board by hand (``next_to``, ``to_edge``, ``shift``) on the
        working column's side of the board, or never placed at all, is a step of working: it goes into the column,
        under the step before it, so the eye finds every step in one place. One placed in the picture's half
        (``place(eq, "main")``) or beside something stays where it was put."""
        shown = {id(f) for f in self.get_mobject_family_members()}
        side = _region("side")
        going = self._work is not None and any(id(i) in shown for i in self._work.items)  # a calculation is on
        news = []
        for a in _leaf_animations(args):
            n = getattr(a, "target_mobject", None) if getattr(a, "replace_mobject_with_target_in_scene", False) \
                else getattr(a, "mobject", None)
            if isinstance(n, Mobject) and id(n) not in shown:
                news.append(n)
        for a in _leaf_animations(args):
            m = getattr(a, "mobject", None)
            if isinstance(a, Transform) and not getattr(a, "replace_mobject_with_target_in_scene", False):
                continue  # a Transform shows its target through the source, in the source's place
            if getattr(a, "replace_mobject_with_target_in_scene", False):
                m = getattr(a, "target_mobject", None)
            elif not a.is_introducer():
                continue
            if not isinstance(m, Mobject) or id(m) in shown or self._in_work(m) or getattr(m, "_vtma_main", False):
                continue
            calc = _is_calc(m)  # arithmetic on numbers goes to the column even as a label (under a brace, beside
            if not calc:        # a dot): the eye finds every step of working in one place
                if not _is_equation(m) or getattr(m, "_vtma_attached", False):
                    continue
                t = str(getattr(m, "tex_string", None) or getattr(m, "text", None) or _row_text(m) or "")
                unplaced = np.linalg.norm(m.get_center()) < 1e-6
                if not any(c.isdigit() for c in t) or not (unplaced or (going and m.get_center()[0] >= side[0] - 0.3)):
                    continue
                box = _mbox(m)
                if not unplaced and any(n is not m and not hasattr(n, "_vtma_remake") and len(n.get_all_points())
                                        and _box_gap(box, _mbox(n)) < 0.3 for n in news):
                    continue  # drawn together with something right beside it (a bar, a brace): they stay together
            elif getattr(m, "_vtma_attached", False):  # it no longer belongs to what it was put beside
                m._vtma_attached, m._vtma_owner, m._vtma_owner2 = False, None, None
                for v in self.mobjects:
                    if isinstance(v, View3D):
                        v._forget(m)
                if self._probing():
                    self.steps().notes.append(
                        f'"{tex_to_unicode(str(getattr(m, "tex_string", "")))[:40]}" is a calculation, so it was '
                        "written in the working column, not beside the picture: label a picture with a value or a "
                        "name (\"2\", \"gap\"), and write the working with work.add(...)")
            self._pending += self.steps()._slot(m)
            for n in news:  # an arrow to or from it points at its new place
                if hasattr(n, "_vtma_remake") and any(r is not None and r() is m for r in
                                                      (getattr(n, "_vtma_owner", None), getattr(n, "_vtma_owner2", None))):
                    _reaim(n)

    def _hold_column(self, args) -> None:
        """The working column keeps its lines where it wrote them, in order: a line moved by hand (``shift``,
        ``next_to``, ``move_to``, ``.animate...``) goes back, and the model is told how to point at a step instead.
        Moving steps apart to make room for an arrow scrambles their order, and the eye loses the calculation."""
        w = self._work
        if w is None or not w.items:
            return
        moved = []
        for m in w.items:  # moved without an animation
            h = getattr(m, "_vtma_home", None)
            if h is not None and getattr(m, "_vtma_next", None) is None and np.linalg.norm(m.get_center() - h) > 0.05:
                m.shift(h - m.get_center())
                moved.append(m)
        ids = {id(m) for m in w.items}
        for a in _leaf_animations(args):
            m = getattr(a, "mobject", None)
            if (not isinstance(a, MoveToTarget) or id(m) not in ids or getattr(a, "_vtma_col", False)
                    or getattr(m, "_vtma_next", None) is not None):
                continue
            tgt = getattr(a, "target_mobject", None)
            if isinstance(tgt, Mobject) and np.linalg.norm(tgt.get_center() - m.get_center()) > 0.05:
                tgt.shift(m.get_center() - tgt.get_center())  # its look may change, not its place
                moved.append(m)
        if moved and self._probing():
            for m in moved:
                desc = next((it["desc"] for it in _layout_items([m])), "a line")
                w.notes.append(f'"{desc}" is a line of the working column and was moved by hand, so the move was '
                               "undone: the column keeps every step where it wrote it, in order. To point at a step, "
                               "light it up (Indicate(step) or step.animate.set_color(...)); to go on, write the next "
                               "step under it with work.add(...)")

    def _orphans(self, args) -> list:
        """A label (beside), a picture's note (tag) or an arrow whose object leaves the board leaves with it: a
        "slope" left alone where its plot was, or an arrow pointing at nothing, means nothing to the viewer."""
        gone: set[int] = set()
        for a in _leaf_animations(args):
            if getattr(a, "remover", False) and isinstance(getattr(a, "mobject", None), Mobject):
                gone |= {id(f) for f in a.mobject.get_family()}
        if not gone:
            return []
        out = []
        for m in [*self.mobjects, *self.foreground_mobjects]:
            if id(m) in gone or _opacity(m) < 0.05:
                continue
            for ref in (getattr(m, "_vtma_owner", None), getattr(m, "_vtma_owner2", None)):
                o = ref() if ref is not None else None
                if o is not None and id(o) in gone:
                    out.append(FadeOut(m))
                    break
        return out

    def _keep_steps(self, args) -> tuple:
        """``ReplacementTransform(step1, step2)`` on a line of the working column would take the step away as the next
        one appears, so the viewer can never look back at it. Here a copy of it becomes the next step, which goes
        under it, and the step stays (3Blue1Brown's TransformFromCopy). A new value of the same name
        ("w_1 = 0.5" to "w_1 = 0.66") still changes in place."""
        work = self._work
        if work is None or not work.items:
            return args
        shown = {id(f) for f in self.get_mobject_family_members()}

        def index(m):
            return next((i for i, x in enumerate(work.items) if x is m), None)

        def step_target(src, tgt, replaces):
            """Where ``tgt`` goes: True if it is the next step under ``src``, False to leave the change alone."""
            i = index(src)
            result = _is_calc(src) and isinstance(tgt, (CMMath, _SSMT))  # "2 \cdot 3" turned into "6": a step too
            if i is None or not isinstance(tgt, Mobject) or tgt is src or not (_is_equation(tgt) or result) \
                    or getattr(tgt, "_vtma_attached", False) or id(tgt) in shown:
                return False
            if _value_update(src, tgt) or _restyle(src, tgt):  # a new value of the same name, or the same line in
                j = index(tgt)                                        # a new size or colour: in place of the old one
                if j is not None:
                    work.items.pop(j)
                    i = index(src)
                if replaces:  # the new one is the line on screen afterwards (a plain Transform keeps the old one)
                    work.items[i] = tgt
                    tgt._vtma_work = tgt._vtma_coming = True
                room = float(work.area[2]) - float(src.get_left()[0]) - 0.1
                if tgt.width > room > 0.5:  # a bigger size still fits the column
                    tgt.scale_to_fit_width(room)
                tgt.move_to(src.get_center()).align_to(src, LEFT)
                return False
            j = index(tgt)
            if j is None and np.linalg.norm(tgt.get_center()) < 1e-6:  # never placed: it goes under the last line
                self._pending += work._slot(tgt)
                j = index(tgt)
            return j is not None and j > i

        def swap(a, old, new):  # the animation moves ``new`` instead of ``old``, also inside groups
            if getattr(a, "mobject", None) is old:
                a.mobject = new
            for sub in getattr(a, "animations", None) or []:
                swap(sub, old, new)
            grp = getattr(a, "group", None)
            if isinstance(grp, Mobject) and any(m is old for m in grp.submobjects):
                grp.submobjects = [new if m is old else m for m in grp.submobjects]

        out = []
        for a in args:
            if isinstance(a, TransformMatchingAbstractBase):
                src, tgt = a.to_remove[0], a.to_add
                if step_target(src, tgt, True):
                    a = type(a)(src.copy(), tgt, run_time=a.run_time)
                out.append(a)
                continue
            for leaf in list(_leaf_animations([a])):
                if not isinstance(leaf, Transform) or isinstance(leaf, MoveToTarget):
                    continue
                src, tgt = leaf.mobject, getattr(leaf, "target_mobject", None)
                if step_target(src, tgt, getattr(leaf, "replace_mobject_with_target_in_scene", False)):
                    swap(a, src, src.copy())
                    leaf.replace_mobject_with_target_in_scene = True  # the new step is the one on screen after it
            out.append(a)
        return tuple(out)

    # Manim takes an object on screen apart when some of its parts are added or removed on their own (a FadeIn of a
    # new value inside a network, an Indicate of `VGroup(eq[0], eq[2])`, a FadeOut of one term of an equation): the
    # object is replaced on screen by its loose pieces, and then no longer moves, changes or carries over as one
    # thing. Here a part stays inside the object it belongs to.
    def _on_screen(self):
        tops = [*self.mobjects, *self.foreground_mobjects]
        return tops, {id(m) for m in tops}, {id(f) for m in tops for f in m.get_family()}

    def add(self, *mobjects):
        try:
            _refresh_views(mobjects)
            _aim_tails(mobjects)
            _note_looks(mobjects)
        except Exception:  # a cosmetic fix must never stop the scene
            pass
        _tops, top_ids, shown = self._on_screen()
        out = []

        def pick(m):
            parts_shown = any(id(f) in shown for f in m.get_family()[1:])
            if id(m) in top_ids or (id(m) not in shown and not parts_shown) or (len(m.points) and id(m) not in shown):
                out.append(m)  # on screen as a whole (comes to the front), new, or a drawing of its own
            elif id(m) not in shown:  # a new group of pieces, some already on screen: only the new pieces are added
                for c in m.submobjects:
                    pick(c)
            # else: a part of something on screen, shown with it already
        for m in mobjects:
            pick(m)
        return super().add(*out) if out else self

    def remove(self, *mobjects):
        tops, top_ids, shown = self._on_screen()
        loose = []

        def drop(m):
            parts_shown = any(id(f) in shown for f in m.get_family()[1:])
            if id(m) in top_ids or (id(m) not in shown and not parts_shown) or (len(m.points) and id(m) not in shown):
                loose.append(m)
            elif id(m) not in shown:
                for c in m.submobjects:
                    drop(c)
            else:  # a part of something on screen: an empty stand-in takes its place, so the rest stays whole and
                for top in tops:  # eq[2] is still eq[2]
                    for f in top.get_family():
                        for i, x in enumerate(f.submobjects):
                            if x is m:
                                f.submobjects[i] = VMobject()
        for m in mobjects:
            drop(m)
        return super().remove(*loose) if loose else self

    def add_mobjects_from_animations(self, animations) -> None:
        shown = {id(f) for f in self.get_mobject_family_members()}

        def walk(anims):
            for a in anims:
                if isinstance(a, AnimationGroup):  # its parts, not the group: the group would take objects apart
                    walk(a.animations)
                    continue
                mob = getattr(a, "mobject", None)
                if a.is_introducer() or mob is None or id(mob) in shown:
                    continue
                self.add(mob)
                shown.update(id(f) for f in mob.get_family())
        walk(animations)

    def wait(self, duration: float = 1.0, *args, **kwargs):
        lim = self._limit()
        if lim is not None:
            duration = min(duration, max(lim, 1 / max(config.frame_rate, 1)))
        if duration <= 0:
            return None
        for m in self.mobjects:  # a still frame runs no updaters: a tag that repeats a value follows it here too
            if getattr(m, "_vtma_echo", False) or getattr(m, "_vtma_ext_of", None) is not None:
                m.update()
        if duration >= 0.4 or self._probing():
            self._measure()
        return super().wait(duration, *args, **kwargs)

    # --- structure ------------------------------------------------------------
    def lesson(self):  # pragma: no cover - overridden by generated code
        raise NotImplementedError

    def construct(self):
        self._own_attrs = set(vars(self))  # Manim's own attributes, not the lesson's
        self.lesson()
        if PROBE is not None:
            self._probe_report()
            return
        try:
            self._make_way()
        except Exception:  # a repair: never stops the scene
            pass
        self._measure()
        self._cue = None
        self.until(DURATION + 0.05)
        try:
            with open(os.environ.get("VTMA_LAYOUT", "layout.json"), "w", encoding="utf-8") as fh:
                json.dump(describe_issues(self._issues), fh, ensure_ascii=False)
        except Exception:  # the check is advice; never break a render on it
            pass

    def _probe_report(self) -> None:
        """Probe mode: hold to the end of the checked line, then describe the screen and what went wrong."""
        step = int(PROBE.get("step", 0))
        if self._probing():
            try:
                self._make_way()
            except Exception:  # a repair: never stops the scene
                pass
            self._measure()
        line_end = self.start(step + 1)
        late = self.now() - line_end
        plays, asked, given = self._plays, self._asked, self._given
        self._note_born()
        self.until(line_end)
        mobs = [*self.mobjects, *self.foreground_mobjects]
        end: dict[tuple[str, str], tuple[float, dict]] = {}
        for kind, subject, details in frame_issues(mobs):
            end.setdefault((kind, subject), (self.now(), details))
        names, objs = _name_map(self._names, self)
        shown = {id(f) for m in mobs for f in m.get_family()}
        gone = sorted({n for i, n in names.items() if "[" not in n and "(" not in n and not n.startswith("self.")
                       and not any(id(f) in shown for f in objs[i].get_family())})
        screen, extra = describe_screen(_regroup(mobs, names, objs), names, self._born, gone)
        for kind, subject, details in extra:
            end.setdefault((kind, subject), (self.now(), details))
        # A picture is often built up over several lines: its size is advice here, not a problem to fix now.
        small = [v for k, v in end.items() if k[0] == "picture"]
        end = {k: v for k, v in end.items() if k[0] != "picture"}
        if small:
            screen += (f"\nNote: the drawings span {small[0][1]['share'] * 100:.0f}% of the frame so far. Once the main "
                       "picture is built it should fill about half to three quarters of the frame height.")
        # Problems left by earlier lines are reported apart and not counted against this line: otherwise the
        # cheapest "fix" for an old problem is to delete something the viewer still needs.
        inherited = self._inherited or set()
        old = {k: v for k, v in end.items() if _ikey(*k) in inherited}
        end = {k: v for k, v in end.items() if _ikey(*k) not in inherited}
        during = {k: v for k, v in self._during.items()
                  if k not in end and k not in old and _ikey(*k) not in inherited and k[0] != "picture"}
        timing = list(self._clashes)
        try:
            timing += self._eye_jumps(step, mobs)
        except Exception:  # the check is advice
            pass
        if self._work is not None:
            timing += [n for n in dict.fromkeys(self._work.notes)]
        for anim, call in self._made:
            if id(anim) not in self._played:
                timing.append(f"{call} was called but the animation it returns was never played, so nothing changed "
                              f"on screen: play it, e.g. self.play(x.{call.split('.', 1)[1]}) where x is the picture")
        dur = max(0.3, line_end - self.start(step))  # until the next line starts
        if plays == 0 and dur >= 1.5:
            timing.append("nothing moves or appears while this line is spoken: every line should visibly change "
                          "something on screen as it starts")
        # Squeezed animations land after the words they belong to (a comparison shown as the next line starts).
        if asked - given > 0.3 or late > 0.3:
            timing.append(f"the animations of this line ask for {asked:.1f} s in all, but the line lasts "
                          f"{dur:.1f} s, so the last ones were cut short and appear after the narration has moved "
                          "on: use fewer or shorter animations, the most important first (a line's run_times and "
                          "waits must add up to less than its length)")
        texts = []  # every text on screen in full (the description shortens long ones), for the on-screen check
        try:
            ticks = _axis_number_owners(mobs)
            axes: dict[int, list] = {}
            for it in _layout_items(mobs):
                x0, y0, x1, y1 = it["box"]
                owner = ticks.get(id(it["mob"]))
                if owner is not None:  # read as "a number line numbered 0 to 10", not as a row of loose numbers
                    axes.setdefault(id(owner), []).append((it["desc"], x0, y0, x1, y1))
                    continue
                texts.append([it["desc"], round(x0, 2), round(x1, 2), round(y0, 2), round(y1, 2)])
            for got in axes.values():
                texts.append([_numbered(d for d, *_ in got), round(min(g[1] for g in got), 2),
                              round(max(g[3] for g in got), 2), round(min(g[2] for g in got), 2),
                              round(max(g[4] for g in got), 2)])
            # listed last, each on a row of its own (a box far off the board: never joined to a text beside it)
            texts += [[g, 1000 + 10 * i, 1000 + 10 * i, -1000, -1000] for i, g in enumerate(_graph_values(mobs))]
        except Exception:  # the check is advice
            pass
        report = {
            "step": step, "screen": screen, "texts": texts,
            "problems": [re.sub(r"^at [\d.]+s: ", "", x) for x in describe_issues(end)],
            "inherited": [re.sub(r"^at [\d.]+s: ", "", x) for x in describe_issues(old)],
            "during": describe_issues(during), "timing": timing,
            "count": len(end) + len(during) + len(timing), "plays": plays,
            "asked": round(asked, 2), "given": round(given, 2), "late": round(late, 2),
            "seen": sorted(self._seen),
        }
        with open(PROBE.get("out", "probe.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)


import types as _types  # noqa: E402

__all__ = [n for n, v in list(globals().items())
           if not n.startswith("_") and not isinstance(v, _types.ModuleType)] + ["np", "math", "random"]
