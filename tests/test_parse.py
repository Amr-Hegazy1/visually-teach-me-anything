import pytest

from vtma.pipeline.parse import ParseError, extract_code, extract_json, extract_tag, parse_narration, parse_script


def test_extract_tag_and_unterminated():
    assert extract_tag("x <a>hello</a> y", "a") == "hello"
    assert extract_tag("<code>print(1)", "code").strip() == "print(1)"
    assert extract_tag("nothing", "a") is None


def test_parse_narration_pauses_and_markers():
    text = """<narration>
- First line.
1. Second line (pause 2)
(pause 1.5)
Narrator: Third line.
</narration>"""
    lines, pauses = parse_narration(text)
    assert lines == ["First line.", "Second line", "Third line."]
    assert pauses == [0.0, 3.5, 0.0]


def test_parse_narration_splits_long_lines():
    long = " ".join(["This sentence has exactly ten words in it, okay."] * 5)
    lines, pauses = parse_narration(f"<narration>\n- {long}\n</narration>")
    assert len(lines) > 1 and all(len(ln.split()) <= 40 for ln in lines)
    assert len(pauses) == len(lines)


def test_parse_narration_errors():
    with pytest.raises(ParseError):
        parse_narration("no block")
    with pytest.raises(ParseError):
        parse_narration("<narration>\n(pause 1)\n</narration>")


def test_extract_code_strips_fences():
    code = extract_code("<code>\n```python\nclass Segment(LessonScene):\n    pass\n```\n</code>")
    assert code.startswith("class Segment") and "```" not in code


def test_extract_json_variants():
    assert extract_json('Here:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('blah {"b": [1, 2]} trailing') == {"b": [1, 2]}
    with pytest.raises(ParseError):
        extract_json("no json here")


def test_a_storyboard_line_written_as_spoken_is_not_read_aloud():
    reply = """<narration>
- Nudging w one increases the loss by four.
> In the side column: "slope = 4" appears in blue.
- In the side column: "slope = 4" appears in blue.
> In the side column: "slope = 4" appears in blue.
- So the gradient is four, four.
> "gradient = [4, 4]" appears in yellow.
</narration>"""
    lines, pauses, notes = parse_script(reply)
    assert lines == ["Nudging w one increases the loss by four.", "So the gradient is four, four."]
    assert "slope = 4" in notes[0] and notes[1] == '"gradient = [4, 4]" appears in yellow.'
