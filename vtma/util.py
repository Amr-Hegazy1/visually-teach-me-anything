"""Small shared helpers: ffmpeg, audio, JSON files, ids, subprocesses."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
import uuid
import wave
from array import array
from pathlib import Path
from typing import Any, Callable, Sequence

SAMPLE_RATE = 24000


def ffmpeg_exe() -> str:
    """System ffmpeg if present, otherwise the static binary shipped with imageio-ffmpeg."""
    found = os.environ.get("VTMA_FFMPEG") or shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - depends on install
        raise RuntimeError("ffmpeg not found. Install ffmpeg or `pip install imageio-ffmpeg`.") from exc


def new_id(prefix: str = "") -> str:
    return prefix + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return s[:n] or "lesson"


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def safe_env() -> dict[str, str]:
    """Environment for running generated code: drop anything that looks like a credential."""
    pattern = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE|SESSION)", re.I)
    return {k: v for k, v in os.environ.items() if not pattern.search(k)}


def run(cmd: Sequence[str], timeout: float | None = None, cwd: str | Path | None = None,
        env: dict | None = None, input: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(list(map(str, cmd)), cwd=cwd, env=env, input=input, capture_output=True, timeout=timeout)


class ProcessStopped(Exception):
    """arun's ``watch`` saw a line that means the program will not succeed (it was stopped at once)."""


def _own_group() -> dict:
    """Start a program so that it can be stopped together with anything it starts."""
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}


async def arun(cmd: Sequence[str], timeout: float | None = None, cwd: str | Path | None = None,
               env: dict | None = None, input: bytes | None = None,
               watch: Callable[[str], str | None] | None = None) -> tuple[int, bytes, bytes]:
    """Run a process asynchronously. On timeout or cancellation, kill it together with anything it started
    (AI command-line tools are often a Node wrapper around another program). ``watch`` is shown every line the
    program prints as it prints it; when it returns a message the program is stopped and ProcessStopped raised
    (a tool that keeps retrying a refused request would otherwise only end at the timeout)."""
    proc = await asyncio.create_subprocess_exec(
        *map(str, cmd), cwd=str(cwd) if cwd else None, env=env,
        stdin=asyncio.subprocess.PIPE if input is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=1 << 24, **_own_group(),
    )
    if watch is not None:
        return await _watched(proc, cmd, timeout, input, watch)
    try:
        out, err = await asyncio.wait_for(proc.communicate(input), timeout=timeout)
    except asyncio.TimeoutError:
        await _kill_tree(proc)
        raise TimeoutError(f"{Path(str(cmd[0])).name} timed out after {timeout:.0f}s")
    except asyncio.CancelledError:
        await _kill_tree(proc)
        raise
    return proc.returncode or 0, out, err


async def exchange_json(cmd: Sequence[str], steps: list[tuple[list[dict], Callable[[dict], bool]]], timeout: float,
                        cwd: str | Path | None = None, env: dict | None = None) -> tuple[list[dict], str]:
    """Talk to a program that reads and writes one JSON object per line. Each step sends its messages, then waits
    for the reply its test accepts. Returns those replies and what the program wrote to stderr, then stops it."""
    proc = await asyncio.create_subprocess_exec(
        *map(str, cmd), cwd=str(cwd) if cwd else None, env=env, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=1 << 24, **_own_group())
    name = Path(str(cmd[0])).name
    err = bytearray()

    async def drain():
        while chunk := await proc.stderr.read(1 << 16):
            err.extend(chunk)

    async def talk() -> list[dict]:
        replies = []
        for messages, accepts in steps:
            try:
                proc.stdin.write("".join(json.dumps(m) + "\n" for m in messages).encode())
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass  # it has already ended: reading below says so
            while True:
                line = await proc.stdout.readline()
                if not line:
                    await asyncio.wait({drainer}, timeout=2)
                    said = strip_ansi(err.decode(errors="ignore")).strip()
                    raise RuntimeError(f"{name} stopped without answering. {said[-400:]}".strip())
                try:
                    data = json.loads(line)
                except ValueError:
                    continue  # a log line
                if isinstance(data, dict) and accepts(data):
                    replies.append(data)
                    break
        return replies

    drainer = asyncio.create_task(drain())
    try:
        replies = await asyncio.wait_for(talk(), timeout)
    except asyncio.TimeoutError:
        raise TimeoutError(f"{name} did not answer within {timeout:.0f}s") from None
    finally:
        await _kill_tree(proc)
        await asyncio.wait({drainer}, timeout=2)
        drainer.cancel()
    return replies, strip_ansi(err.decode(errors="ignore"))


async def _watched(proc, cmd, timeout, input, watch) -> tuple[int, bytes, bytes]:
    bufs: tuple[list[bytes], list[bytes]] = ([], [])
    hit: list[str] = []
    stop = asyncio.Event()

    async def pump(stream, buf):
        while True:
            line = await stream.readline()
            if not line:
                return
            buf.append(line)
            if not hit:
                msg = watch(line.decode(errors="ignore"))
                if msg:
                    hit.append(msg)
                    stop.set()
                    return

    async def feed():
        if input is not None and proc.stdin is not None:
            proc.stdin.write(input)
            await proc.stdin.drain()
            proc.stdin.close()

    async def run():
        await feed()
        pumps = asyncio.gather(pump(proc.stdout, bufs[0]), pump(proc.stderr, bufs[1]))
        stopper = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({pumps, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopper.cancel()
            if hit:
                pumps.cancel()
        if not hit:
            await proc.wait()

    try:
        await asyncio.wait_for(run(), timeout=timeout)
    except asyncio.TimeoutError:
        await _kill_tree(proc)
        raise TimeoutError(f"{Path(str(cmd[0])).name} timed out after {timeout:.0f}s")
    except asyncio.CancelledError:
        await _kill_tree(proc)
        raise
    if hit:
        await _kill_tree(proc)
        raise ProcessStopped(hit[0])
    return proc.returncode or 0, b"".join(bufs[0]), b"".join(bufs[1])


async def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "posix":
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
        elif os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=20)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=10)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        pass


# ---------------------------------------------------------------- audio

def to_wav(src: Path, dst: Path, rate: int = SAMPLE_RATE, trim_silence: bool = False, max_seconds: float | None = None) -> float:
    """Convert any audio file to mono 16-bit PCM WAV. Returns duration in seconds."""
    filters = ["highpass=f=50"]
    if trim_silence:
        filters += ["silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05",
                    "areverse", "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.08", "areverse"]
    cmd = [ffmpeg_exe(), "-v", "error", "-y", "-i", str(src)]
    if max_seconds:
        cmd += ["-t", f"{max_seconds:.2f}"]
    cmd += ["-af", ",".join(filters), "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le", str(dst)]
    r = run(cmd, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg could not convert audio: " + r.stderr.decode(errors="ignore")[-400:])
    return wav_duration(dst)


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def read_pcm(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected mono 16-bit wav")
        return w.readframes(w.getnframes()), w.getframerate()


def write_pcm(path: Path, pcm: bytes, rate: int = SAMPLE_RATE) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def silence(seconds: float, rate: int = SAMPLE_RATE) -> bytes:
    return b"\x00\x00" * max(0, int(round(seconds * rate)))


def fade_edges(pcm: bytes, rate: int = SAMPLE_RATE, ms: float = 12) -> bytes:
    """Short fade in/out so concatenated clips don't click."""
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    n = len(samples)
    k = min(n // 2, int(rate * ms / 1000))
    if k <= 1:
        return pcm
    for i in range(k):
        g = i / k
        samples[i] = int(samples[i] * g)
        samples[n - 1 - i] = int(samples[n - 1 - i] * g)
    return samples.tobytes()


def concat_lines(clips: list[Path], out: Path, gap: float = 0.28, lead: float = 0.35, tail: float = 0.6,
                 pauses: list[float] | None = None) -> list[dict]:
    """Join per-line clips into one narration track. Returns [{start, end}] per line.

    ``pauses[i]`` adds extra silence after line i (used for "pause and think" moments).
    """
    pcm = bytearray(silence(lead))
    spans = []
    for i, clip in enumerate(clips):
        data, rate = read_pcm(clip)
        if rate != SAMPLE_RATE:
            tmp = clip.with_suffix(".rs.wav")
            to_wav(clip, tmp)
            data, rate = read_pcm(tmp)
        start = len(pcm) / 2 / SAMPLE_RATE
        pcm += fade_edges(data)
        end = len(pcm) / 2 / SAMPLE_RATE
        spans.append({"start": round(start, 3), "end": round(end, 3)})
        extra = (pauses[i] if pauses and i < len(pauses) else 0.0) or 0.0
        pcm += silence((gap if i < len(clips) - 1 else tail) + extra)
    write_pcm(out, bytes(pcm))
    return spans


def media_duration(path: Path) -> float:
    """Duration of any media file via ffmpeg (no ffprobe needed)."""
    r = run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], timeout=60)
    m = re.search(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        raise RuntimeError(f"could not read duration of {path}")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def extract_frame(video: Path, t: float, out: Path, width: int = 1280) -> None:
    r = run([ffmpeg_exe(), "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1",
             "-vf", f"scale={width}:-2", str(out)], timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="ignore")[-300:])


def contact_sheet(video: Path, out: Path, frames: int = 8, duration: float | None = None) -> None:
    duration = duration or media_duration(video)
    fps = max(frames / max(duration, 0.1), 0.05)
    cols = 4
    rows = (frames + cols - 1) // cols
    r = run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(video), "-vf",
             f"fps={fps:.4f},scale=480:-2,tile={cols}x{rows}:padding=4:color=0x222222", "-frames:v", "1", str(out)],
            timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="ignore")[-300:])


def strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", text)
