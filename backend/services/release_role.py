"""The tree this backend runs from, and the release it is, if it is one.

``running_release`` reads ``RELEASE.json`` at the root of that tree: a
packaged copy may carry one (``{"name", "sha"}``); a git checkout, which is
how Edward runs here, has none.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional


def code_root() -> Path:
    """The tree this backend runs from (``<root>/backend/services/…``)."""
    return Path(__file__).resolve().parents[2]


def running_release(root: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The manifest of ``root`` (default: this code's tree), or None when it
    is a checkout or the manifest is unreadable."""
    path = (root or code_root()) / "RELEASE.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
