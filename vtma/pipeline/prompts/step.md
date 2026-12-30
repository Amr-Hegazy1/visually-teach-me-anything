TASK: step

You are animating segment {seg_id} ("{seg_title}") of the lesson "{title}" one narration line at a time. The narration is already recorded, so each line's start time and length are fixed. Write the code for line {k} only. It is appended to the code so far and runs inside the same lesson() method: every variable defined so far can be used, moved, transformed or faded out.

<lesson_plan>
{plan_summary}
</lesson_plan>

<board_layout>
{layout}
</board_layout>

<narration_and_storyboard>
{script}
</narration_and_storyboard>

<code_so_far>
{code}
</code_so_far>

<screen_when_line_{k}_starts>
This was measured by running the code so far{image_note}.
{screen}
</screen_when_line_{k}_starts>
{problems_before}
## Now line {k}
Spoken: "{line}"
It starts at {start:.1f} s and lasts {dur:.1f} s.
Storyboard: {note}
{coming}

## How to write this line
- Begin with `self.at({k})`. Write only this line's code: do not repeat earlier code and do not call `self.at` for any other line.
- Time it to the words: the run_times and waits of this line must add up to less than {dur:.1f} s. Give every play an explicit run_time (usually 0.6 to 2 s) and let it breathe with a short `self.wait(...)`.
- Read the screen above first: build on what is there. The main picture stays where it is; change it in place (`set_value`, `highlight`, a colour) rather than drawing it again.
- Never compute positions (a measured move sent with a problem may be copied as it is). Put a new thing in a part of the board with `self.place(mob, "side", at="top")` (or "main", "free", ...), a label or value with `self.beside(label, obj, RIGHT)`, every step of a calculation with `work = self.steps()` and `self.play(work.add(M(...)))` (the lesson's one working column: each step goes under the last and stays there; never place a calculation anywhere else, and never turn a step into the next one), and an arrow with `arrow(a, b)` from the object it starts at to the object it points at. The renderer finds free room for each, so place things in the order they appear. If this line needs room that is not free, first clear what the narration is done with (`self.keep_only(...)` or `FadeOut`), in this same line. If a long calculation needs the room but the picture should stay in view, tuck it into a corner first (`self.play(self.tuck(picture))`).
- Use a ready-made picture (Network, Plot, ValueLine, Bars, Grid, View3D, VectorGrid) when the storyboard shows one: it lays out its own labels and keeps every number with its shape.
- One label per object, beside it; never on top of other text, lines or the picture.
- Every number on screen says what it is: keep its symbol or name with it ("L = 0.32", not a lone "0.32"), or give it an address (a cell of a `Grid` with named rows and columns, the top of its bar in `Bars`); when the name goes, the number goes too.
- Labels use the narration's own words, and a symbol appears only once the narration has said what it stands for: a label the narration has not said is reported. No em dashes or en dashes in text.
- Move something only when this line's narration says what is moving and why; never slide things to make room. To point at one part, dim the rest (`focus(picture, part)`, `grid.focus_col("creature")`) instead of removing it.
- Keep what later lines still need where it is, and leave room for what the storyboard brings next.
- Whatever this line's narration talks about stays on screen while it is spoken (highlight it if it helps): if the storyboard fades out a value or formula during the very line that names it or sums it up, keep it and let a later line clear it.
- Separate labels stay clearly apart, at least 0.4 units: a value set close beside another label on the same row reads as part of it ("h = 1.0 -0.8").
- Every formula on screen must be true exactly as written, also while it is built up: never chain different facts with "=" or tack a factor onto a finished equation, even if the storyboard says so; write each fact as its own equation instead.
- Use exactly the numbers, labels and formulas of the narration and storyboard (they were checked for accuracy) and the lesson's colours. Never change the example to make the drawing easier (another point, another value): if a point is hard to show, change the view (its ranges, its angle), not the numbers. Sizes: text 30 to 48, equations 44 to 72, nothing below 28.
- After this line runs, the screen is measured again (overlaps, lines or arrows through text, text hidden or off the frame, crowding, animations too long for the line). Get it right the first time.

{engine_api}
{attempt}
## Output format
Reply with only the code for line {k} inside <step></step>.
