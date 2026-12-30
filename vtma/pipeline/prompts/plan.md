TASK: plan

Plan an animated, narrated lesson.

Topic / request from the learner:
<request>
{topic}
</request>

Audience: {level}
Narration language: {language}
Target length: {length}
Visual engine: {engine_rule}

{engines}

{sources}

{research}
Plan the lesson as a sequence of segments. A segment is one continuous animated shot of 25 to 70 seconds (narration at about 2.5 words per second). Aim for about {n_segments} segments{coverage_rule}.

Design rules:
- Segment 1 opens on the hook: a concrete, surprising situation the viewer can picture and follow at that very moment, using only everyday words. No technical word, symbol or number whose meaning comes later: a teaser such as "one key already takes 98 percent" means nothing to someone who does not yet know what a key is or what it takes. Ask the viewer to guess before you answer ("which is more likely?", "how many tries would you expect?"). The last segment returns to the hook and resolves it{exam_rule}.
- Before any machinery, show the behaviour it has to produce: what goes wrong without it, or two cases it must tell apart. The mechanism then arrives as the answer to a question the viewer already has.
- Each segment has ONE job, a concrete example with real numbers or objects, and a clear visual idea that actually explains (not decoration).
- One running example carries the whole lesson, small and specific. Explain with counts before percentages or symbols ("4 of the 24 who fit are librarians", then "4 out of 24", only then a probability).
- The thing first, its name after: an idea does its job in the example, and only then gets its name or symbol ("this stretch factor has a name: the determinant"). When a formula arrives, trace each of its parts back to a number of the example, and say which choices were arbitrary.
- Say plainly what is simplified or made up for illustration ("real models are messier; this is one thing such a layer could do").
- End each major part with one sentence worth remembering (the takeaway), said and shown.
- Every example must add up: work out its numbers before you write them down (shapes that fit, results that really follow). Small and real beats impressive and fake.
- Insert just-in-time "toolbox" segments (or toolbox moments inside a segment) for prerequisites the audience lacks.
- Add a checkpoint ("you can now ...") at the end of each major part.
- Write titles, goals and beats without em dashes or en dashes (use commas, colons and full stops): they are shown and spoken.
- Plan recurring visual elements: a colour for each key concept, a guide/student character, a recurring object that returns changed at the end.
- Plan ONE board for the whole lesson ("board" below): the main picture is drawn once, in the first part that needs it, and stays in the same place with the same look in every later part, where its values change, parts light up and things are added beside it. Never plan the same thing drawn a second, different way: a learner who already struggles loses track when the picture changes. Name a ready-made picture when one fits (a Network of named neurons and weights, a Plot of a curve, a View3D surface, a VectorGrid, a ValueLine of values to compare). Fix the example's numbers here once for the whole lesson (inputs, weights, target, the formula that links them) and work them through yourself: every part uses exactly these, so a value never silently changes between parts.
- Teach every word before it is used: list in "terms" each technical word the lesson needs (and any everyday word used in a special sense, like "link", "signal" or "blame"), with the part that explains it in plain words.
- For maths: list every symbol in "notation" with exactly ONE meaning and a fixed colour for the whole lesson. Rename clashing symbols from the source.
- Colours: Chalkboard lessons use Manim's palette on black (blue #58C4DD, yellow #F7D96F, green #83C167, red #FC6255, teal #5CD0B3, gold #F0AC5F, purple #9A72AC, pink #D147BD). Storybook lessons use bright, saturated colours that glow against a deep violet night (warm gold #FFC94D, coral #FF6B6B, cyan #4FD1FF, lime #A6E22E, magenta #FF5FA2, lilac #B69CFF).

Reply with ONLY a JSON object inside a ```json fence, following this schema exactly:

```json
{{
  "title": "short catchy lesson title",
  "subtitle": "one line",
  "engine": "manim or canvas",
  "hook": "the central question in one plain sentence",
  "style": {{
    "colors": {{"blue": "#58C4DD", "yellow": "#F7D96F", "green": "#83C167", "red": "#FC6255"}},
    "color_roles": {{"concept name": "colour name from colors"}},
    "world": "the visual world: setting, recurring props, lighting, the guide or student characters and their look"
  }},
  "notation": [{{"symbol": "v", "meaning": "speed of the ball", "color": "blue"}}],
  "board": "the main picture of the whole lesson, where it sits and the example's numbers, e.g. a Network x -> h -> y on the left (\"main\") with x = 2, w_1 = 3, w_2 = 2 (so h = 6, y = 12) and target t = 10; every calculation in the working column on the right (\"side\")",
  "terms": [{{"term": "weight", "meaning": "the number a connection multiplies its input by", "explained_in": "s1"}}],
  "segments": [
    {{
      "id": "s1",
      "title": "short title",
      "goal": "what the viewer understands after this segment",
      "beats": ["beat 1: what is said and shown", "beat 2 ...", "beat 3 ..."],
      "visual": "concrete description of what is drawn, how it moves, and what changes on screen",
      "example": "the concrete example and its exact numbers",
      "student_question": "a beginner's objection voiced by a student character, or empty",
      "seconds": 45,
      "sources": ["reference tags from the sources this segment covers, or empty"]
    }}
  ],
  "coverage": [{{"source": "reference tag", "segment": "s1"}}]
}}
```
