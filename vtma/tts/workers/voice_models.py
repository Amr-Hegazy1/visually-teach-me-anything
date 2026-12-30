"""The files each local voice downloads, and how much of them is here. Standard library only: it is used both by the
app and by tts_worker.py inside the voice's own environment."""

import hashlib
import json
import os
import shutil
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

HUB = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
CHATTERBOX = "ResembleAI/chatterbox"


def wanted(backend, opts=None, language="English"):
    """[(Hugging Face repo, [files])]; files None means all of them."""
    opts = opts or {}
    if backend == "chatterbox":
        if opts.get("multilingual") or (language or "English").lower() != "english":
            return [(CHATTERBOX, ["ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json",
                                  "conds.pt", "Cangjie5_TC.json"])]
        return [(CHATTERBOX, ["ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt"])]
    if backend == "kokoro":
        return [("hexgrad/Kokoro-82M", ["config.json", "kokoro-v1_0.pth", f"voices/{opts.get('voice') or 'af_heart'}.pt"])]
    if backend == "f5":
        return [("SWivid/F5-TTS", ["F5TTS_v1_Base/model_1250000.safetensors"]),
                ("charactr/vocos-mel-24khz", ["config.yaml", "pytorch_model.bin"])]
    if backend == "qwen3":
        return [(opts.get("model") or "Qwen/Qwen3-TTS-12Hz-0.6B-Base", None)]
    return []


def _open(url, headers=None, timeout=30):
    context = None
    try:  # Python from python.org on a Mac comes without certificates of its own
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=timeout, context=context)


def cache_dir():
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    return Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"


def repo_dir(repo):
    return cache_dir() / ("models--" + repo.replace("/", "--"))


def present(backend, opts=None, language="English"):
    """Whether everything needed to speak has been downloaded (a file appears in snapshots/ only once complete)."""
    for repo, files in wanted(backend, opts, language):
        snaps = [d for d in repo_dir(repo).glob("snapshots/*") if d.is_dir()]
        if files is None:
            # Every file is not known here; a finished download has weights and nothing half done.
            ok = any(list(d.rglob("*.safetensors")) for d in snaps) and not list(repo_dir(repo).glob("blobs/*.part"))
        else:
            ok = any(all((d / f).exists() for f in files) for d in snaps)
        if not ok:
            return False
    return True


def sizes(backend, opts=None, language="English"):
    """[(repo, file, bytes, sha256 or "" for a small file)] from Hugging Face."""
    out = []
    for repo, files in wanted(backend, opts, language):
        with _open(f"{HUB}/api/models/{repo}?blobs=true", timeout=20) as r:
            listed = json.load(r).get("siblings") or []
        for s in listed:
            if files is None or s["rfilename"] in files:
                lfs = s.get("lfs") or {}
                out.append((repo, s["rfilename"], lfs.get("size") or s.get("size") or 0, lfs.get("sha256") or ""))
    return out


def _paths(f):
    blob = repo_dir(f[0]) / "blobs" / f[3]
    return blob, blob.with_name(f[3] + ".part")


def on_disk(files):
    """Bytes of the large files downloaded so far (the small ones do not matter to a progress bar)."""
    total = 0
    for f in files:
        if f[3]:
            for path in _paths(f):
                try:
                    total += min(os.stat(path).st_size, f[2])
                    break
                except OSError:
                    pass
    return total


def fetch(f, tries=8):
    """Download one large file to where Hugging Face's own library looks for it, going on from where an earlier
    attempt stopped. That library starts a file over when it is interrupted, and these take many minutes."""
    repo, name, size, sha = f
    blob, part = _paths(f)
    if blob.exists():
        return
    blob.parent.mkdir(parents=True, exist_ok=True)
    left = size - (part.stat().st_size if part.exists() else 0)
    if shutil.disk_usage(blob.parent).free < left + (200 << 20):
        raise OSError(f"Not enough disk space: the voice needs {left / 1e9:.1f} GB more.")
    failed = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have >= size:
            break
        try:
            with _open(f"{HUB}/{repo}/resolve/main/{name}", {"Range": f"bytes={have}-"} if have else {}) as r:
                with open(part, "ab" if r.status == 206 else "wb") as out:
                    while chunk := r.read(1 << 18):
                        out.write(chunk)
                        failed = 0
        except urllib.error.HTTPError:
            raise
        except OSError as exc:  # the connection dropped or stalled
            failed += 1
            if failed >= tries:
                raise ConnectionError("The voice download was interrupted: no internet connection. "
                                      "Try again and it continues from where it stopped.") from exc
            time.sleep(min(2 ** failed, 20))
    digest = hashlib.sha256()
    with open(part, "rb") as done:
        while chunk := done.read(1 << 22):
            digest.update(chunk)
    if digest.hexdigest() != sha:
        part.unlink()
        raise OSError("The voice download was damaged on the way. Please try again.")
    os.replace(part, blob)
