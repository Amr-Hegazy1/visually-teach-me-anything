"""Use a signed-in command-line agent (Codex, Claude Code, Gemini CLI, ...) as the model.

The agent runs in an empty temporary folder, so it never sees your files, and is
told not to use tools. We only want its text answer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from ..util import ProcessStopped, arun, strip_ansi
from .base import LLM, LLMError, RetryableError, careful

OPENCODE_LIMIT = ("OpenCode's free usage limit is reached, so its free models refuse every request until it resets. "
                  "Sign in to another provider inside OpenCode (opencode auth login), subscribe to OpenCode Go, or "
                  "choose another connection in Settings > AI.")


def opencode_fatal(line: str) -> str | None:
    """A line of OpenCode's log (--print-logs) after which it can only keep retrying until our timeout."""
    if "Free usage limit reached" in line:
        return OPENCODE_LIMIT
    return None


def expand_command(template: list, values: dict[str, str], images: list[str]) -> list[str]:
    out: list[str] = []

    def fill(token: str, extra: dict) -> str | None:
        merged = {**values, **extra}
        result = token
        for k, v in merged.items():
            ph = "{" + k + "}"
            if ph in result:
                if v in (None, ""):
                    return None
                result = result.replace(ph, str(v))
        return result

    for item in template:
        if isinstance(item, list):
            group_has_image = any("{image}" in str(t) for t in item)
            for img in (images if group_has_image else [None]):
                extra = {"image": img} if group_has_image else {}
                filled = [fill(str(t), extra) for t in item]
                if all(f is not None for f in filled):
                    out.extend(filled)  # type: ignore[arg-type]
        else:
            filled = fill(str(item), {})
            if filled is not None:
                out.append(filled)
            elif "{" not in str(item):
                out.append(str(item))
    return out


def parse_opencode_json(stdout: str) -> str:
    texts = []
    errors = []
    cut_off = False
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        part = ev.get("part") or {}
        if ev.get("type") == "text" and part.get("text"):
            texts.append(part["text"])
        if ev.get("type") == "step_finish" and part.get("reason") == "length":
            cut_off = True
        if ev.get("type") == "error" or ev.get("error"):
            errors.append(json.dumps(ev.get("error") or ev)[:300])
    if not texts and errors:
        raise LLMError("OpenCode error: " + "; ".join(errors))
    if not texts and cut_off:
        # Reasoning models can spend their whole output budget thinking and never write the answer.
        raise LLMError("The model used its whole answer budget on hidden reasoning and wrote nothing. "
                       "Pick another model, or set Thinking to a lower level in Settings > AI.")
    return "\n".join(texts)


def _ends(text: str) -> str:
    """Start and end of what a tool said: some put the reason first and a page of help after it."""
    text = re.sub(r"^\s*(at .*|file://.*:\d+)$\n?", "", text.strip(), flags=re.M)  # where in its own code it went wrong
    if len(text) <= 800:
        return text
    short = f"{text[:300]}\n…\n{text[-500:]}"
    named = re.findall(r"^\s*(?:\w*Error|error): .+", text, flags=re.M)  # the reason itself, wherever it stands
    return short if not named or named[-1] in short else f"{named[-1].strip()[:400]}\n{short}"


_pure: dict[str, bool] = {}


async def _takes_pure(exe: str) -> bool:
    """Whether this OpenCode can start without its plugins (older ones cannot). Asked once."""
    if exe not in _pure:
        try:
            _c, out, err = await arun([exe, "run", "--help"], timeout=40)
            _pure[exe] = b"--pure" in out + err
        except (TimeoutError, OSError):
            return True
    return _pure[exe]


class CLILLM(LLM):
    async def list_models(self) -> list[dict]:
        from . import catalog
        from .cli_models import list_cli_models
        from .presets import PRESETS

        preset = PRESETS.get(self.profile.preset, {})
        via, listed = preset.get("models_via"), preset.get("catalog")
        if not via:
            return []
        models: list[dict] = []
        if preset.get("catalog_first"):
            models = await catalog.models(listed)
            if listed == "google":  # the same list has Google's open models, which Gemini CLI does not serve
                models = [m for m in models if m["id"].startswith("gemini")]
        if not models:
            exe = self._resolve()[0]
            try:
                models, self.models_note = await list_cli_models(exe, via, preset.get("acp_flag", "--acp"))
            except (LLMError, RuntimeError, TimeoutError):
                models = await catalog.models(listed) if listed else []
                if not models:
                    raise
                self.models_note = "Your plan may not include all of them."
        # A tool without a setting for it cannot be told how long to think, and only some can turn thinking off.
        settable = "{reasoning}" in json.dumps(self.profile.command)
        can_stop = self.profile.preset in ("codex", "opencode")
        return [{**m, "efforts": [e for e in m["efforts"] or [] if e != "on" and (e != "off" or can_stop)]
                 if settable and m["efforts"] is not None else (None if settable else [])} for m in models]

    def _reasoning(self) -> str:
        r = (self.profile.reasoning or "").strip().lower()
        if careful.get() and r in ("off", "minimal", "low"):  # a check works numbers through: the model's own default
            return ""
        return {"off": "none", "on": ""}.get(r, r)

    def _resolve(self) -> list[str]:
        cmd = list(self.profile.command or [])
        if not cmd:
            raise LLMError(f"No command configured for '{self.profile.name}'.")
        exe = cmd[0]
        found = shutil.which(exe)
        if not found:
            from .presets import PRESETS

            hint = PRESETS.get(self.profile.preset, {}).get("install", "")
            raise LLMError(f"'{exe}' is not installed or not on PATH." + (f" Install: {hint}" if hint else ""))
        cmd[0] = found
        return cmd

    async def _complete(self, system, user, images, max_tokens):
        p = self.profile
        cmd = self._resolve()
        prompt = f"<instructions>\n{system}\n</instructions>\n\n{user}"
        # A tool can leave a helper running in the folder for a moment. On Windows it then cannot be deleted, which
        # must not turn a good answer into an error.
        with tempfile.TemporaryDirectory(prefix="vtma-llm-", ignore_cleanup_errors=True) as wd:
            work = Path(wd)
            prompt_file = work / "prompt.md"
            prompt_file.write_text(prompt, encoding="utf-8")
            out_file = work / "answer.txt"
            img_paths = []
            for i, img in enumerate(images):
                dst = work / f"image{i}{Path(img).suffix or '.png'}"
                shutil.copy(img, dst)
                img_paths.append(str(dst))
            values = {"model": p.model, "workdir": str(work), "prompt_file": str(prompt_file),
                      "output_file": str(out_file), "reasoning": self._reasoning()}
            argv = expand_command(cmd, values, img_paths) + [str(a) for a in (p.extra_args or [])]
            if "--pure" in argv and not await _takes_pure(argv[0]):
                argv.remove("--pure")
            opencode = p.output == "opencode-json" and Path(argv[0]).name.lower().startswith("opencode")
            if opencode and "--print-logs" not in argv:
                argv.insert(2 if len(argv) > 1 and argv[1] == "run" else 1, "--print-logs")  # to see refusals as they come
            env = dict(os.environ)
            env.setdefault("NO_COLOR", "1")
            env["TERM"] = "dumb"
            try:
                code, out, err = await arun(argv, timeout=p.timeout, cwd=work, env=env,
                                            input=prompt.encode() if p.stdin else None,
                                            watch=opencode_fatal if opencode else None)
            except ProcessStopped as exc:
                raise LLMError(str(exc)) from exc
            except TimeoutError as exc:
                raise RetryableError(f"{exc} without answering", timeout=True) from exc
            stdout = strip_ansi(out.decode(errors="ignore"))
            stderr = strip_ansi(err.decode(errors="ignore"))
            if opencode:  # keep its errors, not the whole log
                stderr = "\n".join(ln for ln in stderr.splitlines() if not ln.startswith("timestamp=") or "level=ERROR" in ln)
            if p.output == "file":
                text = out_file.read_text(encoding="utf-8", errors="ignore") if out_file.exists() else ""
            elif p.output == "opencode-json":
                text = parse_opencode_json(stdout)
            else:
                text = re.sub(r"^MCP server '.*' requires authentication.*$", "", stdout, flags=re.M)  # Gemini CLI
            if code != 0 and not text.strip():
                low = (stderr + stdout).lower()
                if any(w in low for w in ("login", "log in", "sign in", "unauthorized", "not authenticated", "auth")):
                    from .presets import PRESETS

                    login = PRESETS.get(p.preset, {}).get("login", "")
                    raise LLMError(f"{Path(argv[0]).name} needs you to sign in first" + (f": run `{login}`" if login else "")
                                   + f". Details: {_ends(stderr or stdout)}")
                if any(w in low for w in ("rate limit", "429", "overloaded", "try again", "usage limit")):
                    raise RetryableError((stderr or stdout)[-400:], wait=30)
                raise LLMError(f"{Path(argv[0]).name} exited with code {code}: {_ends(stderr or stdout)}")
            if not text.strip():
                raise RetryableError(f"{Path(argv[0]).name} returned an empty answer. {stderr[-300:]}")
            return text
