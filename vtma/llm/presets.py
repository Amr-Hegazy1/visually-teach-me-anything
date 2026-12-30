"""Ready-made AI connections.

Three families:

* ``cli``: drive an official command-line agent you are already signed in to.
  This is how you use a *subscription* (ChatGPT Plus/Pro through Codex, Claude
  Pro/Max through Claude Code, a Google account through Gemini CLI, GitHub
  Copilot, Qwen Code, or any provider configured in OpenCode) without an API key.
* ``openai``: any server that speaks the OpenAI chat-completions protocol
  (OpenAI, OpenRouter, Groq, Together, DeepSeek, Mistral, xAI, Gemini, Ollama,
  LM Studio, vLLM, llama.cpp, LiteLLM ...).
* ``anthropic`` / ``azure``: native APIs that need their own request format.

In ``command`` lists, a nested list is an optional group: it is kept only when
every placeholder inside it has a value. ``{image}`` groups repeat per image.
Placeholders: {model} {workdir} {prompt_file} {output_file} {image}.

Placeholder {reasoning}: how long to think; a tool without it has no such setting.

``catalog`` is the provider's name in the public model list (catalog.py). ``models_via`` says how a command-line tool
is asked for its models (cli_models.py), and ``catalog_first`` that the public list is better: the tool itself only
knows the models that existed when it was installed, but passes on newer names.
"""

from __future__ import annotations

ASK_STDIN = ("Follow the instructions given on stdin exactly. Reply with only the requested output. "
             "Do not run tools, commands or edit files.")

PRESETS: dict[str, dict] = {
    # ------------------------------------------------------------- subscriptions (CLI agents)
    "codex": {
        "label": "ChatGPT Plus/Pro (Codex CLI)", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
                    "--color", "never", "-C", "{workdir}", "-o", "{output_file}",
                    ["-m", "{model}"], ["-c", "model_reasoning_effort={reasoning}"], ["--image={image}"]],
        "stdin": True, "output": "file", "vision": True, "concurrency": 2, "timeout": 900,
        "install": "npm i -g @openai/codex   (or: brew install codex)", "login": "codex login", "models_via": "codex",
        "notes": "Uses your ChatGPT Plus, Pro, Business or Edu plan. "
                 "",
    },
    "claude-code": {
        "label": "Claude Pro/Max (Claude Code CLI)", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["claude", "-p", "--output-format", "text", "--tools", "", "--no-session-persistence",
                    "--system-prompt", "You are a precise assistant. Follow the user's instructions exactly and reply with only the requested output.",
                    ["--model", "{model}"], ["--effort", "{reasoning}"]],
        "stdin": True, "output": "stdout", "vision": False, "concurrency": 2, "timeout": 900,
        "install": "npm i -g @anthropic-ai/claude-code", "login": "claude  (then /login)",
        "models_via": "claude", "catalog": "anthropic", "catalog_first": True,
        "notes": "Uses your Claude Pro or Max plan through Anthropic's Claude Code CLI.",
    },
    "gemini-cli": {
        "label": "Google account (Gemini CLI)", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["gemini", "-o", "text", "--approval-mode", "default",
                    # none of the user's own extensions and MCP servers: what they print would end up in the answer
                    "-e", "none", "--allowed-mcp-server-names", "none", ["-m", "{model}"], "-p", ASK_STDIN],
        "stdin": True, "output": "stdout", "vision": False, "concurrency": 2, "timeout": 900,
        "install": "npm i -g @google/gemini-cli", "login": "gemini  (choose 'Login with Google')",
        "models_via": "acp", "acp_flag": "--experimental-acp", "catalog": "google", "catalog_first": True,
        "notes": "For a personal Google account or a Google AI plan. Google turns some accounts away here; "
                 "a free Gemini API key (Google Gemini API in this list) then works instead.",
    },
    "copilot": {
        "label": "GitHub Copilot (Copilot CLI)", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["copilot", "-p", ASK_STDIN, "--no-color", ["--model", "{model}"], ["--reasoning-effort", "{reasoning}"]],
        "stdin": True, "output": "stdout", "vision": False, "concurrency": 2, "timeout": 900,
        "install": "npm i -g @github/copilot", "login": "copilot  (then /login)",
        "models_via": "acp", "catalog": "github-copilot",
        "notes": "Uses your GitHub Copilot subscription.",
    },
    "qwen-code": {
        "label": "Qwen Code CLI", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["qwen", "-o", "text", "--approval-mode", "plan", ["-m", "{model}"], "-p", ASK_STDIN],
        "stdin": True, "output": "stdout", "vision": False, "concurrency": 2, "timeout": 900,
        "install": "npm i -g @qwen-code/qwen-code", "login": "qwen  (choose Qwen OAuth)",
        "models_via": "acp",
        "notes": "Qwen OAuth sign-in, or whatever OpenAI-compatible key Qwen Code is configured with.",
    },
    "opencode": {
        "label": "OpenCode (75+ providers, incl. free models)", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["opencode", "run", "--pure", "--format", "json", ["-m", "{model}"], ["--variant", "{reasoning}"],
                    "Follow the instructions in the attached file exactly. Reply with only the requested output. "
                    "Do not run tools, commands or edit files.", "-f", "{prompt_file}", ["-f", "{image}"]],
        "stdin": False, "output": "opencode-json", "vision": False, "concurrency": 2, "timeout": 900,
        "install": "npm i -g opencode-ai   (or: brew install sst/tap/opencode)", "login": "opencode auth login",
        "models_via": "opencode",
        "notes": "Anything you have signed in to inside OpenCode works here: Copilot, Anthropic, OpenAI, "
                 "OpenRouter, Bedrock, Vertex and local models. OpenCode plugins are left out: they slow it down or stop it.",
    },
    "custom-cli": {
        "label": "Custom command", "group": "Subscription (signed-in CLI)", "type": "cli",
        "command": ["my-llm", "--model", "{model}"], "stdin": True, "output": "stdout", "vision": False,
        "notes": "Any program that reads the prompt on stdin (or from {prompt_file}) and prints the answer.",
    },
    # ------------------------------------------------------------- hosted APIs
    "openai": {"catalog": "openai", "label": "OpenAI API", "group": "API key", "type": "openai", "base_url": "https://api.openai.com/v1",
               "api_key_env": "OPENAI_API_KEY", "model": "gpt-5", "vision": True},
    "anthropic": {"catalog": "anthropic", "label": "Anthropic API", "group": "API key", "type": "anthropic", "base_url": "https://api.anthropic.com",
                  "api_key_env": "ANTHROPIC_API_KEY", "model": "claude-sonnet-5-5", "vision": True, "max_tokens": 32000},
    "gemini": {"catalog": "google", "label": "Google Gemini API", "group": "API key", "type": "openai",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "api_key_env": "GEMINI_API_KEY",
               "model": "gemini-2.5-pro", "vision": True},
    "openrouter": {"catalog": "openrouter", "label": "OpenRouter", "group": "API key", "type": "openai", "base_url": "https://openrouter.ai/api/v1",
                   "api_key_env": "OPENROUTER_API_KEY", "model": "",
                   "headers": {"HTTP-Referer": "https://github.com/visually-teach-me-anything", "X-Title": "Visually Teach Me Anything"},
                   "notes": "Hundreds of models behind one key."},
    "azure": {"catalog": "azure", "label": "Azure OpenAI", "group": "API key", "type": "azure", "base_url": "https://YOUR-RESOURCE.openai.azure.com",
              "api_key_env": "AZURE_OPENAI_API_KEY", "api_version": "2024-10-21", "deployment": "", "vision": True},
    "groq": {"catalog": "groq", "label": "Groq", "group": "API key", "type": "openai", "base_url": "https://api.groq.com/openai/v1",
             "api_key_env": "GROQ_API_KEY", "model": "openai/gpt-oss-120b"},
    "deepseek": {"catalog": "deepseek", "label": "DeepSeek", "group": "API key", "type": "openai", "base_url": "https://api.deepseek.com/v1",
                 "api_key_env": "DEEPSEEK_API_KEY", "model": "deepseek-chat"},
    "mistral": {"catalog": "mistral", "label": "Mistral", "group": "API key", "type": "openai", "base_url": "https://api.mistral.ai/v1",
                "api_key_env": "MISTRAL_API_KEY", "model": "mistral-large-latest"},
    "xai": {"catalog": "xai", "label": "xAI (Grok)", "group": "API key", "type": "openai", "base_url": "https://api.x.ai/v1",
            "api_key_env": "XAI_API_KEY", "model": "grok-4"},
    "together": {"catalog": "togetherai", "label": "Together AI", "group": "API key", "type": "openai", "base_url": "https://api.together.xyz/v1",
                 "api_key_env": "TOGETHER_API_KEY", "model": ""},
    "fireworks": {"catalog": "fireworks-ai", "label": "Fireworks AI", "group": "API key", "type": "openai", "base_url": "https://api.fireworks.ai/inference/v1",
                  "api_key_env": "FIREWORKS_API_KEY", "model": ""},
    "cerebras": {"catalog": "cerebras", "label": "Cerebras", "group": "API key", "type": "openai", "base_url": "https://api.cerebras.ai/v1",
                 "api_key_env": "CEREBRAS_API_KEY", "model": ""},
    "moonshot": {"catalog": "moonshotai", "label": "Moonshot (Kimi)", "group": "API key", "type": "openai", "base_url": "https://api.moonshot.ai/v1",
                 "api_key_env": "MOONSHOT_API_KEY", "model": ""},
    "zai": {"catalog": "zai", "label": "Z.ai (GLM)", "group": "API key", "type": "openai", "base_url": "https://api.z.ai/api/paas/v4",
            "api_key_env": "ZAI_API_KEY", "model": ""},
    "dashscope": {"catalog": "alibaba", "label": "Alibaba Qwen (DashScope)", "group": "API key", "type": "openai",
                  "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "api_key_env": "DASHSCOPE_API_KEY", "model": ""},
    "github-models": {"label": "GitHub Models", "group": "API key", "type": "openai", "base_url": "https://models.github.ai/inference",
                      "api_key_env": "GITHUB_TOKEN", "model": "openai/gpt-4.1"},
    "huggingface": {"catalog": "huggingface", "label": "Hugging Face Inference", "group": "API key", "type": "openai", "base_url": "https://router.huggingface.co/v1",
                    "api_key_env": "HF_TOKEN", "model": ""},
    "nvidia": {"catalog": "nvidia", "label": "NVIDIA NIM", "group": "API key", "type": "openai", "base_url": "https://integrate.api.nvidia.com/v1",
               "api_key_env": "NVIDIA_API_KEY", "model": ""},
    # ------------------------------------------------------------- local servers
    "ollama": {"label": "Ollama", "group": "Local", "type": "openai", "base_url": "http://localhost:11434/v1", "model": "",
               "concurrency": 1, "timeout": 1800, "notes": "Start Ollama and download a strong coding model in it first."},
    "lmstudio": {"label": "LM Studio", "group": "Local", "type": "openai", "base_url": "http://localhost:1234/v1", "model": "",
                 "concurrency": 1, "timeout": 1800},
    "vllm": {"label": "vLLM", "group": "Local", "type": "openai", "base_url": "http://localhost:8000/v1", "model": "", "timeout": 1800},
    "llamacpp": {"label": "llama.cpp server", "group": "Local", "type": "openai", "base_url": "http://localhost:8080/v1", "model": "",
                 "concurrency": 1, "timeout": 1800},
    "litellm": {"label": "LiteLLM proxy", "group": "Local", "type": "openai", "base_url": "http://localhost:4000/v1",
                "api_key_env": "LITELLM_API_KEY", "model": "",
                "notes": "Route to Bedrock, Vertex AI, Cohere and 100+ others through one OpenAI-compatible proxy."},
    "custom": {"label": "Custom OpenAI-compatible", "group": "Local", "type": "openai", "base_url": "http://localhost:8000/v1", "model": ""},
    # ------------------------------------------------------------- testing
    "mock": {"label": "Offline demo (no AI)", "group": "Testing", "type": "mock", "model": "mock",
             "notes": "Canned responses. Useful to check your install without spending tokens."},
}


def preset_list() -> list[dict]:
    return [{"id": k, **v} for k, v in PRESETS.items()]
