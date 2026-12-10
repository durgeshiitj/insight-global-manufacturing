"""Tests are deterministic and free by default: the LLM backend is forced off unless RUN_LIVE=1.
Live tier (real Claude via the CLI or an API key): RUN_LIVE=1 pytest tests/eval"""
import os

import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def _llm_off_unless_live(monkeypatch):
    if os.getenv("RUN_LIVE") != "1":
        monkeypatch.setattr(settings, "llm_backend", "none")
