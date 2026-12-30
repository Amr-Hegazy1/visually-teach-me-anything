TASK: adapt

While watching the lesson "{title}", the learner asked a question and got a short visual answer:

<question>{question}</question>
<answer_summary>{summary}</answer_summary>

All questions so far:
{memory}

These segments have not been made yet and can still change:
```json
{remaining}
```

Decide whether the rest of the lesson should adapt. Adapt only when the question reveals a gap the remaining segments would trip over (missing prerequisite, confusing step, wrong level) or a strong interest worth a short detour. Options: adjust beats or examples of a remaining segment, add one short segment (25 to 45 s) where it is needed, or note that a later segment should briefly refer back to this question. Keep the total length roughly the same and keep segment ids for segments you keep (new ones get ids like "s5b").

Reply with ONLY a JSON object in a ```json fence:
```json
{{"changed": true, "note": "one sentence on what changed and why", "segments": [ ...the full new list of remaining segments, same schema... ]}}
```
or, if nothing should change:
```json
{{"changed": false, "note": "", "segments": []}}
```
