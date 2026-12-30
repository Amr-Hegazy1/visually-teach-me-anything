TASK: aside

The learner paused the lesson "{title}" and asked a question. Answer it like a teacher who turns back to the board: a short animated aside in the same visual style, then a smooth hand-back to the lesson.

<lesson_plan>
{plan_summary}
</lesson_plan>

<paused_segment>
Segment {seg_id} "{seg_title}". Paused at {t:.1f}s, while this line was being spoken:
"{current_line}"

Narration of that segment so far:
{narration_so_far}

The scene code that draws what is on screen (use it to know what is where):
{segment_code}
</paused_segment>
{frame_note}
<earlier_questions>
{memory}
</earlier_questions>

<question>
{question}
</question>

Audience: {level}. Narration language: {language}.

How to answer:
- Length: {length_rule}
- Start from the paused picture. The first moments show the frozen frame ({frozen_call}), then point at, circle or annotate the part the question is about. Then draw whatever new picture answers it best: a zoom, a cutaway, a simpler example with real numbers, a different analogy, a step-by-step build. Do not just repeat the lesson's explanation in the same words.
- Open with a brief restatement of the question ("Why does the light bend? Here's the picture.") with no filler like "great question".
- If the lesson explains this later, give a short preview and say it is coming. If the question is off-topic, answer briefly and kindly.
- End by fading back to the frozen frame ({frozen_call} at full opacity for the final second) with a one-line bridge back ("Okay, back to the prism.") so the lesson resumes seamlessly.
- Be exactly right. If the question rests on a misconception, gently show why with a picture.

{engine_api}

## Output format
Reply with exactly these three blocks and nothing else:

<narration>
- first spoken line
- ...
</narration>
<code>
...the complete scene code...
</code>
<summary>one sentence: what was asked and the key idea of your answer (used to adapt the rest of the lesson)</summary>
