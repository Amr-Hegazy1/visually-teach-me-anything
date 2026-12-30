TASK: clarity

Below is the script of part {seg_id} ("{seg_title}") of the lesson "{title}": each spoken line ("- ") and, under it ("> "), what the viewer sees while it is spoken. Read it as the learner: {level}. The learner has seen only the earlier parts of this lesson (summed up below) and knows nothing else about the topic. Even a learner who finds this hard must be able to follow it on the first watch: that is the whole point of the video.

<lesson_plan>
{plan_summary}
</lesson_plan>

<what_came_before>
{previous}
</what_came_before>

<script>
{script}
</script>

Go through it line by line and note every place where this learner would get lost:
- a word, symbol or name used before it is explained in plain words: jargon ("chain rule", "gradient", "activation"), an everyday word in a special sense ("link", "signal", "flow", "blame"), a letter that was never introduced, or one word used for two things
- a reference ("it", "this", "that number", "the result") whose object is not obvious, or not on screen at that moment
- a step that skips a reason or a calculation ("so the answer is 0.32" without showing where 0.32 comes from)
- a line that brings two new ideas at once, or a new symbol with no picture
- a storyboard picture that does not show what its line says, or the main picture drawn again in a different way or place instead of being changed where it is
- a jump: the learner does not know why we are now doing this, or how it connects to what came before

If nothing would lose the learner, reply with exactly <ok/> and nothing else.

Otherwise list each problem in one line inside <problems>...</problems> (quote the words), then give the whole corrected script inside <narration>...</narration> in exactly the same format ("- " spoken line, then "> " what is seen, "(pause 1.5)" on its own line), fixing every problem: explain a term in plain words the first time it is used, or replace it with a plain word; say what "it" is; add a missing step as a line of its own; split a crowded line in two. Keep every line that is already clear exactly as it is, keep all numbers, colours and names, keep the order of the ideas, and keep the length within about 20% of the original.
