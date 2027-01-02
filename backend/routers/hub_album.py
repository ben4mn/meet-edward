"""The photo album's routes: ``routers/hub.py`` mounts them under ``/hub``.

The routes carry no prefix of their own — the includer supplies it — and
``by`` is only who an upload is recorded as. The household photo door
(``routers/photo_door.py``) has its own smaller set over the same files.

The files are ``hub_photos_service``'s (every path check lives there); what
is said about a photo is ``hub_album_service``'s. A file operation that
succeeded is never failed by its bookkeeping: the note is logged instead.
"""

import asyncio
import logging
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Photos never change under a given name (a rotate writes a new one), so
# the Pi may cache them. nosniff because the directory is writable from a
# browser: the extension whitelist decides the Content-Type, not a sniffer.
PHOTO_HEADERS = {
    "Cache-Control": "private, max-age=86400",
    "X-Content-Type-Options": "nosniff",
}


# How long "Show in the kitchen now" holds the screen.
SHOW_SECONDS = 600


class OrderRequest(BaseModel):
    names: List[str]


class PhotoPatch(BaseModel):
    favorite: Optional[bool] = None
    hidden: Optional[bool] = None
    caption: Optional[str] = None
    tags: Optional[List[str]] = None


class RotateRequest(BaseModel):
    direction: str  # "left" | "right"


async def _noted(what: str, coro) -> None:
    """Run one piece of album bookkeeping; a failure is logged, never raised."""
    try:
        await coro
    except Exception:  # noqa: BLE001
        logger.warning("album: could not record %s", what, exc_info=True)


def build_album_router(by: str) -> APIRouter:
    router = APIRouter()

    @router.get("/album")
    async def album():
        from services import hub_album_service

        return await hub_album_service.get_album()

    @router.put("/album/order")
    async def album_order(body: OrderRequest):
        from services import hub_album_service

        return await hub_album_service.set_order(body.names)

    @router.post("/album/tag", status_code=202)
    async def album_tag():
        """Start a tagging pass; it runs on after this answers."""
        from services import hub_album_service

        return await hub_album_service.start_tagging()

    @router.patch("/photos/{name}")
    async def patch_photo(name: str, body: PhotoPatch):
        from services import hub_album_service

        view = await hub_album_service.patch_photo(
            name, favorite=body.favorite, hidden=body.hidden, caption=body.caption, tags=body.tags,
        )
        if view is None:
            raise HTTPException(status_code=404, detail="Not found")
        return view

    @router.post("/photos/{name}/rotate")
    async def rotate_photo(name: str, body: RotateRequest):
        from services import hub_album_service, hub_photos_service

        if body.direction not in hub_photos_service.ROTATIONS:
            raise HTTPException(status_code=422, detail="direction must be left or right")
        new = await asyncio.to_thread(hub_photos_service.rotate_photo, name, body.direction)
        if new is None:
            raise HTTPException(status_code=404, detail="That photo can't be rotated")
        await _noted(f"the rotate of {name}", hub_album_service.note_rotated(name, new))
        return {"name": new, "previous": name}

    @router.post("/photos/{name}/show")
    async def show_photo(name: str):
        """Put one photo on the household screen now, for a few minutes (a tap
        there puts it away). Never over a video, a website or an alert: someone
        may be cooking along, and a photo is not worth their place in it."""
        from services import hub_album_service, hub_canvas_service, hub_photos_service

        if hub_photos_service.safe_photo_path(hub_photos_service.PHOTOS_DIR, name) is None:
            raise HTTPException(status_code=404, detail="Not found")
        now = await hub_canvas_service.current()
        if now and now.kind in ("video", "web", "alert"):
            raise HTTPException(status_code=409, detail="Something else is on the household screen")
        caption = await hub_album_service.caption_of(name)
        await hub_canvas_service.show(
            kind="image", title=caption or None, source=f"/api/hub/photos/{quote(name)}",
            seconds=SHOW_SECONDS, shown_by="user",
        )
        return {"showing": name, "seconds": SHOW_SECONDS}

    @router.get("/photos/{name}/thumb")
    async def photo_thumb(name: str):
        from services import hub_photos_service

        path = await asyncio.to_thread(hub_photos_service.thumbnail_path, name)
        if path is None:
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(path, headers=PHOTO_HEADERS)

    @router.get("/photos/{name}")
    async def photo_file(name: str):
        from services import hub_photos_service

        path = hub_photos_service.safe_photo_path(hub_photos_service.PHOTOS_DIR, name)
        if path is None:
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(path, headers=PHOTO_HEADERS)

    @router.delete("/photos/{name}")
    async def delete_photo(name: str):
        from services import hub_album_service, hub_photos_service

        if not hub_photos_service.delete_photo(name):
            raise HTTPException(status_code=404, detail="Not found")
        await _noted(f"the delete of {name}", hub_album_service.note_deleted(name))
        return {"deleted": name}

    @router.post("/photos")
    async def upload_photos(files: List[UploadFile] = File(...)):
        """Add photos to the album from a phone.

        Partial success is the normal case — pick twenty photos on an
        iPhone and one of them will be a screen recording — so every file
        reports its own outcome instead of one bad pick failing the batch.
        """
        from services import hub_album_service, hub_photos_service

        results = []
        for upload in files:
            data = await upload.read()
            result = await asyncio.to_thread(hub_photos_service.save_upload, data, upload.filename or "")
            await upload.close()
            results.append(result)
            if result["ok"]:
                await _noted(f"the upload of {result['name']}", hub_album_service.note_upload(result["name"], by))
                # One background look at the new photo — only when tagging is on.
                hub_album_service.schedule_tagging(result["name"])

        saved = [r for r in results if r["ok"]]
        return {
            "saved": saved,
            "rejected": [r for r in results if not r["ok"]],
            "saved_count": len(saved),
            "converted_count": sum(1 for r in saved if r.get("converted")),
        }

    return router
