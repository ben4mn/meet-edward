"""A home of Edward's own for a test, with his seeded ``~/bin/edward``, and what that command left in the outbox."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest


@pytest.fixture
def home(tmp_path, monkeypatch):
    from services import loops_seed
    from services.computer import home as home_mod

    monkeypatch.setenv("EDWARD_HOME", str(tmp_path / "edward-home"))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    home_mod.ensure_home()
    loops_seed.seed_files()
    return tmp_path / "edward-home"


def _cli(home, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "TEST_DATABASE_URL")}
    return subprocess.run([sys.executable, str(home / "bin" / "edward"), *args], capture_output=True, text=True,
                          env=env, timeout=30)


def _spooled(home):
    return [json.loads(p.read_text()) for p in sorted((home / "outbox").glob("*.json"))]
