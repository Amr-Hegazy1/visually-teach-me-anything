TASK: plan_gaps

You planned the lesson below, but no segment teaches the source pages listed under <uncovered_sources>. The learner asked for the whole source to be taught. Write NEW segments that teach that material completely and exactly, in the same lesson.

<plan>
{plan_summary}
</plan>

<uncovered_sources>
{missing}
</uncovered_sources>

Audience: {level}
Narration language: {language}

Rules:
- Every uncovered tag must end up either in the "sources" of one of your new segments, or in "covered_by_existing".
- Use "covered_by_existing" only for a page with nothing new to teach: a title or section slide, a reference list, or a slide that repeats a page an existing segment already teaches. Map it to that segment's id.
- Group neighbouring tags that belong together into one segment. Each new segment is one continuous animated shot of 25 to 70 seconds with ONE job, a concrete example with real numbers, and a visual idea that explains.
- "after" is the id of the existing segment the new one directly follows, chosen so the story stays in order (usually the segment that teaches the page just before).
- Keep the lesson's notation, colours, characters and visual world.

Reply with ONLY a JSON object inside a ```json fence, following this schema exactly:

```json
{{
  "segments": [
    {{
      "after": "id of the existing segment it follows",
      "id": "new short id",
      "title": "short title",
      "goal": "what the viewer understands after this segment",
      "beats": ["beat 1: what is said and shown", "beat 2 ...", "beat 3 ..."],
      "visual": "concrete description of what is drawn, how it moves, and what changes on screen",
      "example": "the concrete example and its exact numbers",
      "student_question": "a beginner's objection voiced by a student character, or empty",
      "seconds": 50,
      "sources": ["uncovered reference tags this segment teaches"]
    }}
  ],
  "covered_by_existing": [{{"source": "reference tag", "segment": "existing segment id"}}]
}}
```
