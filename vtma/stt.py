"""Speech to text, for spoken questions, lecture recordings and reference-voice transcripts.

Backends (``stt.backend``): ``faster-whisper`` (local, `pip install faster-whisper`),
``openai`` (any OpenAI-compatible /audio/transcriptions endpoint), or ``auto``.
The browser's own speech recognition is used for questions when available, so
this is optional.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import httpx

from .util import to_wav

_whisper = None


def available(cfg: dict) -> str:
    st = cfg.get("stt") or {}
    backend = st.get("backend", "auto")
    if backend in ("auto", "faster-whisper"):
        try:
            import faster_whisper  # noqa: F401

            return "faster-whisper"
        except ImportError:
            if backend == "faster-whisper":
                return ""
    key = st.get("api_key") or os.environ.get(st.get("api_key_env") or "OPENAI_API_KEY", "")
    if backend in ("auto", "openai") and (key or st.get("base_url")):
        return "openai"
    return ""


def transcribe_file(path: Path, cfg: dict, timestamps: bool = False, language: str | None = None):
    backend = available(cfg)
    if not backend:
        raise RuntimeError("No speech-to-text available. `pip install faster-whisper`, or set an OpenAI key for transcription.")
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "audio.wav"
        to_wav(path, wav, rate=16000)
        if backend == "faster-whisper":
            global _whisper
            from faster_whisper import WhisperModel

            if _whisper is None:
                _whisper = WhisperModel((cfg.get("stt") or {}).get("model", "small"), device="auto", compute_type="int8")
            segs, _info = _whisper.transcribe(str(wav), language=language, vad_filter=True)
            items = [{"start": s.start, "end": s.end, "text": s.text} for s in segs]
        else:
            st = cfg.get("stt") or {}
            base = (st.get("base_url") or "https://api.openai.com/v1").rstrip("/")
            key = st.get("api_key") or os.environ.get(st.get("api_key_env") or "OPENAI_API_KEY", "")
            data = {"model": "whisper-1"}
            if timestamps:
                data["response_format"] = "verbose_json"
            with open(wav, "rb") as f:
                r = httpx.post(f"{base}/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                               data=data, files={"file": ("audio.wav", f, "audio/wav")}, timeout=600)
            r.raise_for_status()
            j = r.json()
            if timestamps and j.get("segments"):
                items = [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in j["segments"]]
            else:
                items = [{"start": 0.0, "end": 0.0, "text": j.get("text", "")}]
    if timestamps:
        return items
    return " ".join(i["text"].strip() for i in items).strip()
