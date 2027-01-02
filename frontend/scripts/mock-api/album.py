"""The photo album in the UX harness: both doors, one in-memory album.

``/api/hub`` (Settings → Hub photos) and ``/api/photo-door`` (the household's photo door) answer
with the shapes of ``backend/routers/hub_album.py``. The photos are drawn
here (SVG scenes, invented); point ``EDWARD_MOCK_PHOTOS`` at a folder of
JPEG/PNG files to look at real ones instead. Nothing is written to disk.
"""

from __future__ import annotations

import asyncio
import io
import mimetypes
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

VOCAB = ["pets", "dog", "cat", "people", "food", "outdoors", "travel", "home", "sunset", "snow"]

# name, caption, tags, favourite, hidden, days ago taken, days ago added, by, (width, height), palette
_SCENES = [
    ("lake-dogs.jpg", "Dogs at the lake", ["pets", "dog", "outdoors"], True, False, 730, 1, "household", (1600, 1200), ("#f7b267", "#3d6b8c", "#1f3b4d")),
    ("maple-snow.jpg", "", ["snow", "dog", "pets"], False, False, 340, 1, "household", (1200, 1600), ("#dfe9f3", "#a9c0d6", "#5b7690")),
    ("pepper-window.jpg", "Pepper on watch", ["pets", "cat", "home"], True, False, 60, 2, "owner", (1200, 1600), ("#ffd9a0", "#c98b5e", "#5a3d2b")),
    ("whiskers-box.jpg", "", ["pets", "cat"], False, False, 45, 3, "household", (1600, 1200), ("#f2d0c4", "#b76e79", "#4a2c40")),
    ("cabin-dock.jpg", "The dock at six", ["outdoors", "sunset", "travel"], True, False, 400, 20, "owner", (2000, 900), ("#ff9a76", "#7a3e65", "#24243e")),
    ("tacos.jpg", "", ["food"], False, True, 90, 30, "household", (1400, 1400), ("#ffe29a", "#e4572e", "#5f0f40")),
    ("garden.jpg", "First tomatoes", ["outdoors", "food"], False, False, 160, 40, "household", (1200, 1600), ("#d8f3dc", "#52b788", "#1b4332")),
    ("kitchen-dance.jpg", "", [], False, False, 200, 50, "owner", (1600, 1200), ("#cdb4db", "#6d597a", "#2b2d42")),
    ("old-scan.png", "", [], False, False, None, None, None, (1000, 1400), ("#e9dcc9", "#b08968", "#4e342e")),
    ("ridge.jpg", "Above the clouds", ["travel", "outdoors"], False, False, 365, 60, "owner", (1600, 1000), ("#bde0fe", "#4a6fa5", "#16324f")),
]

SETTINGS = {
    "slide_seconds": 30, "transition": "kenburns", "edward_presents": True, "order": "shuffle",
    "only": "all", "show_clock": True, "show_captions": False, "memories": True,
    "screensaver_minutes": 5, "night_mode": "off", "night_start": 22, "night_end": 7,
}


def _svg(w: int, h: int, colours: Tuple[str, str, str]) -> bytes:
    sky, mid, near = colours
    # Fine detail (the thin lines) is there to be zoomed into.
    lines = "".join(f'<path d="M0 {h * .8 + i * 9:.0f}H{w}" stroke="{sky}" stroke-opacity=".18" stroke-width="2"/>' for i in range(20))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="{sky}"/><stop offset="1" stop-color="{mid}"/></linearGradient></defs>'
        f'<rect width="{w}" height="{h}" fill="url(#g)"/><circle cx="{w * .7}" cy="{h * .3}" r="{h * .09}" fill="#fff" fill-opacity=".8"/>'
        f'<path d="M0 {h * .66}L{w * .28} {h * .42}L{w * .5} {h * .62}L{w * .74} {h * .38}L{w} {h * .64}V{h}H0Z" fill="{mid}"/>'
        f'<path d="M0 {h * .8}Q{w * .3} {h * .68} {w * .6} {h * .8}T{w} {h * .76}V{h}H0Z" fill="{near}"/>{lines}</svg>'
    ).encode()


class Album:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.settings = dict(SETTINGS)
        self.blobs: Dict[str, Tuple[str, bytes]] = {}
        self.meta: Dict[str, Dict[str, Any]] = {}
        self.order: List[str] = []
        self.running = False
        now = datetime.now(timezone.utc)
        folder = os.environ.get("EDWARD_MOCK_PHOTOS")
        real = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")) if folder else []
        for i in range(max(len(real), len(_SCENES)) if real else len(_SCENES)):
            name, caption, tags, fav, hidden, taken, added, by, size, colours = _SCENES[i % len(_SCENES)]
            if real:
                if i >= len(real):
                    break
                p = real[i]
                name, caption, tags = p.name, "" if i % 2 else p.stem.replace("-", " ").capitalize(), [p.stem.split("-")[0]]
                self.blobs[name] = (mimetypes.guess_type(p.name)[0] or "image/jpeg", p.read_bytes())
            else:
                self.blobs[name] = ("image/svg+xml", _svg(*size, colours))
            day = (now - timedelta(days=taken)).date() if taken else None
            if i == 0 and day:  # one photo from today's date in another year
                day = now.date().replace(year=now.year - 2, day=min(now.day, 28)) if now.day == 29 and now.month == 2 else now.date().replace(year=now.year - 2)
            self.meta[name] = {
                "name": name, "favorite": fav, "hidden": hidden, "caption": caption, "tags": list(tags),
                "tags_auto": bool(tags) and i % 2 == 0, "taken": day.isoformat() if day else None,
                "added": (now - timedelta(days=added)).isoformat(timespec="seconds") if added else None, "by": by,
            }
            self.order.append(name)

    def body(self) -> Dict[str, Any]:
        photos = [self.meta[n] for n in self.order]
        counts: Dict[str, int] = {}
        for p in photos:
            for t in [] if p["hidden"] else p["tags"]:
                counts[t] = counts.get(t, 0) + 1
        return {
            "photos": photos, "skipped_unsupported": 0, "skipped_names": [], "dir_present": True, "tags": counts,
            "tagging": {"enabled": True, "running": self.running, "untagged": sum(1 for p in photos if not p["tags"])},
        }


ALBUM = Album()


def _pil():
    try:
        from PIL import Image, ImageOps
        return Image, ImageOps
    except ImportError:
        return None


def _jpeg(img) -> Tuple[str, bytes]:
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=88)
    return "image/jpeg", out.getvalue()


def _turned(blob: Tuple[str, bytes], direction: str) -> Tuple[str, bytes]:
    mime, data = blob
    pil = _pil()
    if mime == "image/svg+xml" or pil is None:
        return blob
    Image, ImageOps = pil
    return _jpeg(ImageOps.exif_transpose(Image.open(io.BytesIO(data))).rotate(-90 if direction == "right" else 90, expand=True))


def _missing() -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Not found"})


def build(prefix: str, by: str) -> APIRouter:
    r = APIRouter(prefix=prefix)

    @r.get("/album")
    async def album():
        return ALBUM.body()

    @r.put("/album/order")
    async def order(request: Request):
        given = [n for n in (await request.json())["names"] if n in ALBUM.meta]
        ALBUM.order = given + [n for n in ALBUM.order if n not in given]
        return ALBUM.body()

    @r.post("/album/tag", status_code=202)
    async def tag():
        todo = [n for n in ALBUM.order if not ALBUM.meta[n]["tags"]]
        ALBUM.running = bool(todo)

        async def run():
            for i, n in enumerate(todo):
                await asyncio.sleep(2)
                if n in ALBUM.meta:
                    ALBUM.meta[n].update(tags=[VOCAB[i % len(VOCAB)]], tags_auto=True)
            ALBUM.running = False

        asyncio.create_task(run())
        return {"started": bool(todo), "untagged": len(todo)}

    @r.patch("/photos/{name}")
    async def patch(name: str, request: Request):
        if name not in ALBUM.meta:
            return _missing()
        body = await request.json()
        ALBUM.meta[name].update({k: v for k, v in body.items() if k in ("favorite", "hidden", "caption", "tags")})
        if "tags" in body:
            ALBUM.meta[name]["tags_auto"] = False
        return ALBUM.meta[name]

    @r.post("/photos/{name}/rotate")
    async def rotate(name: str, request: Request):
        if name not in ALBUM.meta:
            return _missing()
        stem, dot, ext = name.rpartition(".")
        stem, n = stem.split("-rotated")[0], 1
        new = f"{stem}-rotated{dot}{ext}"
        while new in ALBUM.meta:
            n += 1
            new = f"{stem}-rotated-{n}{dot}{ext}"
        ALBUM.blobs[new] = _turned(ALBUM.blobs.pop(name), (await request.json())["direction"])
        ALBUM.meta[new] = {**ALBUM.meta.pop(name), "name": new}
        ALBUM.order = [new if x == name else x for x in ALBUM.order]
        return {"name": new, "previous": name}

    @r.post("/photos/{name}/show")
    async def show(name: str):
        return {"showing": name, "seconds": 600} if name in ALBUM.blobs else _missing()

    @r.get("/photos/{name}/thumb")
    async def thumb(name: str):
        if name not in ALBUM.blobs:
            return _missing()
        mime, data = ALBUM.blobs[name]
        pil = _pil()
        if mime != "image/svg+xml" and pil:
            Image, ImageOps = pil
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
            img.thumbnail((480, 480))
            mime, data = _jpeg(img)
        return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400"})

    @r.get("/photos/{name}")
    async def full(name: str):
        if name not in ALBUM.blobs:
            return _missing()
        mime, data = ALBUM.blobs[name]
        return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400"})

    @r.delete("/photos/{name}")
    async def delete(name: str):
        if ALBUM.meta.pop(name, None) is None:
            return _missing()
        ALBUM.blobs.pop(name, None)
        ALBUM.order.remove(name)
        return {"deleted": name}

    @r.post("/photos")
    async def upload(request: Request):
        await asyncio.sleep(0.7)  # a phone's upload is never instant
        saved, rejected = [], []
        for f in (await request.form()).getlist("files"):
            name, data = f.filename, await f.read()
            if not (f.content_type or "").startswith("image/"):
                rejected.append({"ok": False, "name": name, "reason": "not a photo"})
                continue
            stem, dot, ext = name.rpartition(".")
            n, unique = 1, name
            while unique in ALBUM.meta:
                n += 1
                unique = f"{stem}-{n}{dot}{ext}"
            ALBUM.blobs[unique] = (f.content_type, data)
            ALBUM.meta[unique] = {
                "name": unique, "favorite": False, "hidden": False, "caption": "", "tags": [], "tags_auto": False,
                "taken": None, "added": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": by,
            }
            ALBUM.order.insert(0, unique)
            saved.append({"ok": True, "name": unique, "original": name, "converted": False})
        return {"saved": saved, "rejected": rejected, "saved_count": len(saved), "converted_count": 0}

    @r.get("/settings")
    async def settings():
        return ALBUM.settings

    @r.patch("/settings")
    async def patch_settings(request: Request):
        ALBUM.settings.update(await request.json())
        return ALBUM.settings

    return r


def mount(app) -> None:
    app.include_router(build("/api/hub", "owner"))
    app.include_router(build("/api/photo-door", "household"))

    @app.get("/api/photo-door/auth/status")
    async def status(request: Request):
        return {"authenticated": request.cookies.get("mock_photo_door_out") != "1"}

    @app.post("/api/photo-door/auth/login")
    async def login():
        res = JSONResponse({"message": "Login successful"})
        res.delete_cookie("mock_photo_door_out")
        return res

    @app.post("/api/photo-door/auth/logout")
    async def logout():
        res = JSONResponse({"message": "Logged out"})
        res.set_cookie("mock_photo_door_out", "1")
        return res
