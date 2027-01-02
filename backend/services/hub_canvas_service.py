"""The pet-station screen as Edward's universal expression surface.

Why (2026-09-02): the 7" touchscreen built for a pet's doses is also a
generic canvas Edward uses at will — a movie, an image, an alert, a note,
or a small HTML scene. One row of
state; the hub polls it and draws whatever is there over its normal
pages. A tap dismisses it and records that someone saw it.

Pure: ``make_content`` validates and normalises; ``is_expired`` decides
when the hub should drop it. I/O: ``show`` / ``clear`` / ``current``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse

KINDS = ("image", "video", "alert", "text", "html", "web")
MAX_HTML_CHARS = 60_000
MAX_BODY_CHARS = 4_000
MAX_SECONDS = 12 * 3600
# A show the owner did not ask for that names no end expires after this
# (2026-10-11): the pulse is change-only, so a failed clear must never leave
# a kitchen alert up. What the owner asks for (their turn, the hub's own
# panel) keeps "until cleared".
AUTONOMOUS_SHOW_SECONDS = 2 * 3600


@dataclass(frozen=True)
class CanvasContent:
    kind: str
    title: Optional[str]
    source: Optional[str]      # image / video URL
    body: Optional[str]        # alert / text / html
    embed_url: Optional[str]   # video: iframe URL for YouTube
    shown_at: datetime
    expires_at: Optional[datetime]
    shown_by: str = "edward"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind, "title": self.title, "source": self.source, "body": self.body,
            "embed_url": self.embed_url, "shown_at": self.shown_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None, "shown_by": self.shown_by,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CanvasContent":
        return cls(
            kind=d["kind"], title=d.get("title"), source=d.get("source"), body=d.get("body"),
            embed_url=d.get("embed_url"), shown_at=datetime.fromisoformat(d["shown_at"]),
            expires_at=datetime.fromisoformat(d["expires_at"]) if d.get("expires_at") else None,
            shown_by=d.get("shown_by") or "edward",
        )


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _check_url(source: Optional[str]) -> str:
    s = (source or "").strip()
    if s.startswith("/api/hub/photos/") or s.startswith("/api/files/"):
        return s
    p = urlparse(s)
    if p.scheme != "https" or not p.netloc:
        raise ValueError("source must be an https:// URL or a local /api/hub/photos/... path")
    return s


def _youtube_embed(source: str) -> Optional[str]:
    from services import hub_video_service

    p = urlparse(source)
    if p.netloc not in hub_video_service.YT_HOSTS:
        return None
    vid = hub_video_service.youtube_id(source)
    if not vid:
        raise ValueError("could not read a YouTube video id from that URL")
    return hub_video_service.embed_url(vid)


def make_content(
    *, kind: str, title: Optional[str] = None, source: Optional[str] = None, body: Optional[str] = None,
    seconds: int = 0, now: Optional[datetime] = None, shown_by: str = "edward",
) -> CanvasContent:
    now = _utc(now or datetime.now(timezone.utc))
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; use one of {', '.join(KINDS)}")
    title = (title or "").strip()[:120] or None
    try:
        seconds = int(seconds or 0)
    except (TypeError, ValueError):
        raise ValueError("seconds must be an integer")
    expires = None if seconds <= 0 else now + timedelta(seconds=min(seconds, MAX_SECONDS))

    src = embed = None
    text = None
    if kind == "web":
        src = _check_url(source)
        if not src.startswith("https://"):
            raise ValueError("web needs an https:// address")
    elif kind in ("image", "video"):
        src = _check_url(source)
        if kind == "video":
            embed = _youtube_embed(src)
    else:
        text = (body or "").strip()
        if not text:
            raise ValueError(f"{kind} needs a body")
        cap = MAX_HTML_CHARS if kind == "html" else MAX_BODY_CHARS
        if len(text) > cap:
            raise ValueError(f"{kind} body is too long ({len(text)} > {cap} chars)")
    return CanvasContent(kind=kind, title=title, source=src, body=text, embed_url=embed,
                         shown_at=now, expires_at=expires, shown_by=shown_by)


def frame_refusal(headers: Dict[str, str]) -> Optional[str]:
    """Why a site cannot be drawn inside the hub's page, from its response
    headers; None when nothing forbids it. Pure. A blank iframe on the
    counter is worse than Edward saying so (2026-11-09)."""
    low = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    xfo = low.get("x-frame-options", "").strip().lower()
    if xfo.startswith(("deny", "sameorigin", "allow-from")):
        return f"X-Frame-Options: {xfo}"
    for part in low.get("content-security-policy", "").split(";"):
        words = part.strip().split()
        if words and words[0].lower() == "frame-ancestors" and "*" not in words[1:]:
            return "its Content-Security-Policy names who may frame it"
    return None


async def _site_headers(url: str) -> Dict[str, str]:
    """The site's response headers, through the SSRF guard."""
    from services import netguard

    fetched = await netguard.guarded_get(url, max_bytes=2048, timeout_s=8)
    return dict(fetched.headers)


def is_expired(content: CanvasContent, now: datetime) -> bool:
    return content.expires_at is not None and _utc(now) >= _utc(content.expires_at)


# ---- I/O ------------------------------------------------------------------------

async def _row(session):
    from services.database import HubCanvasModel
    row = await session.get(HubCanvasModel, "default")
    if row is None:
        row = HubCanvasModel(id="default")
        session.add(row)
    return row


async def current(*, now: Optional[datetime] = None) -> Optional[CanvasContent]:
    from services.database import async_session
    async with async_session() as session:
        row = await _row(session)
        if not row.content:
            return None
        try:
            content = CanvasContent.from_dict(json.loads(row.content))
        except (ValueError, KeyError, TypeError):
            return None
    if is_expired(content, now or datetime.now(timezone.utc)):
        return None
    return content


def default_seconds(seconds: Any, shown_by: str, owner_asked: bool) -> Any:
    """``AUTONOMOUS_SHOW_SECONDS`` for Edward's own show with no end; else
    ``seconds`` as given. Pure."""
    try:
        given = int(seconds or 0)
    except (TypeError, ValueError):
        return seconds  # make_content says what is wrong with it
    if given <= 0 and shown_by == "edward" and not owner_asked:
        return AUTONOMOUS_SHOW_SECONDS
    return seconds


async def show(**kwargs) -> Dict[str, Any]:
    from services.database import async_session
    from services.screen_service import owner_asked_now

    kwargs["seconds"] = default_seconds(kwargs.get("seconds", 0), kwargs.get("shown_by", "edward"),
                                        owner_asked_now())
    content = make_content(**kwargs)
    if content.kind == "web":
        try:
            why = frame_refusal(await _site_headers(content.source or ""))
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001 — a site that cannot be reached is not shown
            raise ValueError(f"could not reach that site ({type(exc).__name__}: {exc})") from exc
        if why:
            raise ValueError(f"that site refuses to be shown inside another page ({why}); "
                             "read it and show what matters as kind=html or text instead")
    async with async_session() as session:
        row = await _row(session)
        row.content = json.dumps(content.as_dict())
        row.dismissed_at = None
        row.dismissed_by = None
        await session.commit()
    if content.kind == "video" and content.source:
        from services import hub_video_service

        await hub_video_service.note_played(content.source, content.title)
    print(f"[canvas] show {content.kind}" + (f" '{content.title}'" if content.title else "") +
          (f" until {content.expires_at:%H:%M:%S}Z" if content.expires_at else " until cleared"))
    return content.as_dict()


async def clear(*, by: str = "edward") -> bool:
    from services.database import async_session
    async with async_session() as session:
        row = await _row(session)
        had = bool(row.content)
        row.content = None
        row.dismissed_at = datetime.utcnow()
        row.dismissed_by = by
        await session.commit()
    if had:
        print(f"[canvas] cleared by {by}")
    return had
