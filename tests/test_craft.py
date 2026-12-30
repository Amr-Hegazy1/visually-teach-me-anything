"""What the viewer hears and reads agree: no em dashes, and no label the narration never says."""
from vtma.pipeline.lesson import unsaid_label
from vtma.pipeline.parse import parse_script, plain_dashes, plain_dashes_deep


def test_em_dashes_become_commas_in_what_is_said_and_shown():
    said = "Multiply every score by four\u2014every gap four times wider\u2014and the leader takes ninety-eight."
    assert plain_dashes(said) == "Multiply every score by four, every gap four times wider, and the leader takes ninety-eight."
    assert plain_dashes("one, one\u2014a score of two.") == "one, one, a score of two."
    assert plain_dashes("the idea - simple as it is - works") == "the idea, simple as it is, works"
    assert plain_dashes("pages 3\u20135") == "pages 3 to 5"
    assert plain_dashes("K1\u2013K4", spoken=False) == "K1-K4"
    for kept in ("minus-one stays", "x - y", "3 - 1 = 2", "well-known"):
        assert plain_dashes(kept) == kept


def test_a_script_and_a_plan_come_back_without_dashes():
    lines, _pauses, notes = parse_script("<narration>\n- Scores grow\u2014fast.\n> a bar\u2014green\u2014grows\n</narration>")
    assert lines == ["Scores grow, fast."]
    assert notes == ["a bar, green, grows"]
    plan = plain_dashes_deep({"title": "Attention \u2014 why divide?", "segments": [{"beats": ["a\u2014b"]}], "seconds": 40})
    assert plan == {"title": "Attention, why divide?", "segments": [{"beats": ["a, b"]}], "seconds": 40}


NOTATION = [{"symbol": "q", "meaning": "the query vector, what the current word is looking for"},
            {"symbol": "d", "meaning": "the number of entries in each vector"}]


def test_a_label_the_narration_never_says_is_reported():
    spoken = "A transformer that has learned nothing can still be sharp."
    got = unsaid_label(spoken, [], [["zero training", -4, -1, 1, 1.5], ["K1", -5, -4.5, 0, 0.3]], NOTATION)
    assert got and '"zero training"' in got and "K1" not in got
    # the narration's own words pass, a word met in another form passes, a short formula is left to the fact checks
    assert unsaid_label("The model has learned nothing yet.", [], [["learned nothing", 0, 1, 0, 1]], NOTATION) is None
    assert unsaid_label("The variance grows with d.", [], [["Var grows", 0, 1, 0, 1]], NOTATION) is None
    assert unsaid_label("Two.", [], [["sum = 2", 0, 1, 0, 1]], NOTATION) is None
    # what was already on screen before this line is not this line's doing
    assert unsaid_label(spoken, [["zero training", -4, -1, 1, 1.5]], [["zero training", -4, -1, 1, 1.5]], NOTATION) is None
    # a title is its own thing
    assert unsaid_label(spoken, [], [["Why divide by root d?", 0, 1, 0, 1]], NOTATION, ("Why divide by root d?",)) is None


def test_a_symbol_shown_before_the_narration_says_what_it_is_is_reported():
    got = unsaid_label("Attention is only blending.", [], [["q", 0, 0.2, 0, 0.3]], NOTATION)
    assert got and '"q"' in got and "query" in got
    assert unsaid_label("Each word sends out a query.", [], [["q", 0, 0.2, 0, 0.3]], NOTATION) is None
    assert unsaid_label("Call it q.", [], [["q", 0, 0.2, 0, 0.3]], NOTATION) is None
    assert unsaid_label("Nothing about it.", [], [["x", 0, 0.2, 0, 0.3]], NOTATION) is None  # not in the notation


def test_the_lines_of_one_bubble_read_as_one_text():
    spoken = "One key out of four already takes almost everything."
    rows = [["wait, it already cares", -5.06, -1.1, -1.44, -1.07], ["about exactly one?", -5.06, -1.66, -1.96, -1.58]]
    assert unsaid_label(spoken, [], rows, NOTATION) is None


class _Reply:
    supports_vision = False

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    async def complete(self, system, user, images=None, **kw):
        self.prompts.append(user)
        return self.reply


async def test_the_plan_check_sees_the_hook_and_fixes_it_with_the_example(mock_config):
    """The hook is checked against the example too: a hook about doubling over an example that quadruples is fixed."""
    from vtma.pipeline.lesson import Studio

    st = Studio()
    lesson = {"id": "plancheck", "log": []}
    st.dir("plancheck").mkdir(parents=True)
    plan = {"title": "Big scores", "hook": "Double the ratings \u2014 and the sharing breaks.",
            "board": "Sheet A: 3, 2, 1, 0. Sheet B: 12, 8, 4, 0.",
            "segments": [{"id": "s1", "example": "Sheet B is Sheet A times four.", "beats": ["A, then B"], "visual": "two sheets"}]}
    reply = ('<mistakes>- The hook says doubling, but Sheet B is four times Sheet A.</mistakes>\n```json\n'
             '{"hook": "Multiply the ratings by four \u2014 and the sharing breaks.", "board": "Sheet A: 3, 2, 1, 0. Sheet B: 12, 8, 4, 0.",'
             ' "parts": [{"id": "s1", "example": "Sheet B is Sheet A times four.", "beats": ["A, then B"], "visual": "two sheets"}]}\n```')
    llm = _Reply(reply)
    await st._check_plan(lesson, llm, plan)
    assert "Double the ratings" in llm.prompts[0] and '"hook"' in llm.prompts[0]
    assert plan["hook"] == "Multiply the ratings by four, and the sharing breaks."
    assert plan["board"] == "Sheet A: 3, 2, 1, 0. Sheet B: 12, 8, 4, 0."
    assert any("the hook" in e["msg"] for e in lesson["log"])
