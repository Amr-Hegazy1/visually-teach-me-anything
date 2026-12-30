TASK: screen_check

Segment {seg_id} ("{title}") of a lesson has been animated. Below is everything written on screen, line by line: for each narration line, the text and formulas that appear or change while it is spoken (things already on screen are not repeated), and those taken off the screen during it. Learners will copy these formulas into their notes, so check them like a strict teaching assistant.
{source_excerpt}{plan}
<screen_by_line>
{rows}
</screen_by_line>
{scope}
Check every formula, number and label exactly as written:
- it is a true statement as written: recompute every number, step by step, before you call it wrong (write the working in your fix); every "=" in a chain must hold; a factor tacked onto a finished equation ("a = 2 × b = 3") is a mistake even when each piece is right
- it agrees with the lesson's example: its inputs and results were checked when the lesson was planned, so a fix never changes them
- it agrees with the narration line it appears with and with the source: same numbers, symbols and signs. The narration is already recorded and was checked: when the screen disagrees with it, the screen is wrong, also when the screen is consistent with itself (a point, a value or a label drawn earlier with other numbers). Fix the screen to the narration's numbers, never the narration's numbers to the screen
- a graph (listed as "graph: ..." with a few of its values) that plots one of the lesson's formulas has that formula's values and shape: recompute two or three of them, allowing for a scale the screen states (such as "heights ×1/24"); a bowl must have its lowest point where the formula's minimum is. A sketch that stands for no formula (a hill in a story) is not checked. A "graph:" entry is how you see a plotted curve or surface, not text on screen: its fix names the formula to plot (and the axes), not words to write
- a label names the right thing, and a number on its own is not left where its meaning is unclear
- the screen supports what is said: a value or formula the line talks about, sums up or uses is on screen while it is spoken, not taken off during that very line

If everything is right, reply with exactly <ok/> and nothing else.

Otherwise reply with one block per line that needs a change, using the line numbers above:
<fix line="N">what is wrong, and exactly what should be written on screen instead</fix>
