# Contributing

Thanks for helping people learn visually!

## Setup

```bash
git clone https://github.com/Amr-Hegazy1/visually-teach-me-anything.git
cd visually-teach-me-anything
./scripts/install.sh
source .venv/bin/activate
pip install -e ".[all,dev]"
pytest
```

`vtma use mock` switches to an offline demo model, so you can work on the app without spending tokens.

## Map of the code

| Path | What |
|---|---|
| `vtma/llm/` | AI connections: presets, OpenAI-compatible, Anthropic, CLI bridge for subscriptions, mock |
| `vtma/pipeline/lesson.py` | The studio: plan, produce segments, repair loop, questions (asides), plan adaptation |
| `vtma/pipeline/prompts/` | All prompts, as Markdown templates |
| `vtma/engines/manim_runtime/vtma_manim.py` | `LessonScene` (narration sync, measured layout check), 3Blue1Brown-style helpers, Computer Modern renderer used when LaTeX is missing |
| `vtma/engines/canvas_runtime/` | Storybook drawing kit + sandboxed frame |
| `vtma/engines/safety.py` | Checks on AI-written code |
| `vtma/tts/` | Voice engines and local model workers |
| `vtma/server.py`, `vtma/web/` | FastAPI backend and the front end (plain ES modules, no bundler) |

## Changing the look

The styles are Tailwind CSS in `vtma/web/tailwind.css`. What the app serves is the compiled `vtma/web/app.css`, so after a change (also after using a new Tailwind class in `vtma/web/js/`) compile it and commit both:

```bash
npm install
npm run css        # or: npm run css:watch
```

The palette is black, white and greys, with red for problems only; every colour is a variable at the top of the file, once for light and once for dark.

## Good first contributions

- A new provider preset (`vtma/llm/presets.py`): add it, then `pytest tests/test_providers.py`.
- Helpers for the Manim runtime or canvas kit, documented in the matching `*_api.md` prompt.
- Prompt improvements: share before/after contact sheets (`data/lessons/<id>/segments/<sid>/`) in the PR.
- Translations of the UI.

## Rules

- Never weaken the safety checks without a test that shows the new code is still contained.
- Keep characters and styles original: no logos, mascots or voices of real channels or people.
- Voice cloning must stay behind the explicit consent checkbox.
