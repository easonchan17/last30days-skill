"""Fixtures for the game-research tests: import path, an isolated store and env."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "game-research" / "scripts"))


@pytest.fixture
def store(tmp_path):
    """A fresh evidence database in a private per-test directory."""
    from game_research import repository as repo

    conn = repo.open_store(tmp_path / "evidence.db")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    """Hide any developer's real game-research settings and keys from the test."""
    for name in list(os.environ):
        if name.startswith("GAME_RESEARCH_"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GAME_RESEARCH_KEYS_FILE", str(tmp_path / "no-such-keys.env"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return tmp_path
