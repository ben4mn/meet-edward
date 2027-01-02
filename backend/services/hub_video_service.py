"""The video shelf on the household screen (2026-11-09).

"Edward, put on that carbonara video" plays on the hub through the canvas
(``hub_canvas_service``, kind ``video``). This module remembers what was
played — the last dozen, once each — so the cook can tap one back on with
flour on their hands instead of asking again.

One JSON row (``display_config`` id ``hub_videos``). Pure: ``youtube_id``,
``remember``, ``read_results``.

``search`` (2026-12-31) asks YouTube the way its own web page does, with no
key and no sign-in, and leaves out what would only show "Video unavailable"
in the kitchen's player. If YouTube changes its page, the search says it
failed; the shelf and Edward's own "put on that video" don't depend on it.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

MAX_SHELF = 12
CONFIG_ID = "hub_videos"
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com",
            "www.youtube-nocookie.com"}
_ID = re.compile(r"[A-Za-z0-9_-]{6,20}")

SEARCH_URL = "https://www.youtube.com/youtubei/v1/search?prettyPrint=false"
SEARCH_CLIENT = {"client": {"clientName": "WEB", "clientVersion": "2.20261201.00.00", "hl": "en", "gl": "US"}}
ONLY_VIDEOS = "EgIQAQ=="  # the page's own "Type: Video" filter
MAX_QUERY = 120
MAX_RESULTS = 18
SEARCH_TIMEOUT_S = 8
SEARCH_KEEP_S = 15 * 60


class SearchFailed(Exception):
    """YouTube could not be asked, or its answer not read."""


def youtube_id(url: Optional[str]) -> Optional[str]:
    """The video id in a YouTube link (watch, youtu.be, shorts, live, embed), else None."""
    try:
        p = urlparse((url or "").strip())
    except ValueError:
        return None
    if p.netloc.lower() not in YT_HOSTS:
        return None
    parts = [s for s in p.path.split("/") if s]
    vid = None
    if p.netloc.lower() == "youtu.be":
        vid = parts[0] if parts else None
    elif parts and parts[0] in ("embed", "shorts", "live", "v") and len(parts) > 1:
        vid = parts[1]
    else:
        vid = (parse_qs(p.query).get("v") or [None])[0]
    return vid if vid and _ID.fullmatch(vid) else None


def embed_url(video_id: str) -> str:
    return (f"https://www.youtube.com/embed/{video_id}"
            "?autoplay=1&mute=0&playsinline=1&rel=0&modestbranding=1")


def remember(shelf: List[Dict[str, Any]], *, url: str, title: Optional[str] = None,
             now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """``url`` goes to the front of the shelf; an earlier copy is dropped."""
    now = now or datetime.now(timezone.utc)
    vid = youtube_id(url)
    key = vid or url
    rest = [v for v in shelf if (v.get("video_id") or v.get("url")) != key]
    old = next((v for v in shelf if (v.get("video_id") or v.get("url")) == key), None)
    entry = {
        "url": url,
        "video_id": vid,
        "title": (title or "").strip()[:120] or (old or {}).get("title") or None,
        "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else None,
        "played_at": now.isoformat(),
    }
    return ([entry] + rest)[:MAX_SHELF]


def _said(node: Any) -> Optional[str]:
    """YouTube's text: ``{"simpleText": …}`` or ``{"runs": [{"text": …}]}``."""
    if not isinstance(node, dict):
        return None
    text = node.get("simpleText") or "".join(str(r.get("text", "")) for r in node.get("runs") or [] if isinstance(r, dict))
    return " ".join(text.split()) or None


def read_results(data: Any) -> List[Dict[str, Any]]:
    """Every video in a search answer, in its order, wherever the page nests them."""
    found: List[Dict[str, Any]] = []
    seen = set()
    todo = [data]
    while todo:
        node = todo.pop()
        if isinstance(node, list):
            todo.extend(reversed(node))
        elif isinstance(node, dict):
            video = node.get("videoRenderer")
            vid = video.get("videoId") if isinstance(video, dict) else None
            if isinstance(vid, str) and _ID.fullmatch(vid) and vid not in seen:
                seen.add(vid)
                found.append({
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "video_id": vid,
                    "title": (_said(video.get("title")) or "Video")[:120],
                    "channel": _said(video.get("ownerText")),
                    "length": _said(video.get("lengthText")),
                    "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                })
            else:
                todo.extend(reversed(list(node.values())))
    return found


# ---- I/O ------------------------------------------------------------------

_searched: Dict[str, Any] = {}  # words -> (when, videos)


async def _playable(client: Any, video: Dict[str, Any]) -> bool:
    """False only when the owner turned embedding off (oEmbed says 401/403);
    anything else, a timeout included, keeps the video."""
    try:
        r = await client.get("https://www.youtube.com/oembed", params={"format": "json", "url": video["url"]}, timeout=2.5)
        return r.status_code not in (401, 403)
    except Exception:  # noqa: BLE001
        return True


async def search(words: str) -> List[Dict[str, Any]]:
    import httpx

    query = " ".join((words or "").split())[:MAX_QUERY]
    if not query:
        return []
    key = query.lower()
    kept = _searched.get(key)
    if kept and time.monotonic() - kept[0] < SEARCH_KEEP_S:
        return kept[1]
    try:
        async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT_S) as client:
            r = await client.post(SEARCH_URL, json={"context": SEARCH_CLIENT, "query": query, "params": ONLY_VIDEOS})
            r.raise_for_status()
            data = r.json()
            videos = read_results(data)[:MAX_RESULTS]
            plays = await asyncio.gather(*(_playable(client, v) for v in videos))
    except Exception as exc:  # noqa: BLE001
        print(f"[hub-video] search failed: {type(exc).__name__}: {exc}")
        raise SearchFailed("I couldn't reach YouTube just now") from exc
    if not videos and "contents" not in (data if isinstance(data, dict) else {}):
        raise SearchFailed("YouTube answered in a way I can't read")
    videos = [v for v, ok in zip(videos, plays) if ok]
    if len(_searched) > 40:
        _searched.clear()
    _searched[key] = (time.monotonic(), videos)
    return videos

async def shelf() -> List[Dict[str, Any]]:
    from services.database import DisplayConfigModel, async_session

    async with async_session() as session:
        row = await session.get(DisplayConfigModel, CONFIG_ID)
        if row is None:
            return []
        try:
            data = json.loads(row.data or "[]")
        except json.JSONDecodeError:
            return []
    return [v for v in data if isinstance(v, dict)] if isinstance(data, list) else []


async def note_played(url: str, title: Optional[str] = None) -> None:
    """Called by the canvas when a video goes up. Never raises: the shelf
    is a convenience, the video is the point."""
    from services.database import DisplayConfigModel, async_session

    try:
        async with async_session() as session:
            row = await session.get(DisplayConfigModel, CONFIG_ID)
            try:
                current = json.loads(row.data or "[]") if row is not None else []
            except json.JSONDecodeError:
                current = []
            blob = json.dumps(remember(current if isinstance(current, list) else [], url=url, title=title))
            if row is None:
                session.add(DisplayConfigModel(id=CONFIG_ID, data=blob, updated_by="hub"))
            else:
                row.data = blob
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        print(f"[hub-video] shelf not updated: {type(exc).__name__}: {exc}")
