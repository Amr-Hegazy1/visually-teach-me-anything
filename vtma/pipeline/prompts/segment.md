TASK: segment

Write and animate segment {seg_id} of the lesson "{title}".

<lesson_plan>
{plan_summary}
</lesson_plan>

<this_segment>
{segment_json}
</this_segment>

<previous_segment>
{previous}
</previous_segment>

<next_segment>
{next}
</next_segment>
{memory}{source_excerpt}
Audience: {level}. Narration language: {language}.

## Narration
- About {words} words in total (the segment should last about {seconds} seconds at 2.5 words per second).
- One spoken sentence (or two very short ones) per line, each line starting with "- ". Lines are numbered from 0 in order. A line must not exceed 28 words.
- Put "(pause 1.5)" on its own line for a deliberate silence (after a "pause and think" question, after a big reveal). Pauses are not numbered.
- Write for the ear: symbols and equations the way you would say them ("x squared plus one"), no markdown, no emojis, no stage directions, no speaker names.
- Flow on from the previous segment and set up the next one. {position_rule}

## Animation
- Every narration line must make something visibly change on screen at the moment it starts.
- Follow the lesson's colour roles and visual world. Keep the visual style consistent with the other segments.
- Only the content of this segment. Don't put the narration text on screen as subtitles (the player shows captions).

{engine_api}

## Output format
Reply with exactly these two blocks and nothing else:

<narration>
- first line
- second line
(pause 1.5)
- third line
</narration>
<code>
...the complete scene code...
</code>
