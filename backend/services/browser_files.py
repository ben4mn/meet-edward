"""The files Edward puts on a web page.

Why: "sell this" with three photos died at the listing's "Add photos", and a
claim at its receipt: neither browser could give a page a file. The page
actions do now (``browser_hands.attach_files``); this module readies what
they hand over.

Every file is copied first, under its own name, into a folder of the
backend's: Google Chrome may not read Messages' attachments (the backend
has Full Disk Access, Chrome does not), and macOS would ask about Desktop or
Documents on this Mac's screen, where nobody answers. A page reads the file
again when its form is sent, so a copy stays a day.

An iPhone photo (HEIC) goes as a JPEG in full size unless the page asks for
HEIC by name: that is what Safari on the phone does, so it is what sites
expect.
"""

from __future__ import annotations

import mimetypes
import shutil
import time
import uuid
from pathlib import Path
from typing import List, Sequence, Tuple

KEEP_S = 24 * 3600
FULL_SIZE = 100_000     # px: a longer edge than any photo's, so nothing is scaled down


def _wanted(accept: str) -> List[str]:
    return [t.strip().lower() for t in str(accept or "").split(",") if t.strip()]


def accepts(accept: str, name: str) -> bool:
    """Does an input with this ``accept`` ask for a file called this? Pure."""
    wanted = _wanted(accept)
    mime = mimetypes.guess_type(name)[0] or ""
    return not wanted or any(
        name.lower().endswith(t) if t.startswith(".") else t in ("*", "*/*", mime) or
        (t.endswith("/*") and mime.startswith(t[:-1])) for t in wanted)


def takes_heic(accept: str) -> bool:
    return any("heic" in t or "heif" in t for t in _wanted(accept))


def _folder() -> Path:
    from services.computer import home

    return home.computer_dir() / "page-files"


def sweep() -> int:
    """Delete the copies that are a day old, and say how many. The
    scheduler's ``*/5`` sweep runs it. Blocking."""
    gone = 0
    for old in _folder().glob("*"):
        try:
            if time.time() - old.stat().st_mtime > KEEP_S:
                shutil.rmtree(old, ignore_errors=True)
                gone += 1
        except OSError:
            pass
    return gone


def ready(files: Sequence[Tuple[str, str]], accept: str = "") -> Tuple[List[str], List[str]]:
    """``(path, name)`` pairs copied for a page → the paths it is given, and
    what he should know about them. Blocking."""
    from services.headless_browser import safe_download_name
    from services.media import convert

    folder = _folder() / uuid.uuid4().hex[:12]
    paths: List[str] = []
    notes: List[str] = []
    for i, (src, name) in enumerate(files):
        name = safe_download_name(name)
        spot = folder / str(i)               # one folder each: two photos may share a name
        spot.mkdir(parents=True)
        with open(src, "rb") as fh:
            heic = convert.sniff(fh.read(32)) == ("image", "image/heic")
        jpeg = convert.to_jpeg(src, max_edge=FULL_SIZE) if heic and not takes_heic(accept) else None
        if jpeg:
            notes.append(f"{name} went as a JPEG (the page doesn't ask for HEIC)")
            name = Path(name).stem + ".jpg"
            (spot / name).write_bytes(jpeg)
        else:
            shutil.copyfile(src, spot / name)
        if not accepts(accept, name):
            notes.append(f"the page asks for {accept} here, so it may turn {name} down")
        paths.append(str(spot / name))
    return paths, notes
