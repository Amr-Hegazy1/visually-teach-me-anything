import pytest

from vtma.engines.safety import UnsafeCode, check_js, check_python

OK_PY = """
class Segment(LessonScene):
    def lesson(self):
        animation = Create(Circle())
        self.play(animation)
        self.remove(Circle())
"""


def test_python_allows_normal_scene():
    check_python(OK_PY)


@pytest.mark.parametrize("bad", [
    "import os",
    "import subprocess",
    "open('x')",
    "__import__('os')",
    "x = ().__class__",
    "np.load('x')",
    "config.media_dir = '/tmp'",
    "eval('1')",
    "getattr(self, 'x')",
])
def test_python_blocks_dangerous_code(bad):
    with pytest.raises(UnsafeCode):
        check_python(OK_PY + "\n" + bad + "\n")


def test_python_requires_segment_class():
    with pytest.raises(UnsafeCode):
        check_python("x = 1\n")


def test_js_allows_drawing():
    check_js("function draw(t){ dot(100, 100, 20, '#fff'); const top = 3; const locationX = 4 }")


@pytest.mark.parametrize("bad", ["fetch('http://x')", "new XMLHttpRequest()", "parent.postMessage(1)", "eval('1')",
                                 "new Function('x')", "setTimeout(f, 1)", "location.href = 'x'", "img.src = 'http://x'"])
def test_js_blocks_escape_hatches(bad):
    with pytest.raises(UnsafeCode):
        check_js("function draw(t){ " + bad + " }")
