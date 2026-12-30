import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def vtma_home(tmp_path, monkeypatch):
    """Every test gets its own empty data folder."""
    monkeypatch.setenv("VTMA_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def mock_config(vtma_home):
    from vtma import config

    cfg = config.load()
    cfg["providers"] = {"demo": {"preset": "mock"}}
    cfg["active_provider"] = "demo"
    cfg["tts"]["backend"] = "silent"
    cfg["render"]["manim_quality"] = "l"
    cfg["render"]["max_repairs"] = 1
    config.save(cfg)
    return cfg


@pytest.fixture(autouse=True)
def offline_catalog(monkeypatch):
    """No test downloads the public model list; one that needs it fills it in."""
    from vtma.llm import catalog

    monkeypatch.setattr(catalog, "_data", {})
    monkeypatch.setattr(catalog, "_retry_at", float("inf"))
