"""Progress of installs and downloads, and downloads that go on from where they stopped."""

import hashlib
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from vtma import progress
from vtma.tools import newer
from vtma.tts import UvProgress
from vtma.tts.workers import voice_models


def test_time_left_comes_from_the_measured_speed(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(progress.time, "time", lambda: now[0])
    t = progress.Task("x", "X")
    t.update("Downloading", 0, 1000)
    assert t.eta() is None  # nothing measured yet
    now[0] += 10
    t.update("Downloading", 100)
    assert t.eta() == pytest.approx(90) and t.public()["fraction"] == 0.1
    t.update("Downloading", 50)
    assert t.done == 100  # never backwards
    now[0] += 25
    t.update("Downloading", 100)
    assert t.public()["stalled"]
    t.update("Loading")
    assert t.public()["fraction"] is None and not t.public()["stalled"]
    t.finish("no")
    assert t.public()["state"] == "failed"


def test_installer_output_becomes_progress(tmp_path):
    m = UvProgress(tmp_path)
    m.line("Downloading torch (100.0MiB)")
    m.line("Downloading numpy (10.0MiB)")
    m.line(" Downloaded numpy")
    done, total = m.measure()
    assert total == 110 << 20 and done == 10 << 20
    (tmp_path / ".tmpA").mkdir()
    (tmp_path / ".tmpA" / "x.bin").write_bytes(b"0" * (17 << 20))
    assert m.measure()[0] == pytest.approx((10 << 20) + (17 << 20) / 1.7)
    m.line("Prepared 2 packages in 3s")
    assert m.installing


def test_versions():
    assert newer("2.10.0", "2.9.9") and not newer("2.9.9", "2.9.9") and not newer("", "1.0.0")


@pytest.fixture
def hub(tmp_path, monkeypatch):
    data = os.urandom(3_000_000)
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Range"))
            start = int(seen[-1].split("=")[1].rstrip("-")) if seen[-1] else 0
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            # the first answer breaks off in the middle
            self.wfile.write(data[start:1_000_000] if len(seen) == 1 else data[start:])

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(voice_models, "HUB", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(voice_models.time, "sleep", lambda s: None)
    yield data, seen
    server.shutdown()


def test_a_broken_download_goes_on(hub):
    data, seen = hub
    f = ("a/b", "model.bin", len(data), hashlib.sha256(data).hexdigest())
    voice_models.fetch(f)
    assert (voice_models.repo_dir("a/b") / "blobs" / f[3]).read_bytes() == data
    assert seen[0] is None and seen[1] == "bytes=1000000-"
    assert voice_models.on_disk([f]) == len(data)


def test_a_damaged_download_is_not_kept(hub):
    data, _ = hub
    f = ("a/b", "model.bin", len(data), "0" * 64)
    with pytest.raises(OSError, match="damaged"):
        voice_models.fetch(f)
    assert voice_models.on_disk([f]) == 0


def test_a_voice_counts_as_here_only_when_complete(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    assert not voice_models.present("chatterbox")
    snap = voice_models.repo_dir(voice_models.CHATTERBOX) / "snapshots" / "abc"
    snap.mkdir(parents=True)
    names = voice_models.wanted("chatterbox")[0][1]
    for n in names[:-1]:
        (snap / n).touch()
    assert not voice_models.present("chatterbox")
    (snap / names[-1]).touch()
    assert voice_models.present("chatterbox") and not voice_models.present("chatterbox", {}, "French")


def test_tools_and_activity_over_the_web(mock_config, monkeypatch):
    from fastapi.testclient import TestClient

    from vtma.server import app

    async def fake_install(tool, log):
        log("done")

    monkeypatch.setattr("vtma.server.tools.install", fake_install)
    monkeypatch.setattr(progress, "_tasks", {})
    app.state.allowed_hosts.add("testserver")
    h = {"x-vtma": "1"}
    with TestClient(app) as c:
        assert c.post("/api/tools/rm/install", headers=h).status_code == 404
        assert c.post("/api/tools/codex/erase", headers=h).status_code == 404
        assert c.post("/api/tools/codex/install").status_code == 403  # another website cannot start one
        assert c.post("/api/tools/codex/install", headers=h).json()["state"] == "running"
        for _ in range(50):
            tasks = c.get("/api/activity").json()["tasks"]
            if tasks[0]["state"] == "done":
                break
            time.sleep(0.05)
        assert tasks[0]["id"] == "tool:codex" and tasks[0]["state"] == "done"
