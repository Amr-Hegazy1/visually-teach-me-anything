# Connecting an AI

Every lesson is written by a language model: the outline, the narration, and the animation code. Pick a connection in **Settings > AI connection** or with `vtma use <preset>`. `vtma test` sends one tiny request to check it works.

## Subscriptions through official CLIs

These use a plan you already pay for, through the provider's own command-line tool. **Settings > AI connection** installs the tool, updates it and opens its sign-in for you (the commands below do the same by hand); this app runs the tool in a read-only, empty temporary folder and only reads its answer. No API key is stored.

**Model.** Codex, OpenCode, Copilot and Qwen Code are asked which models your account has, without sending a prompt, so this uses none of your plan. Claude Code and Gemini CLI only know the models that existed when they were installed, so their list comes from [models.dev](https://models.dev), the public catalogue OpenCode and Hermes Agent also use. It is a plain download (kept for four hours in `data/cache/`); nothing about you is sent. Your plan may not include every model on it. **Other** lets you type any name.

**Thinking.** Shows the levels the chosen model accepts and passes your choice on in the form each tool or service expects (`--effort`, `--variant`, `reasoning_effort` and so on). A service that refuses a level is asked again without it. Gemini CLI and Qwen Code have no such setting.

| Preset | Plan | Install | Sign in | Notes |
|---|---|---|---|---|
| `codex` *(default)* | ChatGPT Plus / Pro / Business / Edu | `npm i -g @openai/codex` or `brew install codex` | `codex login` | Sees images (paused frames, slides). Leave the model empty for Codex's default. |
| `claude-code` | Claude Pro / Max | `npm i -g @anthropic-ai/claude-code` | run `claude`, then `/login` | Aliases such as `sonnet` and `opus` work too. |
| `gemini-cli` | Google account (free tier), Google AI Pro/Ultra | `npm i -g @google/gemini-cli` | run `gemini`, choose *Login with Google* | Google asks some accounts for a Google Cloud project. The `gemini` preset with a free API key works without one. |
| `copilot` | GitHub Copilot | `npm i -g @github/copilot` | run `copilot`, then `/login` | Set e.g. `gpt-5` or `claude-sonnet-4.5`. |
| `qwen-code` | Qwen OAuth | `npm i -g @qwen-code/qwen-code` | run `qwen` | |
| `opencode` | Anything signed in to inside OpenCode: Copilot, Anthropic, OpenAI, OpenRouter, Bedrock, Vertex, local models, free models | `npm i -g opencode-ai` | `opencode auth login` | Model format `provider/model`, e.g. `opencode/big-pickle` (free) or `github-copilot/gpt-5`. Runs without OpenCode plugins (`--pure`), so models that only a plugin provides do not work here. |
| `custom-cli` | Any program | – | – | Command as a JSON list. Placeholders: `{model}`, `{reasoning}`, `{prompt_file}`, `{output_file}`, `{workdir}`, `{image}`. Prompt arrives on stdin unless you turn that off. |

**Rate limits.** Subscriptions have usage limits. A 5-minute lesson takes roughly 10–20 requests (plan, one per segment, repairs, reviews and one per question). If you hit a limit, the app retries with back-off and shows the CLI's message. Lower *Parts made at the same time* in Settings > Drawing to spread requests out.

**Antigravity, Cursor, Windsurf and other IDE-only products** have no supported headless mode for third-party apps, so they can't be connected. Use Gemini CLI or OpenCode with the same accounts instead.

## API keys

Paste the key in Settings (it is saved in `data/config.json`, which is git-ignored and readable only by you) or put it in `.env`:

```bash
cp .env.example .env    # then fill in e.g. OPENROUTER_API_KEY=...
vtma use openrouter --model anthropic/claude-sonnet-4.5
```

Presets: `openai`, `anthropic`, `gemini` (Google AI Studio key), `openrouter`, `azure` (resource URL + deployment), `groq`, `deepseek`, `mistral`, `xai`, `together`, `fireworks`, `cerebras`, `moonshot`, `zai`, `dashscope`, `github-models`, `huggingface`, `nvidia`. Settings loads the provider's models into the **Model** list once the key is filled in. Azure has no list: give the deployment name.

## Local models

| Preset | Default address |
|---|---|
| `ollama` | `http://localhost:11434/v1` |
| `lmstudio` | `http://localhost:1234/v1` |
| `vllm` | `http://localhost:8000/v1` |
| `llamacpp` | `http://localhost:8080/v1` |
| `litellm` | `http://localhost:4000/v1` (a proxy to Bedrock, Vertex, Cohere and 100+ others) |
| `custom` | any OpenAI-compatible server |

Animation is code, so choose a strong coding model with a long context (≥ 32k tokens). Of the open models we tested, Qwen made the best lessons (Qwen 4 35B-A3B, or Qwen 3.6 35B-A3B; see "Open models" in the README). Qwen 3 and 4 think before they answer: set *Thinking* to off for speed (`"reasoning": "off"`, or `--reasoning off` with `vtma use`); the checks of the numbers still think. Local runs default to one request at a time and a long timeout. Qwen 3.5, 3.6 and 4 (and Gemma 3 and 4) read images: on OpenRouter and Ollama the connection finds that out by itself and turns on *The model can see images*, so the model looks at each line's frame while it animates (`vtma use ... --vision on|off` to choose yourself).

## Different models for different jobs

Settings > AI connection > roles:

- **Plan the lesson**: one call per lesson; a strong reasoning model helps.
- **Write narration + animation**: most of the work; use your best coding model.
- **Answer questions**: latency matters; a fast model with vision is ideal.
- **Fix code that failed**: a strong coding model.

## Troubleshooting

- *"command was not found"*: install the CLI, then restart `vtma serve` so it sees the new `PATH`.
- *"not logged in" / "unauthorized" / 401*: sign in again with the CLI's login command, or check the key.
- *Empty or cut-off replies*: raise *Max output tokens* in the connection's Advanced section (Anthropic needs it set; the preset uses 32000).
- See exactly what was sent and received: `data/lessons/<id>/plan-reply-0.txt` and `segments/<sid>/reply-0.txt`.
