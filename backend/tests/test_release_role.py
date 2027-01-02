"""Where the backend's code came from: a checkout, or a packaged copy with a manifest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services import release_role

pytestmark = pytest.mark.unit


def test_running_release_reads_the_manifest(tmp_path):
    assert release_role.running_release(tmp_path) is None
    (tmp_path / "RELEASE.json").write_text(json.dumps({"name": "abc", "sha": "a" * 40}))
    assert release_role.running_release(tmp_path)["sha"] == "a" * 40
    for broken in ("{not json", "[]"):
        (tmp_path / "RELEASE.json").write_text(broken)
        assert release_role.running_release(tmp_path) is None


def test_code_root_is_the_tree_this_backend_runs_from():
    assert (release_role.code_root() / "backend" / "services" / "release_role.py").is_file()
    assert release_role.code_root() == Path(release_role.__file__).resolve().parents[2]
