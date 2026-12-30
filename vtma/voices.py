"""Reference voices for voice cloning.

Only add a voice that is yours or that you have explicit permission to clone.
Each saved voice keeps a cleaned 24 kHz mono clip (trimmed to at most 30 s,
since longer references make several cloning models unstable) and, ideally,
its exact transcript, which F5-TTS and Qwen3-TTS need for the best quality.
"""

from __future__ import annotations

import re
import shutil
import time
import uuid
from pathlib import Path

from .config import voices_dir
from .util import read_json, to_wav, write_json

MAX_REF_SECONDS = 30.0

READ_ALOUD = ("When you look up at a clear afternoon sky, you might wonder why it is blue and not violet. "
              "Sunlight is a mixture of every colour, and the air scatters some of them far more than others. "
              "Let's figure out which ones, and why the sunset turns orange.")


def list_voices() -> list[dict]:
    out = []
    for meta in sorted(voices_dir().glob("*/meta.json")):
        m = read_json(meta, {})
        if m:
            out.append(m)
    return sorted(out, key=lambda m: m.get("created", 0), reverse=True)


def get_voice(voice_id: str) -> dict | None:
    if not voice_id or not re.fullmatch(r"[\w-]+", voice_id):
        return None
    m = read_json(voices_dir() / voice_id / "meta.json")
    if m:
        m["path"] = str(voices_dir() / voice_id / "reference.wav")
    return m


def add_voice(src: Path, name: str, transcript: str = "", consent: bool = False, cfg: dict | None = None) -> dict:
    if not consent:
        raise PermissionError("Confirm that this is your voice or that you have the speaker's permission to clone it.")
    vid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "voice"
    vid = f"{vid}-{uuid.uuid4().hex[:5]}"
    d = voices_dir() / vid
    d.mkdir(parents=True)
    original = d / ("original" + (src.suffix or ".wav"))
    shutil.copy(src, original)
    duration = to_wav(original, d / "reference.wav", trim_silence=True, max_seconds=MAX_REF_SECONDS)
    if duration < 3:
        shutil.rmtree(d)
        raise ValueError("The reference recording is shorter than 3 seconds of speech. Record 10 to 30 seconds.")
    if not transcript.strip() and cfg is not None:
        try:
            from .stt import available, transcribe_file

            if available(cfg):
                transcript = transcribe_file(d / "reference.wav", cfg)
        except Exception:
            transcript = ""
    meta = {"id": vid, "name": name.strip() or vid, "transcript": transcript.strip(), "consent": True,
            "duration": round(duration, 2), "created": time.time(), "source": src.name}
    write_json(d / "meta.json", meta)
    return meta


def update_voice(voice_id: str, **fields) -> dict:
    m = get_voice(voice_id)
    if not m:
        raise KeyError(voice_id)
    m.pop("path", None)
    m.update({k: v for k, v in fields.items() if k in ("name", "transcript", "elevenlabs_voice_id")})
    write_json(voices_dir() / voice_id / "meta.json", m)
    return m


def delete_voice(voice_id: str) -> None:
    if get_voice(voice_id):
        shutil.rmtree(voices_dir() / voice_id, ignore_errors=True)
