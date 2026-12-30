"""Text to speech backends and narration assembly.

| backend     | where            | clones a reference voice | notes                                   |
|-------------|------------------|--------------------------|-----------------------------------------|
| edge        | Microsoft online | no                       | default, free, natural neural voices    |
| openai      | any /audio/speech| depends on server        | OpenAI, Kokoro-FastAPI, Chatterbox server|
| elevenlabs  | online           | yes (instant clone)      | API key                                  |
| chatterbox  | local worker     | yes                      | MIT, 23 languages, GPU/MPS recommended   |
| f5          | local worker     | yes                      | needs transcript of the reference        |
| qwen3       | local worker     | yes                      | Qwen3-TTS Base, 10 languages             |
| kokoro      | local worker     | no                       | small and fast, great quality            |
| system      | OS voice         | no                       | macOS `say`, espeak-ng, Windows SAPI     |
| command     | your program     | via {ref}                | e.g. piper                               |
| silent      | none             | -                        | timing only, for tests                   |
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .. import progress
from ..config import home, venvs_dir
from ..util import SAMPLE_RATE, concat_lines, ffmpeg_exe, run, silence, to_wav, write_pcm
from ..voices import get_voice
from .workers import voice_models

VOICE_NAMES = {"chatterbox": "Chatterbox", "kokoro": "Kokoro", "f5": "F5", "qwen3": "Qwen3"}
WORKER = Path(__file__).parent / "workers" / "tts_worker.py"
WORKER_PACKAGES = {
    "chatterbox": ["chatterbox-tts", "soundfile", "setuptools<81"],  # perth watermarker needs pkg_resources
    "kokoro": ["kokoro>=0.9.4", "soundfile"],
    "f5": ["f5-tts", "soundfile"],
    "qwen3": ["qwen-tts", "soundfile"],
}
CLONING = {"elevenlabs", "chatterbox", "f5", "qwen3", "command"}

EDGE_VOICES = {
    "english": "en-US-AndrewMultilingualNeural", "spanish": "es-ES-AlvaroNeural", "french": "fr-FR-HenriNeural",
    "german": "de-DE-ConradNeural", "italian": "it-IT-DiegoNeural", "portuguese": "pt-BR-AntonioNeural",
    "arabic": "ar-EG-ShakirNeural", "hindi": "hi-IN-MadhurNeural", "chinese": "zh-CN-YunxiNeural",
    "japanese": "ja-JP-KeitaNeural", "korean": "ko-KR-InJoonNeural", "russian": "ru-RU-DmitryNeural",
    "turkish": "tr-TR-AhmetNeural", "dutch": "nl-NL-MaartenNeural", "polish": "pl-PL-MarekNeural",
    "indonesian": "id-ID-ArdiNeural", "vietnamese": "vi-VN-NamMinhNeural", "ukrainian": "uk-UA-OstapNeural",
    "swedish": "sv-SE-MattiasNeural", "greek": "el-GR-NestorasNeural", "hebrew": "he-IL-AvriNeural",
    "persian": "fa-IR-FaridNeural", "bengali": "bn-IN-BashkarNeural", "urdu": "ur-PK-AsadNeural",
}


class TTSError(RuntimeError):
    pass


def clean_for_speech(text: str) -> str:
    t = re.sub(r"[*_`#>]+", "", text)
    t = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", t)
    t = t.replace("—", ", ").replace("–", " to ").replace("…", "...")
    return re.sub(r"\s+", " ", t).strip()


class Backend:
    name = "base"
    concurrency = 4
    clones = False
    trim = True  # cut leading/trailing silence from each spoken line

    def __init__(self, cfg: dict, language: str = "English"):
        self.cfg = cfg
        self.tts = cfg.get("tts") or {}
        self.language = language or "English"
        ref_id = self.tts.get("reference") or ""
        self.ref = get_voice(ref_id) if ref_id else None

    def voice_key(self) -> str:
        """Identifies the voice, so cached clips are reused only for the same voice."""
        return json.dumps([self.name, self.tts.get("voice"), (self.ref or {}).get("id"), self.language], sort_keys=True)

    async def synth(self, text: str, out: Path) -> Path:
        """Write speech for ``text`` to ``out`` (any audio format). Returns the written path."""
        raise NotImplementedError

    async def close(self):
        pass


class EdgeBackend(Backend):
    name = "edge"

    async def synth(self, text, out):
        import edge_tts

        voice = self.tts.get("voice") or EDGE_VOICES.get(self.language.lower(), EDGE_VOICES["english"])
        if not re.match(r"^[a-z]{2,3}-[A-Z]{2}", voice):
            voice = EDGE_VOICES.get(self.language.lower(), EDGE_VOICES["english"])
        mp3 = out.with_suffix(".mp3")
        last = None
        for attempt in range(4):
            try:
                await edge_tts.Communicate(text, voice, rate=self.tts.get("rate") or "+0%").save(str(mp3))
                if mp3.exists() and mp3.stat().st_size > 500:
                    return mp3
            except Exception as exc:  # network hiccups are common; retry
                last = exc
            await asyncio.sleep(1.5 * (attempt + 1))
        raise TTSError(f"Edge TTS failed ({last}). Check your internet connection or pick another voice backend.")


class OpenAIBackend(Backend):
    name = "openai"

    async def synth(self, text, out):
        o = self.tts.get("openai") or {}
        key = o.get("api_key") or os.environ.get(o.get("api_key_env") or "OPENAI_API_KEY", "")
        base = (o.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        body = {"model": o.get("model") or "gpt-4o-mini-tts", "voice": self.tts.get("voice") or o.get("voice") or "alloy",
                "input": text, "response_format": "wav"}
        if o.get("instructions") and "gpt-4o" in body["model"]:
            body["instructions"] = o["instructions"]
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        async with httpx.AsyncClient(timeout=180) as client:
            for attempt in range(4):
                r = await client.post(f"{base}/audio/speech", json=body, headers=headers)
                if r.status_code == 429 or r.status_code >= 500:
                    await asyncio.sleep(2 ** attempt)
                    continue
                if r.status_code >= 400:
                    raise TTSError(f"TTS server said {r.status_code}: {r.text[:300]}")
                path = out.with_suffix(".wav" if r.content[:4] == b"RIFF" else ".mp3")
                path.write_bytes(r.content)
                return path
        raise TTSError("TTS server kept failing (rate limit or server error).")


class ElevenLabsBackend(Backend):
    name = "elevenlabs"
    clones = True

    def _key(self):
        o = self.tts.get("elevenlabs") or {}
        key = o.get("api_key") or os.environ.get(o.get("api_key_env") or "ELEVENLABS_API_KEY", "")
        if not key:
            raise TTSError("Set your ElevenLabs API key in Settings > Voice (or ELEVENLABS_API_KEY).")
        return key

    async def _voice_id(self, client) -> str:
        o = self.tts.get("elevenlabs") or {}
        if self.ref:
            if self.ref.get("elevenlabs_voice_id"):
                return self.ref["elevenlabs_voice_id"]
            with open(self.ref["path"], "rb") as f:
                r = await client.post("https://api.elevenlabs.io/v1/voices/add", headers={"xi-api-key": self._key()},
                                      data={"name": f"vtma-{self.ref['name']}"[:50]},
                                      files={"files": ("reference.wav", f, "audio/wav")})
            if r.status_code >= 400:
                raise TTSError(f"ElevenLabs could not clone the voice: {r.text[:300]}")
            vid = r.json()["voice_id"]
            from ..voices import update_voice

            update_voice(self.ref["id"], elevenlabs_voice_id=vid)
            self.ref["elevenlabs_voice_id"] = vid
            return vid
        return o.get("voice_id") or self.tts.get("voice") or "JBFqnCBsd6RMkjVDRZzb"

    async def synth(self, text, out):
        o = self.tts.get("elevenlabs") or {}
        async with httpx.AsyncClient(timeout=180) as client:
            vid = await self._voice_id(client)
            for attempt in range(4):
                r = await client.post(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=mp3_44100_128",
                                      headers={"xi-api-key": self._key()},
                                      json={"text": text, "model_id": o.get("model") or "eleven_multilingual_v2"})
                if r.status_code == 429 or r.status_code >= 500:
                    await asyncio.sleep(2 ** attempt + 1)
                    continue
                if r.status_code >= 400:
                    raise TTSError(f"ElevenLabs said {r.status_code}: {r.text[:300]}")
                path = out.with_suffix(".mp3")
                path.write_bytes(r.content)
                return path
        raise TTSError("ElevenLabs kept failing.")


def worker_python(backend: str) -> str | None:
    """Python interpreter that can run a local model: its own venv, or this one if the package is importable."""
    venv = venvs_dir() / backend
    exe = venv / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    if exe.exists():
        return str(exe)
    module = {"chatterbox": "chatterbox", "kokoro": "kokoro", "f5": "f5_tts", "qwen3": "qwen_tts"}[backend]
    import importlib.util

    if importlib.util.find_spec(module):
        return sys.executable
    return None


def worker_installed(backend: str) -> bool:
    """Whether the voice's program is complete: an install that was cut short leaves an environment without it."""
    module = {"chatterbox": "chatterbox", "kokoro": "kokoro", "f5": "f5_tts", "qwen3": "qwen_tts"}[backend]
    venv = venvs_dir() / backend
    if venv.exists():
        return any((sp / module).is_dir() for sp in [venv / "Lib" / "site-packages", *venv.glob("lib/python*/site-packages")])
    return worker_python(backend) is not None


def voice_status(cfg: dict, backend: str, language: str = "English") -> dict:
    """What a local voice still needs before it can speak."""
    opts = (cfg.get("tts") or {}).get(backend) or {}
    downloaded, size = voice_models.present(backend, opts, language), None
    if not downloaded:
        try:
            size = sum(f[2] for f in voice_models.sizes(backend, opts, language)) or None
        except (OSError, ValueError):  # offline: the card then leaves the size out
            pass
    return {"installed": worker_installed(backend), "downloaded": downloaded, "size": size,
            "running": progress.running(f"voice:{backend}")}


class WorkerBackend(Backend):
    """Talks to tts_worker.py running in the model's own virtual environment."""

    concurrency = 1
    _procs: dict[str, asyncio.subprocess.Process] = {}
    _locks: dict[str, asyncio.Lock] = {}
    _prepared: set[tuple] = set()  # (process id, options) whose model is loaded

    def __init__(self, cfg, language="English", backend="chatterbox"):
        super().__init__(cfg, language)
        self.name = backend
        self.clones = backend in CLONING

    async def _proc(self):
        lock = self._locks.setdefault(self.name, asyncio.Lock())
        async with lock:
            p = self._procs.get(self.name)
            if p and p.returncode is None:
                return p
            py = worker_python(self.name)
            if not py or not worker_installed(self.name):
                raise TTSError(f"The {VOICE_NAMES[self.name]} voice is not set up yet. Set it up in Settings > Voice.")
            env = dict(os.environ)
            env["PYTHONUNBUFFERED"] = "1"
            env["HF_HUB_DISABLE_XET"] = "1"  # that way of downloading can hang without a word; plain HTTPS does not
            log_dir = home() / "logs"
            log_dir.mkdir(exist_ok=True)
            log_file = open(log_dir / f"tts-{self.name}.log", "ab")
            p = await asyncio.create_subprocess_exec(py, str(WORKER), self.name, stdin=asyncio.subprocess.PIPE,
                                                     stdout=asyncio.subprocess.PIPE, stderr=log_file,
                                                     env=env, limit=2 ** 20)
            log_file.close()
            line = await asyncio.wait_for(p.stdout.readline(), 300)
            if b"ready" not in line:
                raise TTSError(f"The {VOICE_NAMES[self.name]} voice could not start. See {log_dir / f'tts-{self.name}.log'}")
            self._procs[self.name] = p
            return p

    async def synth(self, text, out):
        if self.name in ("f5", "qwen3") and not self.ref:
            raise TTSError(f"{self.name} clones a voice: add a reference voice in Settings > Voice and select it.")
        await self.prepare()
        p = await self._proc()
        wav = out.with_suffix(".wav")
        req = {"text": text, "out": str(wav), "ref": (self.ref or {}).get("path"), "ref_text": (self.ref or {}).get("transcript", ""),
               "language": self.language, "opts": self.tts.get(self.name) or {}}
        async with self._locks[self.name]:
            await self._ask(p, req)
        return wav

    async def _ask(self, p, req: dict, task: progress.Task | None = None) -> None:
        """One request to the worker, passing on what it says about its progress."""
        name = VOICE_NAMES[self.name]
        p.stdin.write((json.dumps(req) + "\n").encode())
        await p.stdin.drain()
        while True:
            try:
                line = await asyncio.wait_for(p.stdout.readline(), 900)
            except asyncio.TimeoutError:
                p.kill()
                self._procs.pop(self.name, None)
                raise TTSError(f"The {name} voice stopped responding.") from None
            if not line:
                self._procs.pop(self.name, None)
                raise TTSError(f"The {name} voice stopped unexpectedly (out of memory?). "
                               f"Details in {home() / 'logs' / f'tts-{self.name}.log'}")
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if reply.get("progress"):
                if task and reply["progress"] == "download":
                    task.update("Downloading the voice", reply.get("done"), reply.get("total"))
                elif task:
                    task.update("Loading the voice (can take a few minutes the first time)")
                continue
            if not reply.get("ok"):
                raise TTSError(f"{name}: {reply.get('error')} (details in {home() / 'logs' / f'tts-{self.name}.log'})")
            return

    async def prepare(self) -> None:
        """Download and load the voice if that has not happened yet, as a task the app shows."""
        p = await self._proc()
        opts = self.tts.get(self.name) or {}
        key = (p.pid, self.language.lower(), json.dumps(opts, sort_keys=True))
        async with self._locks[self.name]:
            if key in self._prepared:
                return
            tid = f"voice:{self.name}"
            outer = progress.get(tid) if progress.running(tid) else None  # part of a setup that has its own bar
            task = outer or progress.start(tid, f"Getting the {VOICE_NAMES[self.name]} voice ready")
            try:
                await self._ask(p, {"prepare": True, "language": self.language, "opts": opts}, task)
            except BaseException as exc:
                if not outer:
                    task.finish(str(exc) or "Stopped")
                raise
            self._prepared.add(key)
            if not outer:
                task.finish()

    async def close(self):
        for name, p in list(self._procs.items()):
            if p.returncode is None:
                p.stdin.close()
                try:
                    await asyncio.wait_for(p.wait(), 5)
                except asyncio.TimeoutError:
                    p.kill()
            self._procs.pop(name, None)


class SystemBackend(Backend):
    name = "system"

    async def synth(self, text, out):
        sysname = platform.system()
        if sysname == "Darwin":
            path = out.with_suffix(".aiff")
            cmd = ["say", "-o", str(path)] + (["-v", self.tts["voice"]] if self.tts.get("voice") else []) + [text]
        elif sysname == "Windows":
            path = out.with_suffix(".wav")
            ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                  f"$s.SetOutputToWaveFile('{path}'); $s.Speak([Console]::In.ReadToEnd()); $s.Dispose()")
            r = await asyncio.to_thread(subprocess.run, ["powershell", "-NoProfile", "-Command", ps],
                                        input=text.encode(), capture_output=True, timeout=120)
            if r.returncode:
                raise TTSError(r.stderr.decode(errors="ignore")[-300:])
            return path
        else:
            exe = shutil.which("espeak-ng") or shutil.which("espeak")
            if not exe:
                raise TTSError("No system voice found. Install espeak-ng or choose another backend.")
            path = out.with_suffix(".wav")
            cmd = [exe, "-w", str(path)] + (["-v", self.tts["voice"]] if self.tts.get("voice") else []) + [text]
        r = await asyncio.to_thread(run, cmd, 120)
        if r.returncode:
            raise TTSError(r.stderr.decode(errors="ignore")[-300:])
        return path


class CommandBackend(Backend):
    name = "command"
    concurrency = 1

    async def synth(self, text, out):
        o = self.tts.get("command") or {}
        template = o.get("template") or ""
        if not template:
            raise TTSError("Set a command template in Settings > Voice, e.g. `piper --model en.onnx --output_file {out}`")
        import shlex

        path = out.with_suffix(".wav")
        ref = (self.ref or {}).get("path", "")
        args = [a.replace("{out}", str(path)).replace("{ref}", ref).replace("{text}", text)
                .replace("{ref_text}", (self.ref or {}).get("transcript", "")) for a in shlex.split(template)]
        r = await asyncio.to_thread(subprocess.run, args, input=text.encode() if o.get("stdin", True) else None,
                                    capture_output=True, timeout=600)
        if r.returncode or not path.exists():
            raise TTSError("TTS command failed: " + r.stderr.decode(errors="ignore")[-300:])
        return path


class SilentBackend(Backend):
    name = "silent"
    concurrency = 8
    trim = False

    async def synth(self, text, out):
        words = max(1, len(text.split()))
        path = out.with_suffix(".wav")
        write_pcm(path, silence(words / 2.7 + 0.2))
        return path


def get_backend(cfg: dict, language: str = "English") -> Backend:
    name = (cfg.get("tts") or {}).get("backend") or "edge"
    if name == "edge":
        return EdgeBackend(cfg, language)
    if name == "openai":
        return OpenAIBackend(cfg, language)
    if name == "elevenlabs":
        return ElevenLabsBackend(cfg, language)
    if name in WORKER_PACKAGES:
        return WorkerBackend(cfg, language, name)
    if name == "system":
        return SystemBackend(cfg, language)
    if name == "command":
        return CommandBackend(cfg, language)
    if name == "silent":
        return SilentBackend(cfg, language)
    raise TTSError(f"Unknown voice backend '{name}'")


async def narrate(lines: list[str], out_dir: Path, backend: Backend, gap: float = 0.28,
                  pauses: list[float] | None = None, progress=None) -> tuple[Path, list[dict], float]:
    """Speak every line, join them, and return (narration.wav, [{text,start,end}], duration)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clip_dir = out_dir / "voice"
    clip_dir.mkdir(exist_ok=True)
    sem = asyncio.Semaphore(backend.concurrency)
    vkey = backend.voice_key()
    done = 0

    async def one(i: int, text: str) -> Path:
        nonlocal done
        spoken = clean_for_speech(text)
        h = hashlib.sha1((vkey + spoken).encode()).hexdigest()[:12]
        wav = clip_dir / f"{i:03d}-{h}.wav"
        if not wav.exists():
            async with sem:
                raw = await backend.synth(spoken, clip_dir / f"{i:03d}-{h}.src.raw")
                await asyncio.to_thread(to_wav, raw, wav, SAMPLE_RATE, backend.trim)
                if raw != wav:
                    raw.unlink(missing_ok=True)
        done += 1
        if progress:
            progress(done / max(1, len(lines)))
        return wav

    clips = await asyncio.gather(*[one(i, t) for i, t in enumerate(lines)])
    raw_track = out_dir / "narration.raw.wav"
    spans = await asyncio.to_thread(concat_lines, list(clips), raw_track, gap, 0.35, 0.6, pauses)
    track = out_dir / "narration.wav"
    # Even loudness across lines and segments.
    r = await asyncio.to_thread(run, [ffmpeg_exe(), "-v", "error", "-y", "-i", str(raw_track), "-af",
                                      "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", str(SAMPLE_RATE), "-ac", "1", str(track)], 300)
    if r.returncode != 0:
        shutil.copy(raw_track, track)
    raw_track.unlink(missing_ok=True)
    from ..util import wav_duration

    duration = wav_duration(track)
    timed = [{"text": t, **s} for t, s in zip(lines, spans)]
    return track, timed, duration


class UvProgress:
    """How far ``uv pip install`` is. It prints the size of each large download as it starts and a line as it ends;
    in between, what it has unpacked so far is in temporary folders of its cache."""

    UNITS = {"KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30}
    UNPACKED = 1.7  # a package takes about this many times its download size once unpacked

    def __init__(self, cache: Path):
        self.cache = cache
        self.started = time.time()
        self.sizes: dict[str, float] = {}
        self.finished: set[str] = set()
        self.installing = False

    def line(self, text: str) -> None:
        if m := re.match(r"\s*Downloading (\S+) \(([\d.]+)\s*([KMG]iB)\)", text):
            self.sizes[m[1]] = float(m[2]) * self.UNITS[m[3]]
        elif m := re.match(r"\s*Downloaded (\S+)", text):
            self.finished.add(m[1])
        elif re.match(r"\s*Prepared ", text):
            self.installing = True

    def _unpacked(self) -> float:
        n = 0
        for d in self.cache.glob(".tmp*"):
            try:
                if d.stat().st_mtime < self.started - 60:
                    continue  # left behind by an earlier run
                n += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            except OSError:
                pass
        return n

    def measure(self) -> tuple[float, float]:
        total = sum(self.sizes.values())
        ended = sum(s for n, s in self.sizes.items() if n in self.finished)
        return min(total * 0.99, ended + min((total - ended) * 0.97, self._unpacked() / self.UNPACKED)), total


async def setup_worker(backend: str, log=print, task: progress.Task | None = None) -> None:
    """Create data/venvs/<backend> and install the model's packages into it."""
    if backend not in WORKER_PACKAGES:
        raise TTSError(f"No installer for '{backend}'")
    venv = venvs_dir() / backend
    uv = shutil.which("uv")

    meter: UvProgress | None = None

    async def report():
        while True:
            await asyncio.sleep(1)
            if meter.installing:
                task.update("Unpacking (a few minutes)")
            elif meter.sizes:
                task.update("Downloading the voice engine", *await asyncio.to_thread(meter.measure))

    async def sh(*cmd):
        last: list[str] = []
        log("$ " + " ".join(map(str, cmd)))
        proc = await asyncio.create_subprocess_exec(*map(str, cmd), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        async for line in proc.stdout:
            text = line.decode(errors="ignore").rstrip()
            last.append(text)
            if meter:
                meter.line(text)
            log(text)
        if await proc.wait() != 0:
            raise TTSError("The installer stopped: " + " ".join(last[-6:])[-500:])

    py = venv / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    if uv:
        if not py.exists():
            await sh(uv, "venv", "--python", "3.11", str(venv))
        # --torch-backend auto picks CUDA/ROCm/CPU wheels for this machine (smaller downloads on CPU-only boxes).
        watcher = None
        if task:
            cache = await asyncio.to_thread(run, [uv, "cache", "dir"], 30)
            meter = UvProgress(Path(cache.stdout.decode(errors="ignore").strip()))
            watcher = asyncio.create_task(report())
        try:
            await sh(uv, "pip", "install", "--python", str(py), "--torch-backend", "auto", *WORKER_PACKAGES[backend])
        finally:
            if watcher:
                watcher.cancel()
    else:
        if not py.exists():
            await sh(sys.executable, "-m", "venv", str(venv))
        await sh(str(py), "-m", "pip", "install", "--upgrade", "pip")
        await sh(str(py), "-m", "pip", "install", *WORKER_PACKAGES[backend])
    log("Installed.")
