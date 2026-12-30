TASK: fact_check

You wrote the segment below for a lesson. Before it is recorded, check it like a strict teaching assistant with the source open. Learners will trust every word and every number.

Segment: {title}
Goal: {goal}
{plan}{source_excerpt}
<narration>
{narration}
</narration>
{screen}
Check, one by one:
- every number and calculation, in the narration and in any text or equation shown on screen: recompute each one step by step
- every formula against the source: exponents, a "minus one", which quantity goes where, signs, indices, conditions
- every definition and claim against the source and well-established knowledge; a claim the source does not make must still be correct
- every formula exactly as it will be written on screen, at each moment it is built up: it must be a true statement as written. Chaining different facts with "=" or appending a factor to a finished equation ("dL/dy = -0.8 × dy/dh = 0.2") is a mistake even when each piece is right
- that the narration and the screen agree: the same numbers, symbols and names
- that it uses the lesson plan's example (when one is given above): its formula, inputs and results, not another one
- that every example is real, not just plausible: if it shows inputs, weights or parameters and the results, the results must actually follow from them (work it through). A matrix that "rearranges" or "rotates" must really be that kind of matrix, and a claimed symmetry must really leave the output unchanged. If you cannot make the numbers work, show the idea without fake numbers

If everything is right, reply with exactly <ok/> and nothing else.

Otherwise first list each mistake in one line inside <mistakes>...</mistakes>, then give the corrected segment in {blocks}, changing only what is wrong. Fix a broken example at its root: if results do not follow from the inputs, say (and show) the rule that makes them, e.g. "prediction = w_1 + w_2", and recompute every number after it from that rule. Never patch a mistake with a line that changes course ("wait, let's use a simpler measure instead"): rewrite the lines involved so the whole segment stays one consistent example. Keep the narration's lines in the same order (and the same number of lines where you can) so the animation stays in sync with it.
