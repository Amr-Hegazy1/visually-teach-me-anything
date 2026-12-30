from fastapi.testclient import TestClient


def client():
    from vtma.server import app

    app.state.allowed_hosts.add("testserver")  # TestClient's Host header
    return TestClient(app)


def test_status_and_guards(mock_config):
    with client() as c:
        r = c.get("/api/status")
        assert r.status_code == 200 and r.json()["configured"]
        # writes need the X-VTMA header (blocks cross-site form posts)
        assert c.post("/api/lessons", data={"topic": "x"}).status_code == 403
        # foreign Host header (DNS rebinding) is refused
        assert c.get("/api/status", headers={"host": "evil.example"}).status_code == 403
        # cross-site Origin is refused even with the header
        assert c.put("/api/config", json={}, headers={"x-vtma": "1", "origin": "http://evil.example"}).status_code == 403


def test_config_is_masked(mock_config):
    with client() as c:
        cfg = c.get("/api/config").json()
        cfg["providers"]["k"] = {"preset": "openai", "api_key": "sk-abcdef123456"}
        r = c.put("/api/config", json=cfg, headers={"x-vtma": "1"})
        assert r.status_code == 200
        assert "abcdef" not in r.text and r.json()["providers"]["k"]["api_key"].endswith("3456")
        # sending the masked value back keeps the real key
        c.put("/api/config", json=r.json(), headers={"x-vtma": "1"})
        from vtma import config

        assert config.load()["providers"]["k"]["api_key"] == "sk-abcdef123456"


def test_lesson_files_no_traversal(mock_config):
    with client() as c:
        r = c.post("/api/lessons", data={"topic": "bars", "options": '{"minutes": 1}'}, headers={"x-vtma": "1"})
        assert r.status_code == 200
        lid = r.json()["id"]
        assert c.get(f"/files/{lid}/lesson.json").status_code == 200
        assert c.get(f"/files/{lid}/../../config.json").status_code == 404
        assert c.get(f"/files/{lid}/%2e%2e/%2e%2e/config.json").status_code == 404
        assert c.get("/files/..%2f/config.json").status_code == 404


def test_presets_and_voices(mock_config):
    with client() as c:
        ids = [p["id"] for p in c.get("/api/presets").json()]
        assert {"codex", "claude-code", "gemini-cli", "opencode", "openrouter", "ollama", "mock"} <= set(ids)
        v = c.get("/api/voices").json()
        assert v["voices"] == [] and v["read_aloud"]
        # cloning a voice requires explicit consent
        r = c.post("/api/voices", data={"name": "me", "consent": ""}, files={"file": ("a.wav", b"RIFF0000", "audio/wav")},
                   headers={"x-vtma": "1"})
        assert r.status_code == 400 and "permission" in r.text


def test_canvas_frame_is_locked_down():
    with client() as c:
        html = c.get("/canvas-frame.html").text
        assert "default-src 'none'" in html and "VTMA" in html


def test_settings_can_try_a_search_and_list_connected_tools(mock_config, monkeypatch):
    import sys

    from vtma import config, research

    async def down(q, cfg, n):
        raise research.SearchError("blocked")

    async def up(q, cfg, n):
        return [research.Hit(f"About {q}", "https://example.org/a", "")]
    monkeypatch.setitem(research._SEARCH, "duckduckgo", down)
    monkeypatch.setitem(research._SEARCH, "brave", up)
    cfg = config.load()
    cfg["research"]["backends"] = ["duckduckgo", "brave"]
    server = str(__import__("pathlib").Path(__file__).parent / "fixtures" / "mcp_notes_server.py")
    cfg["research"]["mcp"] = {"notes": {"command": sys.executable, "args": [server]}}
    config.save(cfg)
    with client() as c:
        assert c.post("/api/research/test", json={"query": "x"}).status_code == 403  # writes need the header
        got = c.post("/api/research/test", json={"query": "softmax"}, headers={"x-vtma": "1"}).json()
    assert got["backend"] == "brave" and got["results"] == [{"title": "About softmax", "url": "https://example.org/a"}]
    assert "error" not in got
    if got["warnings"]:  # without the mcp package the tools are skipped with a warning, never an error
        assert any("mcp" in w.lower() for w in got["warnings"]), got["warnings"]
    else:
        assert any(t.startswith("notes") for t in got["tools"]), got["tools"]


def test_page_loads_only_files_that_are_included():
    """The page, its styles and its scripts come from this server alone, and an update is picked up at once."""
    import re

    with client() as c:
        seen, todo = set(), ["/"]
        while todo:
            url = todo.pop()
            if url in seen:
                continue
            seen.add(url)
            r = c.get(url)
            assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", url
            if url.endswith(("/", ".css", ".js")):
                todo += re.findall(r"/static/[\w./-]+\.\w+", r.text)
                todo += [f"/static/js/{m}" for m in re.findall(r"from '\./([\w-]+\.js)'", r.text)]
        assert {"/static/app.css", "/static/js/player.js", "/static/js/settings.js", "/static/js/icons.js"} <= seen
        assert any(u.endswith(".woff2") for u in seen)
