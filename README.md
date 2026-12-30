# visually teach me anything

**Type a topic or drop in a lecture, and get an animated, narrated explainer video. Pause whenever you like and ask a question: the teacher draws the answer on the board you paused on, then picks the lesson up mid-sentence.**

![The player answering a learner's question ("Why does the virus need all those spikes?") with a new drawing](docs/screenshots/player-answer.png)

- **Any topic, or your own material.** Attach lecture slides, a paper, notes, a web page or a recording; the lesson covers it from start to end.
- **Two animation styles.** *Chalkboard* is mathematical animation in the style of 3Blue1Brown, built on [Manim](https://www.manim.community/): a black board, Computer Modern type, one colour per idea, equations assembled piece by piece, and a curious student who asks the beginner's question. *Storybook* is bold flat-vector illustration in the spirit of Kurzgesagt, drawn on an HTML canvas: glowing skies, lit and shaded subjects, cutaways, characters and slow camera moves.
- **Interrupt it like a real teacher.** Pause, type or say a question, and get a short animated aside. It starts from the exact frozen frame, points at the thing you asked about, draws a new picture, then hands back to the lesson. Your questions can also reshape the parts of the lesson that haven't been made yet.
- **Use the AI you already have.** Your ChatGPT Plus/Pro subscription via Codex, Claude Pro/Max via Claude Code, a Google account via Gemini CLI, GitHub Copilot, OpenCode (75+ providers), OpenRouter, any OpenAI-compatible API, Anthropic, Azure, or a model on your own machine (Ollama, LM Studio, vLLM, llama.cpp).
- **A voice that isn't robotic.** Natural neural voices out of the box, or clone **your own voice** from a 10 to 30 s recording, using local models (Chatterbox, F5-TTS, Qwen3-TTS) or ElevenLabs.
- **Watch while it's still being made.** Segments render in parallel and play as soon as each one is ready. When you're done, export one MP4 with SRT captions, with or without your questions spliced in.

Everything runs locally: a small Python web app on `http://localhost:8765`.

| New lesson | Watching | Connecting your AI |
|---|---|---|
| ![New lesson page: topic, attachments, style, length and voice](docs/screenshots/new-lesson.png) | ![A Storybook lesson about vaccines playing, with captions and the outline](docs/screenshots/player.png) | ![Settings: AI connections, with a ChatGPT subscription via Codex and OpenCode](docs/screenshots/settings.png) |

<sub>Screenshots from a real run with OpenCode's free model.</sub>

---

## Quick start (about 5 minutes)

You need **Python 3.10 to 3.12** and, for the ChatGPT route, **Node.js 18+**.

### 1. Install

macOS / Linux:

```bash
git clone https://github.com/Amr-Hegazy1/visually-teach-me-anything.git
cd visually-teach-me-anything
./scripts/install.sh
```

Windows (PowerShell):

```powershell
git clone https://github.com/Amr-Hegazy1/visually-teach-me-anything.git
cd visually-teach-me-anything
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

The script creates `.venv`, installs the app with both engines, and downloads a headless Chromium for the Storybook engine. On Linux it tells you which system packages Manim needs (`libcairo2-dev libpango1.0-dev pkg-config` on Debian/Ubuntu).

<details><summary>Manual install</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[all]"
python -m playwright install chromium                     # or point Settings > Drawing at your Chrome
```

On Windows PowerShell, activate the environment with:

```powershell
.\.venv\Scripts\Activate.ps1
```

</details>

### 2. Connect your ChatGPT subscription (Codex CLI)

```bash
npm install -g @openai/codex      # or: brew install codex
codex login                       # opens the browser: sign in with your ChatGPT account
```

That's all: **Codex is the default connection**, so nothing else needs configuring. Lessons are written by your ChatGPT Plus/Pro/Business plan through OpenAI's official CLI. No API key is stored anywhere.

### 3. Run

```bash
source .venv/bin/activate
vtma doctor                       # checks Python, ffmpeg, engines, the AI connection, voice
vtma serve                        # opens http://localhost:8765
```

On Windows PowerShell, run:

```powershell
.\.venv\Scripts\Activate.ps1
vtma doctor
vtma serve
```

In **Settings > AI connection**, press **Check it works** for "ChatGPT Plus/Pro (Codex CLI)". Then go to **New lesson**, type *"Why does the derivative of x² equal 2x?"* and press **Teach me**. The first part is usually ready in 1 to 3 minutes; the rest are made while you watch.

> No AI account handy? Run `vtma use mock` to try the whole app with an offline demo model that produces simple canned scenes.

---

## Connecting other AIs

Open **Settings > AI connection > Add connection**, or use the CLI (`vtma providers` lists everything, `vtma use <preset>` switches):

| Route | Presets | How it authenticates |
|---|---|---|
| **Subscriptions** (official CLIs you sign in to once) | `codex` (ChatGPT Plus/Pro), `claude-code` (Claude Pro/Max), `gemini-cli` (Google account / AI Pro), `copilot` (GitHub Copilot), `qwen-code`, `opencode` (any of its 75+ providers, including free models), `custom-cli` | The CLI's own login (`codex login`, `claude`, `gemini`, `copilot`, `opencode auth login`) |
| **API keys** | `openai`, `anthropic`, `gemini`, `openrouter`, `azure`, `groq`, `deepseek`, `mistral`, `xai`, `together`, `fireworks`, `cerebras`, `moonshot`, `zai`, `dashscope`, `github-models`, `huggingface`, `nvidia` | Key pasted in Settings, or an environment variable / `.env` entry (see `.env.example`) |
| **Your own machine** | `ollama`, `lmstudio`, `vllm`, `llamacpp`, `litellm`, `custom` (any OpenAI-compatible server) | None |

Examples:

```bash
vtma use claude-code                                  # Claude Pro/Max via Claude Code
vtma use openrouter --model anthropic/claude-sonnet-4.5 --key-env OPENROUTER_API_KEY
vtma use ollama --model qwen3-coder:30b
vtma use opencode --model github-copilot/gpt-5        # anything you're signed in to in OpenCode
vtma test                                             # one tiny request to check it works
```

You can route jobs to different models (Settings > AI connection > roles): a strong model for writing animation code, a fast one for answering questions.

You can also tick backup connections there. When a request fails on its connection (too slow, an empty answer, rate limited, signed out), the next backup answers it instead, so a long lesson keeps going when one free model is overloaded. For a reasoning model that thinks so long it never answers, add `--variant low` under the connection's Advanced > Extra arguments (OpenCode).

**Thinking models** (Qwen 3 and 4, DeepSeek R1, gpt-oss, OpenAI's o-series): *Thinking*, next to the model in Settings > AI connection, sets how long the model thinks before it answers, with the levels that model accepts. Hidden thinking is billed and waited for like the answer, and a lesson makes hundreds of small calls. In a test with Qwen 4 35B-A3B on OpenRouter, turning it off halved the cost of each call. The calls whose job is arithmetic (writing the plan and checking its numbers, the fact check, and the check of what is written on screen) always think at the model's default, so turning reasoning down for speed does not cost accuracy. A model that checks numbers without thinking can get them wrong and "correct" a right one. In `config.json` the setting is `"reasoning": "off"`; `"extra_body"` sends any other field your server reads with every request (on OpenRouter, `{"provider": {"sort": "price"}}` sends each call to the cheapest host). Each lesson's log ends with what the models used: calls, tokens, the hidden reasoning counted separately, and the cost where the provider reports it (OpenRouter does).

**What works best:** the animation is code the model writes, so strong coding models give the best results (GPT-5-class via Codex, Claude Sonnet/Opus, Gemini 2.5 Pro).

**Open models: best with Qwen.** We built the same two test lessons (backpropagation, gradient descent) with Gemma 4 31B and with Qwen 4 35B-A3B. Qwen planned clearly better lessons: fully worked examples with every number given, a second round of training worked through, mistakes a learner would make shown and corrected. Its arithmetic held up: on screen, every number we recomputed by hand was right, apart from one wrong target and one wrong surface formula in a single part, which the checks now catch. One claim slipped past every check (that a learning rate of one third settles faster than one tenth, which is false for that example); a short note in **Redo…** saying what was wrong and why had the part rewritten correctly. Watch your lessons once: the checks catch most mistakes, not all. Gemma's lessons were thinner. Qwen's weak side is layout: its screens are busier than Gemma's, with leftover labels and overlaps that the automatic repair could not always clear. Qwen 4 35B-A3B and Qwen 3.6 35B-A3B are mixture-of-experts models: only 3B of their 35B parameters work on each word, so they are fast, and at 4-bit they fit on one 24 GB GPU. Through OpenRouter they are cheap: our two lessons (five parts and four) cost $0.29 and $0.23 with *Reasoning* off (the checks still think), and a four-part lesson on why attention divides by √d, looked up on the web first, cost $0.15 plus about 2 cents of OpenRouter web search. Both models read images, and the connection turns that on by itself. In our tests, showing Qwen each line's frame did not clearly reduce its layout problems; the measured screen report and the runtime's own repairs of the slips Qwen keeps making do most of that work.

```bash
vtma use openrouter --model qwen/qwen4-35b-a3b --key-env OPENROUTER_API_KEY --reasoning off
```

Small local models work for simple topics; expect more automatic repairs and the occasional simplified fallback picture. Models that can see images (Codex, GPT, Claude, Gemini API, and open models such as Qwen 3.5, 3.6 and 4 or Gemma 3 and 4) also look at the paused frame when answering and at each line's frame while they animate. For OpenRouter and Ollama this is switched on by itself: `vtma use` and Settings ask the server whether the chosen model reads images (`--vision on|off` overrides it; for other servers tick *The model can see images* under the connection's Advanced).

More detail, including notes on each CLI: [docs/providers.md](docs/providers.md).

> **About Google Antigravity and similar IDE-only products:** they have no command-line or API mode that other apps may use, so they can't be connected. Use Gemini CLI (same Google account) or OpenCode instead. Unofficial plugins that reuse IDE logins may break their terms of service. They are not included here.

---

## Using it

**New lesson.** Type a question or topic, or paste notes. Attach files (PDF, PPTX, DOCX, Markdown/LaTeX/text, notebooks, images, audio/video recordings) or paste links (articles, arXiv, PDFs). Choose the style (Auto lets the AI pick), length (*Cover everything* walks through all of the attached material), audience level and language.

**Looking it up first.** With *Look it up on the web first* ticked (the default for a topic with nothing attached), the AI searches the web before it plans, reads the best pages it finds (courses, textbooks, well-known explainers) and writes notes: the facts to get exactly right, how others explain the idea well, and what confuses beginners. The plan, every script and the accuracy checks read the notes, and the lesson's outline lists the sources. Search is free by default (DuckDuckGo, through the `ddgs` package); under *Settings > Web research* you can add Brave or Tavily (free plans with a key), your own SearXNG, or OpenRouter's web search (your OpenRouter key, under 1 cent a search), in the order they are tried. You can also connect any **MCP server**, and its tools are offered to the AI next to search: a paid search engine, your notes, a library catalogue. Paste its command or URL, or a `"mcpServers"` block from Claude Desktop. The install script includes what this needs on Python 3.11 or newer (by hand: `pip install -e ".[mcp]"`). Some networks (cloud servers especially) get no answers from the free search engines; *Try a search* in Settings, or `vtma search "your topic"`, shows which ones answer.

**The player.**

| | |
|---|---|
| `Space` | play / pause |
| `/` | ask a question (pauses) |
| `←` `→` | back / forward 5 s |
| `n` | next part |
| `c` | captions |
| `f` | full screen |

- **Ask**: type, pick a quick chip ("I'm lost, explain this part again", "Show me a concrete example", …), or press 🎤 and speak. While the answer is being drawn you can keep watching; it plays when ready, then the lesson resumes at the start of the sentence you interrupted.
- **Outline**: each part's status. **Redo…** remakes a part, optionally with feedback ("slower, with a real example"). For Chalkboard parts you can tick *Keep the narration and redo only the animation*: the same words and recording, drawn again line by line (your feedback goes to every line).
- **Transcript**: click any sentence to jump to it. **Questions**: replay earlier answers and see how the lesson adapted.
- **Export MP4**: one video (1080p or 720p) plus `.srt` captions, optionally including your questions and their answers.

Everything is stored in `data/` (or `~/.vtma` when installed as a package): `data/lessons/<id>/` holds the plan, each part's code, audio and video.

---

## Voices

| Engine | Clones your voice | Runs | Notes |
|---|---|---|---|
| **Edge** (default) | none | online, free | Natural Microsoft neural voices in 24+ languages |
| **Chatterbox** | ✅ | locally (GPU or Apple Silicon recommended, CPU works) | MIT licence, expressive, 23 languages with the multilingual model |
| **F5-TTS** | ✅ | locally | Best with an exact transcript of the reference |
| **Qwen3-TTS** | ✅ | locally | 10 languages |
| **Kokoro** | none | locally, fast | Small and high quality |
| **ElevenLabs** | ✅ (instant clone) | API key | |
| **OpenAI-compatible** | depends on server | API / local server | OpenAI TTS, Kokoro-FastAPI, … |
| **System** | none | offline | macOS `say`, espeak-ng, Windows SAPI |
| **Command** | via `{ref}` | your program | e.g. Piper |

**Use your own voice:**
1. Settings > Voice > *Add a voice*. Press **Record**, read the paragraph shown (10 to 30 s, quiet room), or upload a clip. Tick the consent box: only clone your own voice or one you have explicit permission for.
2. Choose a cloning engine, e.g. **Chatterbox**, and press **Set up this voice** (or `vtma voice setup chatterbox`). It installs into its own environment under `data/venvs/` and downloads the voice, showing how far it is and the time left. A download that is interrupted continues from where it stopped.
3. Press **Preview**. New lessons are narrated in that voice. You can also pick a voice per lesson on the New lesson page.

---

## How it works

```mermaid
flowchart LR
  A[Topic + attachments] --> B[Read & digest<br/>PDF · slides · audio · web]
  B --> R[Look it up<br/>search · read pages · MCP tools]
  R --> C[Plan<br/>JSON outline, style, notation]
  C --> D{{For each segment, in order<br/>starting on the last one's board}}
  D --> E[Write narration +<br/>storyboard per line]
  E --> Y[Beginner's read<br/>undefined words · skipped steps]
  Y --> X[Accuracy check<br/>numbers · formulas · claims]
  X --> F[Speak lines<br/>exact timings]
  F --> L[Animate line by line:<br/>write · run · measure the screen · fix]
  L --> G[Render in sync<br/>Manim or canvas]
  G -- error --> H[AI repair loop] --> G
  G --> I[(Ready: play now)]
  I -. pause + question .-> J[Aside: frozen frame +<br/>new drawing + bridge back]
  J -.-> K[Adapt remaining plan]
```

- **Looked up before it is planned.** The model gets a few rounds to search, read results in full and call connected tools, several at a time, then writes notes that cite the results by number. Only links that came back from a search or a tool are read, never one to this computer or the local network, and everything a page or tool returns is shown to the model as data that may contain instructions it must not follow. Searching and reading are logged in the lesson's Activity tab. If nothing answers, the lesson is planned from what the model knows, as before.
- **Nothing skipped.** Every page of an attachment keeps a tag (`[slides.pdf p.12]`). After planning, any page no part teaches is listed; with `--minutes full` the model is asked for extra parts that teach those pages, placed where they belong in the story. Equations that slides made with LaTeXiT (common in Keynote and PowerPoint) hide in the PDF are recovered as LaTeX.
- **One board for the whole lesson.** The plan names the lesson's main picture (a network, a curve, a surface) and where it sits. Parts are scripted in order, each from how the previous one ends, and a Chalkboard part starts on the exact board the previous part left: its objects come back with the same names, values and places (`net = self.carried("net")`), so the picture is changed where it is instead of being drawn again differently. A picture built up piece by piece (`FadeIn(net.node("x"))`, `Create(net.edge("w_1"))`) comes back as the pieces that were showing, and the model sees them by those names. This makes the parts wait on each other, so a Chalkboard lesson takes longer to make than when parts were made side by side.
- **Placement by the renderer, not the model.** The model names a part of the board ("main", "side", "top right", "free") and what a label belongs to; the runtime finds the room, and a picture with no room there at full size is shrunk into the nearest free space instead of landing on what is there: `self.place(eq, "side", at="top")`, `self.beside(label, obj, RIGHT)`, `arrow(a, b)` from one object's edge to the other's, `self.steps()` for the working column (below), `self.keep_only(...)` to clear the board for the next idea. Ready-made teaching pictures lay out their own labels: `Network` (neurons and weights, with `set_value`, `forward`/`backward` pulses and attached notes), `Plot` (a curve with dots, tangents and steps), `ValueLine`, `Bars` (shares or sizes whose heights and numbers change together, so a bar never disagrees with its percentage), `Grid` (a table with named rows and columns, so every number has an address, with one column or row in focus and the rest dimmed, the way 3Blue1Brown draws an attention pattern), `VectorGrid` (vectors and matrix transformations) and `View3D` (surfaces, 3D vectors and paths drawn on the board and turned with `rotate_view`, so the same layout checks still apply).
- **One working column for every calculation.** Every calculation in a lesson is written in one column at the right of the board, each step under the one before, and the steps stay there until the calculation is done. The eye always goes to the same place for the next step and can look back at the last one. This follows how 3Blue1Brown's own scenes lay out a derivation ([3b1b/videos](https://github.com/3b1b/videos), e.g. `SimplestNetworkExample.compute_derivatives` in `_2017/nn/part3.py`): the steps are arranged downward under the equation they come from, and a copy of the earlier term moves into the new line while the original stays (`TransformFromCopy`, his most used transform in recent years). The runtime enforces the column instead of asking for it. An equation placed outside the picture's half of the board goes into the column, wherever the model asked for it ("bottom", "center", `at="top"`), and so does one moved there by hand (`to_edge(DOWN)`, `next_to`) while a calculation is under way; an arrow drawn to it follows it. A step turned into the next one (`ReplacementTransform(step1, step2)`) stays, and a copy of it becomes the next step. A line written in parts lines up its "=" under the "=" above. A full column shrinks a little, never below a readable size, before its first lines leave. The previous part's working is still on screen as a part begins, and leaves all together when the part writes its first step, so each part's working starts at the top of the column. A calculation written anywhere else is reported to the model. Only a new value of the same name (`w_1 = 0.5` becoming `w_1 = 0.66`) still changes in place. When something already stands where the next step goes (a brace, a picture's note), the whole column moves, all its steps together, to the nearest place where the next step fits right under the last one, so the working is never split between the top and the bottom of the board (when there is no such place and what is in the way is only a brace, line or box drawn earlier, it makes way instead); the rest of a step written beside it (`self.beside(rest, step, RIGHT)`) stays and moves with the step; a label placed on the right of the board keeps out of the rows the column writes next, and a label put by hand on a step (`label.next_to(step, UP)` lands it on the step above) goes to the nearest free place, since a step is never covered. A line moved by hand (to make room for an arrow, say) goes back to its place, since moving steps apart scrambles their order. A step faded out in the middle of a calculation stays, and so do the steps when `work.clear()` is followed straight away by the next step (a "clear" that only replaced the last step); `work.clear()` before something else, or clearing the board, takes them away, a part taken out of a step to show the result elsewhere (`FadeOut(step[6])`, `ReplacementTransform(step[6], label)`) stays in it, and a copy goes, so the column never shows a broken step like "4 · 6 ="; and a step built up part by part as the narration reaches them (`work.add(eq[0:2])`, then `work.add(eq[2:])`) stays on one row, as do separate pieces of one formula (`work.add(M("\\hat y ="))`, then `work.add(M("w_1 x_1"))`, `work.add(M("+"))`): a piece goes on the row above when that row is left open (it ends in "=", "+", "·") or the piece goes on from it ("+ w_2 x_2"), while a step that starts with "=" goes under it. Arithmetic on numbers ("12 - 10 = 2") goes into the column even when it was written as a label under a brace or beside a dot; a name with its value ("t = 10") stays a label.
- **A picture tucked into a corner for a long calculation.** 3Blue1Brown keeps a small framed copy of a scene on the side while he works through the algebra about it (the "Plan" thumbnails and the shrunken network in *Backpropagation calculus*). `self.play(self.tuck(net))` does that: the picture, with its labels and arrows, shrinks into a framed thumbnail in the top-left corner, and the working column moves into the room it leaves, so long steps are written at full size instead of shrinking. `self.play(self.untuck(net))` brings it back, as it is by then, to where it was, and the column goes back to the right. A tucked picture stays tucked in the next part. In our tests Qwen did not tuck by itself even when told it could, so the runtime does it: a step too wide for the column beside a picture tucks the picture instead of being shrunk past easy reading (unless the model brought the picture back on purpose in that part).
- **Common Manim slips are repaired, not just reported.** Mid-size models make the same few mistakes again and again, and Manim draws them wrongly without any error. The runtime fixes the ones where the intent is clear. Two animations that both bring in the same thing (`Create(view)` with `Create(view_surface)`) would leave it invisible, so the inner one is dropped. A replacement that was never placed (`Transform(eq[2], M("0"))`) would fly to the centre of the screen, so it takes the place of what it replaces. Picture methods called through `.animate` play the picture's own animation, so its labels stay in step. A label put `beside` a slanted line sits by the line, not by its bounding box. A 3D point outside the view is refused with the view's ranges. A picture method called without `self.play` (`slider.set_value(5)` on its own line) is reported, since it returns an animation and changes nothing by itself. A new version of a value (`w_1 = 5` replacing `w_1 = 2`) takes the old one's place instead of wherever free room was found. A speech bubble goes on the side of the student where it hides the least. A Network keeps its own layout: a node moved by hand goes back, `set_value("x", "x = 2")` writes just "2" in the circle (the name is above it), a tag that only repeats what a node or a weight already shows (`net.tag("y", "y = 12")` after `set_value("y", 12)`) is not drawn a second time (lighting it up lights up the value), and a report never suggests moving a picture's own labels. A plot's dots and their labels leave with the plot. A note already beside what it belongs to (a picture's `tag`, `beside`, an `arrow`) stays there when it is placed again, and it leaves the board with its object, so no label is left naming an empty spot and no arrow points at nothing. Words in a formula (`M("Target:", "0")`, `\text` typed in a plain string) are set upright as words, not as a product of italic letters. A 3D surface cut off at a height gets a round rim instead of ragged lobes. In a 3D view, labels of one point stack instead of covering each other, a note put `beside` a dot follows it when the view turns, `ball.animate.move_to(v.dot(1, 2))` slides the ball along the surface instead of adding a second dot (`v.move_dot`), and a label that was replaced or faded is no longer moved back onto the board by the next turn. Manim's own `font_size=` works in the helpers (`M`, `T`, `wrap`), where it used to crash the line, and a 3D view's surface placed again in a later part stays in its view instead of being pulled out into free room. Errors reach the model whole: Manim cuts messages at the terminal's width, so the renderer runs with a wide one. A subscript typed in text-mode LaTeX (`Tex("q_{1}=+1")`, which LaTeX draws as "q˙1") is set as maths, and a LaTeX command in plain words (a bubble asking "why divide by \sqrt{d}?") is shown as its symbol. Bars given a value past their scale rescale instead of growing through what is above them, and a set of percentages is read in one unit (0.03 next to 98.2 is 0.03%, not 3%). Dimming and lighting again, with `focus` or with Manim's own `set_opacity`, gives each part back its own look, so an outlined box or a plotted curve is not filled in solid. When the working column would grow into a picture below it and fits nowhere else, the picture is tucked into the corner.
- **Beginner's read.** Before a part is recorded, the model reads its script as the target learner who has seen only the earlier parts, and rewrites the places where they would get lost: a word used before it is explained (including everyday words in a special sense, like "link"), an "it" with nothing to point at, a skipped step, two new ideas in one line, a picture drawn again differently. A rewrite that grows much longer than the part has room for is asked for once more within a word budget (models that explain well, such as Qwen, tend to explain at length); one that drops the storyboard, or is still too long, is ignored (turn it off under Settings > Drawing to save one AI call per part).
- **What you hear is what you see.** A label must use words the narration has already said, and a symbol may appear only once the narration has said what it stands for: a label like "zero training" over a narration that says "has learned nothing", or a "q" sliding in before anyone mentions a query, is sent back to the model after the line is measured. The prompts ask for the same from the start. Nothing moves unless the narration says what is moving and why. Every number says what it measures or sits in a labelled row and column. The opening is something a newcomer can follow at that moment, with no number or term that is only explained later. Em and en dashes are taken out of the narration, the subtitles, the plan and the text on screen.
- **Labels make way.** When bars grow into the title above them, or a box is drawn across a note, the label moves to the nearest free spot by itself at the end of the line. Two free-standing labels written over each other ("86.5%" on "11.7%") come apart the same way: the later one moves a short distance. In a real lesson the model had been told twice, with the exact move, and kept the clash. An arrow through a label is still sent back to the model, since the arrow, not the label, should change.
- **Explaining like 3Blue1Brown.** We read the text versions 3Blue1Brown publishes of 21 of its lessons (about 75,000 words) and looked at about 230 of their frames. What we took from them is in the plan, script and animation prompts, together with a short example written for this project: open on something anyone can picture and let the viewer guess, show the behaviour a mechanism must produce before the mechanism, use one running example and count before giving percentages, name a thing only after it has done its job, trace every part of a formula back to the example, say what is simplified, and end each part on one sentence worth remembering. On screen: each new quantity under what it comes from with the operation on the arrow, every number with an address, and the rest dimmed rather than removed when one part matters.
- **Accuracy check.** Before a part is recorded, the model re-reads its own draft with the source open: it recomputes every number, works each example through (a made-up example whose results don't follow is rewritten), checks each formula and claim, and makes sure the narration and the screen agree. Every formula must be true exactly as written, also while it is built up term by term (chaining different facts with "=" counts as a mistake). A corrected draft replaces the first one. A Chalkboard part built line by line is checked again once it is animated: the model reads back what is actually written on screen at each line and what each line takes off the screen, with the lesson's example beside it. A plotted curve or 3D surface is listed with a few of its values and its lowest point, so a surface drawn from the wrong formula (a twisted sheet where the loss is a bowl) is caught like a wrong number. A wrong formula, a number with no name, or a result taken away during the very line that talks about it sends that line back, and it is redrawn, with everything after it, from a corrected storyboard. The redrawn lines get one more check of their own (at most two rounds; turn the check off under Settings > Drawing to save one to five AI calls per part). A description of the screen that slips into the narration ("In the side column: ...") is never read aloud. The screen check treats the recorded narration as right: a screen that disagrees is fixed to the narration, never the reverse, and the animator may not change the example to make a drawing easier. A corrected script is itself checked once more before it is recorded (`render.fact_check_rounds`, 2 by default), because a fix of a broken example is often broken itself, and a mistake is fixed at its root, never by a line that changes course ("wait, let's use a simpler measure"). The lesson plan fixes the example's numbers once for the whole lesson, so a weight or an input never silently changes from one part to the next, and the accuracy check is given the plan's example: a script that swaps in another formula or other numbers is corrected even when it is consistent with itself.
- **Narration first.** Each spoken line is recorded separately, so every animation beat starts exactly when its sentence starts (`self.at(k)` in Manim, `cue(k)` on the canvas).
- **Animated one line at a time (Chalkboard).** The model first writes the narration with a storyboard line under each sentence and a plan of the board. After the accuracy check and the recording, it writes the animation for one narration line at a time. Before each line it gets the code so far and a measured description of the screen at that moment: every object with its variable name, colour and position, where each arrow starts and what its tip touches, a character map of the board, the largest free areas, and the problems left. A vision model also gets the frame itself. Each line is run and measured before the next one is written: text on text, separate labels set so close on one row that they read as one expression ("h = 1.0 -0.8 y = 0.2") or so close anywhere that they almost touch, letters of two labels that touch, two pictures drawn over each other (a plot on the network), text at the very edge of the frame, lines or arrows through labels, a value too big for the circle or box it sits in, text running into a coloured shape, text hidden behind a bubble or shape, a speech bubble on top of its own student, a crowded corner, a full board, animations too long for the line, or a line where nothing changes. A line with problems goes back to the model with what went wrong (twice by default), and the best try is kept. Tries are compared only on the problems the line itself causes, so removing a label the viewer still needs never counts as a fix for an older problem. A part that is interrupted continues from the line where it stopped. This takes one AI call per line instead of one per part; *Settings > Drawing > How Chalkboard parts are animated > Whole part in one go* is the faster, rougher old way. Storybook parts and answers to questions are still written in one go and then measured.
- **Self-repair.** If generated code fails to render, the error goes back to the model for a fix (twice by default); if it still fails, a simple fallback picture keeps the lesson going and you can **Redo** that part later.
- **Layout review.** For Storybook parts, Chalkboard parts made in one go and answers to questions, the renderer measures where every label and equation lands and sends problems (text on text, text too small to read, text off the frame or under the captions, walls of words, and for Chalkboard lines or arrows through labels and a picture or equation too small for the board) back to the model once; a vision model also looks at a contact sheet of frames. A fix that makes things worse is thrown away.
- **Questions.** The player sends the exact paused frame. The model sees that image (if it supports vision), the scene's code, and what has been said so far. It answers with a short animation that starts on the frozen frame and returns to it. The answer is remembered, so later parts can refer back to it.

Prompts live in `vtma/pipeline/prompts/*.md`; they're plain text and easy to tune.

Much of this design follows what popular open-source agent video tools do to make output that holds up: [HyperFrames](https://github.com/heygen-com/hyperframes) (a measured layout gate for overlap and overflow, frames checked as stills, a registry of ready-made blocks instead of hand-written ones), [browser-use/video-use](https://github.com/browser-use/video-use)'s Manim skill (a handful of visible elements at a time, one new idea per scene, the same concept in the same screen region throughout), [OpenMontage](https://github.com/OpenMontageInc/OpenMontage) (review limited to a few rounds, checks on the rendered frames), [MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) (the model writes words, the pipeline does the rest deterministically) and [Remotion's agent skills](https://github.com/remotion-dev/skills) (load only the reference a step needs).

---

## Safety and privacy

- The app listens on **127.0.0.1 only**. Requests that change something need a custom header, and foreign `Host`/`Origin` headers are refused, which blocks cross-site requests and DNS-rebinding attacks from web pages.
- **AI-written code is untrusted.** Manim scenes are checked against an allow-list before they run (no imports, file, network or process access, dunder tricks, `eval`, …), with secrets removed from the environment and a time limit. Set **Rendering > Run generated Manim code > Docker** to also run them in a container without network access (`docker build -t vtma-manim-sandbox -f docker/manim-sandbox.Dockerfile .`). Canvas scenes run in a sandboxed iframe with a Content-Security-Policy that forbids all network access, and are screened for escape hatches.
- **Where your data goes:** prompts (your topic, attachment text and the paused frame) go to the AI connection you chose. When a lesson is looked up first, your topic and the searches the AI writes go to the search engines you chose in *Settings > Web research* (never your attachments: by default lessons made from attached material are not looked up at all), and the pages it reads are fetched from this computer. Narration text goes to the voice engine you chose (Edge and ElevenLabs are online services; the local engines keep everything on your machine). API keys stay in `data/config.json` (git-ignored, readable only by you) or in your environment.
- **Voice cloning needs consent.** The app asks you to confirm you have the right to every voice you add. Don't impersonate people.

---

## Command line

```text
vtma serve [--port 8765] [--no-browser]       start the app
vtma make "topic" [-f slides.pdf] [-u URL] [--engine manim|canvas] [--minutes 5|full]
          [--level "..."] [--language Spanish] [--voice ID] [--research on|off] [-o out.mp4]
vtma search "topic" [--read]                    try the web search (and list connected tools)
vtma export LESSON_ID [--no-questions] [--preview] [--resolution 720p]
vtma list | doctor | providers | test [NAME]
vtma use PRESET [--model M] [--key-env VAR] [--base-url URL] [--reasoning off|low|...] [--vision auto|on|off]
vtma voice setup chatterbox|f5|qwen3|kokoro
vtma voice add clip.wav --name "Me" --i-have-consent | list | use ID|none
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `codex` "not logged in" / "unauthorized" | Run `codex login` in a terminal, then **Test** again. Same pattern for `claude`, `gemini`, `copilot`, `opencode auth login`. |
| `pip install` fails building `manimpango` / `pycairo` (Linux) | `sudo apt install libcairo2-dev libpango1.0-dev pkg-config python3-dev` (Fedora: `cairo-devel pango-devel`), then reinstall. Prefer Python 3.10 to 3.12. |
| Storybook says it can't start a browser | `python -m playwright install chromium`, or set your Chrome/Edge path in Settings > Drawing. |
| Equations look slightly different from a LaTeX paper | Without LaTeX, formulas are typeset in Computer Modern by a built-in renderer (matplotlib's mathtext). For TeX's exact output and every amsmath feature, install LaTeX (MacTeX/BasicTeX, MiKTeX, or `texlive-latex-extra dvisvgm`); `vtma doctor` says which one is used. `VTMA_NO_LATEX=1` forces the built-in renderer. |
| A part shows a simplified picture | The model's code kept failing. Use **Redo…** in the outline, a stronger model, or raise *Attempts to fix code that fails* in Settings > Drawing > Advanced. |
| A smaller or local model leaves lines with overlaps ("kept with N measured problems") | Each problem comes with a measured fix (where the nearest free spot is), but a small model may need more tries: raise *Extra tries for a line with layout problems* in Settings > Drawing to 3 or 4. Use **Redo…** on a part to rebuild it. |
| Labels overlap or are tiny | Keep *How Chalkboard parts are animated* on *One narration line at a time* and *Fix overlapping, cut-off or hidden text* on (Settings > Drawing): every label is measured and the model fixes what it finds. Raise *Extra tries for a line with layout problems* for stubborn parts, or press **Redo…** with "the labels overlap" and *Keep the narration* ticked. |
| OpenCode: "free usage limit is reached" | OpenCode's free models have a usage cap; once it is reached they refuse every request until it resets (the part stops at once with this message; nothing is lost). Press **Retry** on the part later, or sign in to another provider inside OpenCode (`opencode auth login`), or add another connection in Settings > AI and make it a backup. |
| "used its whole answer budget on reasoning" (local or reasoning model) | The model thought until it hit its output limit. Set the connection's *Thinking* to low or off, raise its max tokens or your local server's context size (Ollama `num_ctx`, llama.cpp `-c`), or pick a model that thinks less. Thinking that a local server leaves in the answer as `<think>…</think>` is removed automatically. |
| Edge voice fails | It needs internet. Switch to Kokoro/Chatterbox (offline) in Settings > Voice. |
| Cloned voice sounds off | Re-record 15 to 25 s of clean speech with a matching transcript; for Chatterbox try expressiveness 0.4 to 0.6. Logs: `data/logs/tts-<engine>.log`. |

---

## Development

```bash
pip install -e ".[all,dev]"
pytest                      # unit tests + full offline pipeline (mock model, silent voice)
```

See [CONTRIBUTING.md](CONTRIBUTING.md). The front end is plain ES modules in `vtma/web/`; only its styles (Tailwind CSS) are compiled, and the compiled file is included, so running the app needs no Node.js.

## Credits

- [Manim Community](https://www.manim.community/) (MIT) powers the Chalkboard engine; [matplotlib](https://matplotlib.org/) typesets formulas when LaTeX is not installed.
- Bundled fonts, both under the SIL Open Font License 1.1: CMU Serif (Computer Modern Unicode) for Chalkboard and [Montserrat](https://github.com/JulietaUla/Montserrat) for Storybook.
- The Storybook engine's 2.5D drawing kit is adapted from Finn's "kutzergast" V6 canvas studio; the world map uses [Natural Earth](https://www.naturalearthdata.com/) coastlines (public domain). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Voices: [edge-tts](https://github.com/rany2/edge-tts), [Chatterbox](https://github.com/resemble-ai/chatterbox), [F5-TTS](https://github.com/SWivid/F5-TTS), [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS), [Kokoro](https://github.com/hexgrad/kokoro).
- The teaching approach is inspired by the best visual explainer channels. This project is independent and not affiliated with any of them; its characters and styles are original.

MIT licensed. See [LICENSE](LICENSE).
