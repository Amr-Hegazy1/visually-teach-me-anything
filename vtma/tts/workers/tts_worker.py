"""Persistent speech worker for heavy local models.

Runs inside its own virtual environment (created by `vtma voice setup <name>`),
because these models pin library versions (torch, numpy) that clash with Manim.

Protocol: one JSON request per line on stdin, one JSON reply per line on stdout.
    {"text": "...", "out": "/path/line.wav", "ref": "/path/ref.wav" | null,
     "ref_text": "...", "language": "English", "opts": {...}}
    -> {"ok": true} | {"ok": false, "error": "..."}

{"prepare": true, "language": ..., "opts": ...} downloads and loads the model without speaking. Before their final
reply, both kinds of request can send any number of lines that say how far the download is:
    {"progress": "download", "done": bytes, "total": bytes} | {"progress": "load"}
"""

import json
import os
import sys
import threading
import traceback
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voice_models  # noqa: E402

# The replies go to the real stdout; whatever a model library prints goes to the log instead of in between them.
_out = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
_out_lock = threading.Lock()

BACKEND = sys.argv[1] if len(sys.argv) > 1 else "chatterbox"
_model = {}

LANG_CODES = {"english": "en", "spanish": "es", "french": "fr", "german": "de", "italian": "it", "portuguese": "pt",
              "russian": "ru", "japanese": "ja", "korean": "ko", "chinese": "zh", "arabic": "ar", "hindi": "hi",
              "dutch": "nl", "polish": "pl", "turkish": "tr", "swedish": "sv", "danish": "da", "finnish": "fi",
              "greek": "el", "hebrew": "he", "malay": "ms", "norwegian": "no", "swahili": "sw"}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def send(msg):
    with _out_lock:
        _out.write(json.dumps(msg) + "\n")
        _out.flush()


def download(req):
    """Fetch the model's files first, saying how far it is. When Hugging Face does not give them out this way (a
    renamed file, a model that needs a login), the model's own loader is left to try and to report the error."""
    opts, language = req.get("opts") or {}, req.get("language") or "English"
    if voice_models.present(BACKEND, opts, language):
        return
    try:
        from huggingface_hub import hf_hub_download

        files = voice_models.sizes(BACKEND, opts, language)
    except Exception:
        log(traceback.format_exc())
        return
    total, stop = sum(f[2] for f in files), threading.Event()

    def watch():
        while True:
            send({"progress": "download", "done": voice_models.on_disk(files), "total": total})
            if stop.wait(1):
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        for f in files:
            if f[3]:
                voice_models.fetch(f)
            hf_hub_download(repo_id=f[0], filename=f[1])  # finds the file there, or gets a small one
    except urllib.error.HTTPError:
        log(traceback.format_exc())
    finally:
        stop.set()
        watcher.join(5)


def prepare(req):
    download(req)
    send({"progress": "load"})
    LOADERS[BACKEND](req)


def device(pref):
    import torch

    if pref and pref != "auto":
        return pref
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def save(path, wav, sr):
    import numpy as np
    import soundfile as sf

    arr = wav.detach().cpu().numpy() if hasattr(wav, "detach") else np.asarray(wav)
    arr = np.squeeze(arr)
    sf.write(path, arr, sr)


def load_chatterbox(req):
    opts = req.get("opts") or {}
    multi = bool(opts.get("multilingual")) or (req.get("language", "English").lower() != "english")
    key = "mtl" if multi else "en"
    if key not in _model:
        dev = device(opts.get("device"))
        log(f"loading Chatterbox ({key}) on {dev} ...")
        if multi:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS

            _model[key] = ChatterboxMultilingualTTS.from_pretrained(device=dev)
        else:
            from chatterbox.tts import ChatterboxTTS

            _model[key] = ChatterboxTTS.from_pretrained(device=dev)
    return _model[key], multi


def chatterbox(req):
    m, multi = load_chatterbox(req)
    opts = req.get("opts") or {}
    kw = {"exaggeration": float(opts.get("exaggeration", 0.5)), "cfg_weight": float(opts.get("cfg_weight", 0.5))}
    if req.get("ref"):
        kw["audio_prompt_path"] = req["ref"]
    if multi:
        kw["language_id"] = LANG_CODES.get(req.get("language", "english").lower(), "en")
    wav = m.generate(req["text"], **kw)
    save(req["out"], wav, m.sr)


def load_kokoro(req):
    opts = req.get("opts") or {}
    lang = opts.get("lang_code", "a")
    if lang not in _model:
        from kokoro import KPipeline

        log("loading Kokoro ...")
        _model[lang] = KPipeline(lang_code=lang)
    return _model[lang]


def kokoro(req):
    import numpy as np

    pipe = load_kokoro(req)
    opts = req.get("opts") or {}
    chunks = [np.asarray(audio) for _gs, _ps, audio in pipe(req["text"], voice=opts.get("voice", "af_heart"),
                                                              speed=float(opts.get("speed", 1.0)))]
    save(req["out"], np.concatenate(chunks) if chunks else np.zeros(2400), 24000)


def load_f5(req):
    if "f5" not in _model:
        from f5_tts.api import F5TTS

        log("loading F5-TTS ...")
        _model["f5"] = F5TTS(device=device((req.get("opts") or {}).get("device")))


def f5(req):
    load_f5(req)
    if not req.get("ref"):
        raise ValueError("F5-TTS needs a reference voice. Add one in Settings > Voice.")
    _model["f5"].infer(ref_file=req["ref"], ref_text=req.get("ref_text") or "", gen_text=req["text"],
                       file_wave=req["out"], show_info=lambda *a, **k: None)


def load_qwen3(req):
    import torch

    opts = req.get("opts") or {}
    name = opts.get("model", "Qwen/Qwen3-TTS-12Hz-0.6B-Base")
    if "qwen" not in _model:
        from qwen_tts import Qwen3TTSModel

        dev = device(opts.get("device"))
        log(f"loading {name} on {dev} ...")
        _model["qwen"] = Qwen3TTSModel.from_pretrained(name, device_map=dev,
                                                       dtype=torch.float32 if dev == "cpu" else torch.bfloat16)
    return _model["qwen"]


def qwen3(req):
    m = load_qwen3(req)
    if not req.get("ref"):
        raise ValueError("Qwen3-TTS Base clones a voice: add a reference voice in Settings > Voice.")
    pkey = ("prompt", req["ref"])
    if pkey not in _model:
        ref_text = req.get("ref_text") or None
        _model[pkey] = m.create_voice_clone_prompt(ref_audio=req["ref"], ref_text=ref_text,
                                                   x_vector_only_mode=not ref_text)
    words = len(req["text"].split())
    wavs, sr = m.generate_voice_clone(text=req["text"], language=req.get("language", "English"),
                                      voice_clone_prompt=_model[pkey], max_new_tokens=int(12 * (0.5 * words + 6)))
    save(req["out"], wavs[0], sr)


HANDLERS = {"chatterbox": chatterbox, "kokoro": kokoro, "f5": f5, "qwen3": qwen3}
LOADERS = {"chatterbox": load_chatterbox, "kokoro": load_kokoro, "f5": load_f5, "qwen3": load_qwen3}


def main():
    handler = HANDLERS[BACKEND]
    send({"ready": True, "backend": BACKEND})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            (prepare if req.get("prepare") else handler)(req)
            reply = {"ok": True}
        except Exception as exc:  # report and keep serving
            log(traceback.format_exc())
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        send(reply)


if __name__ == "__main__":
    main()
