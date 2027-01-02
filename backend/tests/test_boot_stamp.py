"""The backend records the commit it booted from, so the watchdog stamps "last good" only for code that
actually ran (``scripts/health_check.sh::stamp_last_good``)."""

from __future__ import annotations

import os
import subprocess

import pytest


def _git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "live"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "app.py").write_text("ok = 1\n")
    _git(r, "add", "app.py")
    _git(r, "commit", "-qm", "good")
    monkeypatch.setenv("EDWARD_LIVE_REPO", str(r))
    monkeypatch.setenv("EDWARD_HEALTH_STATE", str(tmp_path / "health"))
    return r


def _read(tmp_path):
    return (tmp_path / "health" / "boot-commit").read_text().split()


def test_a_clean_boot_records_head_clean_and_the_pid(repo, tmp_path):
    from services import boot_stamp

    boot_stamp.record_boot_commit()
    sha, state, pid = _read(tmp_path)
    assert sha == _git(repo, "rev-parse", "HEAD") and state == "clean" and pid == str(os.getpid())


def test_a_dirty_boot_says_so(repo, tmp_path):
    from services import boot_stamp

    (repo / "app.py").write_text("ok = 2\n")
    boot_stamp.record_boot_commit()
    assert _read(tmp_path)[1] == "dirty"


def test_no_repo_writes_nothing_and_never_raises(tmp_path, monkeypatch):
    from services import boot_stamp

    monkeypatch.setenv("EDWARD_LIVE_REPO", str(tmp_path / "nowhere"))
    monkeypatch.setenv("EDWARD_HEALTH_STATE", str(tmp_path / "health"))
    boot_stamp.record_boot_commit()
    assert not (tmp_path / "health" / "boot-commit").exists()


def test_startup_records_it():
    import inspect

    from services import computer

    assert "record_boot_commit" in inspect.getsource(computer.startup)
