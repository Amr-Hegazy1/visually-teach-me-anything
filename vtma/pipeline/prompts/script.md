TASK: script

Write segment {seg_id} of the lesson "{title}": the narration, a plan of the board, and a storyboard of what the viewer sees while each line is spoken. The animation is written afterwards, one line at a time, from your storyboard, by someone who sees the screen after every line.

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

<board_when_this_part_starts>
{board_start}
</board_when_this_part_starts>
{memory}{source_excerpt}
Audience: {level}. Narration language: {language}.

## Narration
- About {words} words in total (the segment should last about {seconds} seconds at 2.5 words per second).
- One spoken sentence (or two very short ones) per line, each line starting with "- ". A line must not exceed 28 words.
- Put "(pause 1.5)" on its own line for a deliberate silence (after a "pause and think" question, after a big reveal).
- Write for the ear: symbols and equations the way you would say them ("x squared plus one"), no markdown, no emojis, no stage directions, no speaker names, and no em dashes or en dashes (commas, colons and full stops read better aloud).
- Show the thing, then name it: a new word or symbol is said in the same line that first shows what it stands for, never before. A number is said together with what it measures ("key one gets ninety-eight percent of the attention", not "ninety-eight percent").
- Flow on from the previous segment and set up the next one. {position_rule}

## One board for the whole lesson
- This part starts with the board exactly as the previous part left it (described above). The lesson's main picture keeps its place and its look in every part: change its values, light parts of it up, add notes beside it, but never draw it again in another way or another place. Build on what is already there, with the same numbers: the example's inputs, weights and target are the ones the lesson plan and the board give, and a value changes only when the narration says why (a step of training, a nudge to test).
- Whatever is on screen when your last line ends is where the next part starts: end with the main picture (and what the next part needs) on screen, and clear the rest during your last lines.

## Board plan and storyboard
- First plan the board for the whole segment in the <layout> block, by parts of the board: "main" (the left 60%, the big picture), "side" (the right 40%: the working column, where every calculation of the lesson is written, each step under the last; the steps stay until that calculation is done), "top", "bottom", "center", the corners, or "full". Say what goes in each part and what gets cleared when. The renderer finds the free spot inside a part and puts labels beside what they belong to, so give no coordinates. One big picture does the explaining; formulas sit beside it, not on it.
- Use a ready-made picture when one fits (see the engine notes below): a Network, a Plot, a View3D (3D surfaces, vectors, curved sheets), a VectorGrid, a ValueLine. They place their own labels and keep them attached when values change.
- At most about six separate things on screen at once. When a new idea starts, clear what the narration is done with.
- Every new word or symbol is explained in plain words, with a picture, the first time it is said. Never use a technical word, or an everyday word in a special sense ("link", "signal", "blame", "flow"), as if the viewer already knew it.
- Under every spoken line, add one line starting with "> " that says what happens on screen while it is spoken: what appears, moves, changes colour or leaves, where it sits, its colour, and every exact number, label and formula shown. Be concrete enough to draw without guessing, e.g. "> a blue square, 4 units wide, appears left of centre; "x = 3" in blue below it".
- Every spoken line changes something on screen. Say when things leave ("> fade out the bars and the label") so the board never fills up: at most about 12 words of text on screen at once, and never two labels competing for one spot. Clear things at the line after the narration is done with them: a line that names a result or sums it up ("so the blame is how wrong the output was, times what it fed through") shows that result while it is spoken.
- A line that states a rule, a reason or a comparison gets a picture that shows it, drawn big enough to read across the room (a third of the board or more), not a few words in a corner: e.g. for "squaring makes bigger misses hurt more", the curve of the square with the misses -0.8, 0.8 and 1.6 marked on it and their squares as heights.
- For every arrow, say exactly what it starts at and what it points to. For every label, say what it belongs to ("beside the output neuron").
- The words on screen are the narration's words: a label uses the words this line or an earlier line says ("has learned nothing" spoken means a label "learned nothing", not "zero training"). A symbol appears only once the narration has said what it stands for.
- Nothing moves unless the narration says, at that moment, what is moving and why (a query sliding along the keys is "the query is compared with each key in turn"). Never slide things around only to make room: clear what the narration is done with instead.
- Every number has an address: in a table with named rows and columns (a Grid), above its own bar (Bars), or with its name beside it. Draw a new quantity under or beside what it comes from, with the operation written on the arrow between them (embedding, an arrow labelled W_Q, the query).
- To talk about one part of a picture, dim the rest instead of removing it, so the whole stays in view.
- A speech bubble may voice what a part of the computation asks or answers ("any adjectives before me?"), in the narration's own words.
- The storyboard is the only description the animator gets, so it must agree with the narration exactly: same numbers, symbols, colours and names. Follow the lesson's colour roles.
- Every formula on screen must be true exactly as written, at every moment, including while it is built up term by term. Never chain different facts with "=" or tack a factor onto an equation that is already complete ("dL/dy = -0.8 × dy/dh = 0.2" is false). Show each fact as its own equation, then the product as a new one: "dL/dw1 = (-0.8) × (0.2) × (2)".
- Pause lines get no "> " line.

{engine_api}

## A short example of the craft (a different topic: write your own for yours)
<narration>
- A clinic tests 100 patients, and 5 of them are really sick. A lazy model answers "healthy" for everyone. How often is it right?
> 100 small dots in a 10 by 10 block in "main", 5 red and 95 blue; the question "How often is it right?" under the block
(pause 1.5)
- It is right about all 95 healthy patients and wrong about the 5 sick ones: 95 out of 100.
> the 95 blue dots light up; the 5 red dots dim; in "side": "right: 95 out of 100" in green
- That fraction has a name, accuracy, and this lazy model scores 95 percent while catching none of the sick.
> under it, "accuracy = 95%" in green; then "sick caught: 0 out of 5" in red beside the red dots
- So before you trust an accuracy, ask how many of the rare cases it really caught.
> a yellow frame goes round "sick caught: 0 out of 5"; everything else stays
</narration>
It opens on something anyone can picture, lets the viewer guess, counts before the percentage, names the idea only after it has done its job, and ends on a sentence worth remembering. Every label uses the narration's words.

## Output format
Reply with exactly these two blocks and nothing else:

<layout>
two to five lines: the parts of the board ("main", "side", ...) and what goes in each, and what is cleared when
</layout>
<narration>
- first spoken line
> what the viewer sees while it is spoken
- second spoken line
> ...
(pause 1.5)
- third spoken line
> ...
</narration>
