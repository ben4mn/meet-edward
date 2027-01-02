"""Edward's live code on disk: the repo this runs from and the live checkout.

``sandbox_env`` keeps them off a spawned process's PATH, and the browser
extension's folder is read from the live checkout. No imports beyond the
standard library: ``tests/conftest.py`` imports ``sandbox_env`` before the
test database is chosen.
"""

from __future__ import annotations

import os
from typing import List, Optional

LIVE_REPO_ENV = "EDWARD_LIVE_REPO"


def real(path: str) -> str:
    """``~``, symlinks and ``..`` resolved — what the path really is."""
    return os.path.realpath(os.path.expanduser(str(path)))


def running_repo_root() -> str:
    """The checkout this code runs from (``<repo>/backend/services/``)."""
    return real(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir))


def _dedupe(paths: List[str]) -> List[str]:
    out: List[str] = []
    for p in paths:
        if p and p not in out:
            out.append(p)
    return out


def live_repo() -> str:
    """The live checkout (``EDWARD_LIVE_REPO``, default the one this runs from)."""
    return real((os.getenv(LIVE_REPO_ENV) or "").strip() or running_repo_root())


def protected_roots() -> List[str]:
    """The repo this code runs from and the live checkout."""
    return _dedupe([running_repo_root(), live_repo()])


def _within(path: str, root: str) -> bool:
    # APFS is case-insensitive: /Users/me/EDWARD is the live repo too.
    # Folding case can only refuse more, never less.
    p, r = path.casefold(), root.rstrip(os.sep).casefold()
    return p == r or p.startswith(r + os.sep)


def _identity(path: str) -> Optional[tuple]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def _lineage(path: str):
    """``path``, then each of its parents up to ``/``."""
    while True:
        yield path
        parent = os.path.dirname(path)
        if parent == path:
            return
        path = parent


def is_under(path: str, root: str) -> bool:
    """``path`` is ``root`` or inside it — by name, or by identity: the same
    directory can have several names that realpath leaves alone: APFS firmlinks (``/System/Volumes/Data/Users`` is
    ``/Users``) and Unicode normalization (APFS ignores it). A path that does
    not exist yet is judged by its nearest existing parent."""
    if _within(path, root):
        return True
    target = _identity(root)
    if target is None:
        return False
    return any(_identity(p) == target for p in _lineage(path))
