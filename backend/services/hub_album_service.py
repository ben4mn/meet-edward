"""The hub's photo album: what the household says about each photo.

The files live in ``~/edward-photos`` (``hub_photos_service`` owns the
directory and every path check). This module owns everything *about* a
photo — the order, favourites, hidden, captions, tags, the day it was
taken, who added it — as one JSON row (``DisplayConfigModel`` id
``hub_album``), the same pattern as ``hub_settings_service``:

    {"order": [names],
     "meta": {name: {"favorite", "hidden", "caption", "tags", "tags_auto",
                     "taken", "added", "by", "tagged_at"}}}

Rules that must hold:

* The directory is the truth about which photos exist. A name in the row
  that is not on disk is never listed; a file on disk the row has never
  heard of is listed first.
* The kiosk never gets a hidden photo, and a filter that matches nothing
  falls back to the whole album — never a black screensaver.
* Smart tags (a background model looking at the 480 px thumbnail) never
  overwrite what a person typed, and ``EDWARD_PHOTO_TAGGING=off`` means no
  model is ever called.
* Nothing here returns the host's directory path except ``kiosk_listing``,
  which keeps the ``dir`` key ``GET /api/hub/photos`` has always had.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import shutil
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from services import hub_photos_service
from services.llm_utils import build_background_llm

logger = logging.getLogger(__name__)

CONFIG_ID = "hub_album"

MAX_TAGS = 8
MAX_TAG_LENGTH = 24
MAX_CAPTION_LENGTH = 140
_TAG_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789 -")

# What the model may say. A tag outside this list is dropped, so the
# filter chips on the phone stay a short, stable set.
TAG_VOCABULARY = (
    "pets", "dog", "cat", "people", "kids", "selfie", "food", "outdoors",
    "nature", "beach", "snow", "travel", "home", "holiday", "celebration",
    "sunset", "city", "funny",
)

MAX_TAGGING_RUN = 200
MAX_CONSECUTIVE_FAILURES = 3
TAKEN_TIMEOUT_S = 10


# ---------------------------------------------------------------------------
# Pure
# ---------------------------------------------------------------------------


def normalize_state(raw: Any) -> Dict[str, Any]:
    """Whatever was stored, as ``{"order": [str], "meta": {str: dict}}``."""
    data = raw if isinstance(raw, dict) else {}
    order = data.get("order")
    meta = data.get("meta")
    return {
        "order": [n for n in order if isinstance(n, str)] if isinstance(order, list) else [],
        "meta": (
            {k: v for k, v in meta.items() if isinstance(k, str) and isinstance(v, dict)}
            if isinstance(meta, dict) else {}
        ),
    }


def _meta(state: Any, name: str) -> Dict[str, Any]:
    if not isinstance(state, dict):
        return {}
    meta = state.get("meta")
    entry = meta.get(name) if isinstance(meta, dict) else None
    return entry if isinstance(entry, dict) else {}


def _added(state: Any, name: str) -> str:
    added = _meta(state, name).get("added")
    return added if isinstance(added, str) else ""


def _newest_first(names: Iterable[str], state: Any) -> List[str]:
    """``added`` descending; a photo nobody recorded comes after, by name."""
    names = list(names)
    dated = sorted((n for n in names if _added(state, n)), key=lambda n: n)
    dated.sort(key=lambda n: _added(state, n), reverse=True)
    return dated + sorted(n for n in names if not _added(state, n))


def album_order(names_on_disk: Iterable[str], state: Any) -> List[str]:
    """The household's order: new photos first, then the order they set."""
    on_disk = list(dict.fromkeys(names_on_disk))
    present = set(on_disk)
    stored = normalize_state(state)["order"]
    ordered = [n for n in dict.fromkeys(stored) if n in present]
    placed = set(ordered)
    return _newest_first((n for n in on_disk if n not in placed), state) + ordered


def clean_tags(raw: Any) -> List[str]:
    """Lower-case, ``[a-z0-9 -]`` only, ≤ 24 chars each, no repeats, ≤ 8."""
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[str] = []
    for item in raw:
        if item is None or isinstance(item, (bool, dict, list, tuple)):
            continue
        tag = "".join(c for c in str(item).strip().lower() if c in _TAG_CHARS)
        tag = " ".join(tag.split())[:MAX_TAG_LENGTH].strip()
        if tag and tag not in out:
            out.append(tag)
        if len(out) >= MAX_TAGS:
            break
    return out


def clean_caption(raw: Any) -> str:
    """One stripped line, ≤ 140 chars."""
    if raw is None or isinstance(raw, (bool, dict, list, tuple)):
        return ""
    return " ".join(str(raw).split())[:MAX_CAPTION_LENGTH].strip()


def _clean_taken(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        return None


def photo_view(name: str, state: Any) -> Dict[str, Any]:
    """What a client sees of one photo. Exactly these keys."""
    m = _meta(state, name)
    by = m.get("by")
    return {
        "name": name,
        "favorite": bool(m.get("favorite", False)),
        "hidden": bool(m.get("hidden", False)),
        "caption": clean_caption(m.get("caption")),
        "tags": clean_tags(m.get("tags")),
        "tags_auto": bool(m.get("tags_auto", False)),
        "taken": _clean_taken(m.get("taken")),
        "added": _added(state, name) or None,
        "by": by if isinstance(by, str) and by else None,
    }


def _is_memory(taken: Optional[str], today: date) -> bool:
    """Taken on this month and day, in an earlier year."""
    if not taken:
        return False
    try:
        d = date.fromisoformat(taken)
    except ValueError:
        return False
    return (d.month, d.day) == (today.month, today.day) and d.year < today.year


def playlist(
    names_on_disk: Iterable[str],
    state: Any,
    settings: Optional[Dict[str, Any]],
    seed: int,
    today: date,
) -> List[str]:
    """What the kiosk plays, in the order it plays it."""
    settings = settings if isinstance(settings, dict) else {}
    ordered = album_order(names_on_disk, state)
    views = {n: photo_view(n, state) for n in ordered}
    visible = [n for n in ordered if not views[n]["hidden"]]

    only = settings.get("only") or "all"
    if only == "favorites":
        chosen = [n for n in visible if views[n]["favorite"]]
    elif only != "all":
        chosen = [n for n in visible if only in views[n]["tags"]]
    else:
        chosen = visible
    if not chosen:
        chosen = visible

    order = settings.get("order") or "shuffle"
    if order == "newest":
        chosen = _newest_first(chosen, state)
    elif order == "shuffle" and seed:
        chosen = list(chosen)
        random.Random(seed).shuffle(chosen)

    if settings.get("memories"):
        memories = [n for n in chosen if _is_memory(views[n]["taken"], today)]
        if memories:
            kept = set(memories)
            chosen = memories + [n for n in chosen if n not in kept]
    return chosen


def rename(state: Dict[str, Any], old: str, new: str) -> None:
    """``old`` became ``new`` (a rotate): its meta and its place go along."""
    meta = state.setdefault("meta", {})
    if old in meta:
        meta[new] = meta.pop(old)
    order = state.setdefault("order", [])
    if old in order:
        state["order"] = [new if n == old else n for n in order if n != new]


def forget(state: Dict[str, Any], name: str) -> None:
    state.setdefault("meta", {}).pop(name, None)
    state["order"] = [n for n in state.get("order", []) if n != name]


def _untagged(names: Iterable[str], state: Any) -> List[str]:
    return [n for n in names if not _meta(state, n).get("tagged_at")]


def _tag_counts(names: Iterable[str], state: Any) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for n in names:
        view = photo_view(n, state)
        if view["hidden"]:
            continue
        for tag in view["tags"]:
            counts[tag] = counts.get(tag, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# The row
# ---------------------------------------------------------------------------

# One lock around every read-modify-write of the row: an upload of twenty
# photos, a tagging run and a drag-to-reorder all write it.
_LOCK = asyncio.Lock()


async def _load_state() -> Dict[str, Any]:
    from services.database import DisplayConfigModel, async_session

    raw: Any = {}
    async with async_session() as session:
        row = await session.get(DisplayConfigModel, CONFIG_ID)
        if row is not None:
            try:
                raw = json.loads(row.data or "{}")
            except json.JSONDecodeError:
                logger.warning("hub album row was not valid JSON; starting empty")
    return normalize_state(raw)


async def _save_state(state: Dict[str, Any], updated_by: str = "user") -> None:
    from services.database import DisplayConfigModel, async_session

    data = json.dumps(normalize_state(state))
    async with async_session() as session:
        row = await session.get(DisplayConfigModel, CONFIG_ID)
        if row is None:
            session.add(DisplayConfigModel(id=CONFIG_ID, data=data, updated_by=updated_by))
        else:
            row.data = data
            row.updated_by = updated_by
        await session.commit()


async def _mutate(change: Callable[[Dict[str, Any]], Any]) -> Any:
    async with _LOCK:
        state = await _load_state()
        result = change(state)
        await _save_state(state)
        return result


def _on_disk() -> Dict[str, Any]:
    """The directory's own listing (sorted names, skipped count, present)."""
    return hub_photos_service.list_photos()


def _in_album(name: str) -> bool:
    return hub_photos_service.safe_photo_path(hub_photos_service.PHOTOS_DIR, name) is not None


# ---------------------------------------------------------------------------
# Reading and editing
# ---------------------------------------------------------------------------


def _album_body(listing: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    names = listing["photos"]
    return {
        "photos": [photo_view(n, state) for n in album_order(names, state)],
        "skipped_unsupported": listing["skipped_unsupported"],
        "skipped_names": hub_photos_service.unsupported_names() if listing["skipped_unsupported"] else [],
        "dir_present": listing["dir_present"],
        "tags": _tag_counts(names, state),
        "tagging": {
            "enabled": tagging_enabled(),
            "running": tagging_running(),
            "untagged": len(_untagged(names, state)),
        },
    }


async def get_album() -> Dict[str, Any]:
    """The whole album for the phone. Never the host's directory path."""
    return _album_body(_on_disk(), await _load_state())


async def caption_of(name: str) -> str:
    return photo_view(name, await _load_state())["caption"]


async def set_order(names: Iterable[str]) -> Dict[str, Any]:
    """Store the given order. Names not on disk are ignored; photos on
    disk the request left out keep their relative place after it."""
    listing = _on_disk()
    present = set(listing["photos"])
    given = [n for n in dict.fromkeys(n for n in names if isinstance(n, str)) if n in present]

    def change(state: Dict[str, Any]) -> Dict[str, Any]:
        said = set(given)
        rest = [n for n in album_order(listing["photos"], state) if n not in said]
        state["order"] = given + rest
        return _album_body(listing, state)

    return await _mutate(change)


async def patch_photo(
    name: str,
    favorite: Optional[bool] = None,
    hidden: Optional[bool] = None,
    caption: Optional[str] = None,
    tags: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Change what is said about one photo; None if it is not in the album."""
    if not _in_album(name):
        return None

    def change(state: Dict[str, Any]) -> Dict[str, Any]:
        entry = state["meta"].setdefault(name, {})
        if favorite is not None:
            entry["favorite"] = bool(favorite)
        if hidden is not None:
            entry["hidden"] = bool(hidden)
        if caption is not None:
            entry["caption"] = clean_caption(caption)
        if tags is not None:
            # A person's tags are theirs: the model never replaces them.
            entry["tags"] = clean_tags(tags)
            entry["tags_auto"] = False
        return photo_view(name, state)

    return await _mutate(change)


def taken_date(path: Path | str) -> Optional[str]:
    """The day the photo was taken, from ``sips -g creation`` (a line like
    ``  creation: 2024:06:01 10:22:33``). None on any failure."""
    if shutil.which("sips") is None:
        return None
    try:
        result = subprocess.run(
            ["sips", "-g", "creation", str(path)],
            capture_output=True, text=True, timeout=TAKEN_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    match = re.search(r"^\s*creation:\s*(\d{4}):(\d{2}):(\d{2})\b", result.stdout or "", re.MULTILINE)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return None


async def note_upload(name: str, by: Optional[str]) -> None:
    """A photo just landed: when, from whom, and the day it was taken."""
    try:
        taken = await asyncio.to_thread(taken_date, hub_photos_service.PHOTOS_DIR / name)
    except Exception:  # noqa: BLE001 — a date we cannot read is no date
        taken = None

    def change(state: Dict[str, Any]) -> None:
        entry = state["meta"].setdefault(name, {})
        entry["added"] = _now_iso()
        entry["by"] = by or None
        entry["taken"] = taken
        # A new photo goes first, even when it reuses a deleted one's name.
        state["order"] = [n for n in state["order"] if n != name]

    await _mutate(change)


async def note_rotated(old: str, new: str) -> None:
    await _mutate(lambda state: rename(state, old, new))


async def note_deleted(name: str) -> None:
    await _mutate(lambda state: forget(state, name))


async def kiosk_listing(seed: int = 0) -> Dict[str, Any]:
    """What ``GET /api/hub/photos?seed=`` answers: the playlist, and what
    is known about each photo in it."""
    from services import hub_settings_service
    from services.timezone_utils import get_user_tz

    listing = _on_disk()
    state = await _load_state()
    try:
        settings = await hub_settings_service.get_settings()
    except Exception:  # noqa: BLE001 — the album still plays on defaults
        logger.warning("hub settings unreadable; the album plays on defaults", exc_info=True)
        settings = hub_settings_service.normalize(None)
    today = datetime.now(get_user_tz()).date()
    names = playlist(listing["photos"], state, settings, seed, today)
    return {
        "photos": names,
        "items": {n: photo_view(n, state) for n in names},
        "skipped_unsupported": listing["skipped_unsupported"],
        "dir": listing["dir"],
        "dir_present": listing["dir_present"],
    }


# ---------------------------------------------------------------------------
# Smart tags
# ---------------------------------------------------------------------------

TAG_PROMPT = (
    "Look at this household photo and answer with strict JSON only, no other text: "
    '{"tags": [...], "caption": "..."}. '
    "tags: up to 5, chosen only from this list: " + ", ".join(TAG_VOCABULARY) + ". "
    "caption: at most 8 plain words saying what the photo shows. "
    "Never guess anyone's name."
)

_tagging_task: Optional[asyncio.Task] = None
_one_off_tasks: set = set()


def tagging_enabled() -> bool:
    """``EDWARD_PHOTO_TAGGING=off`` is the kill switch (read per call)."""
    return os.environ.get("EDWARD_PHOTO_TAGGING", "on").strip().lower() not in ("off", "0", "false", "no")


def tagging_running() -> bool:
    return _tagging_task is not None and not _tagging_task.done()


def _stop_errors() -> tuple:
    """The two ways the model says "not now": out of budget, or deferred."""
    from services.llm_rate_gate import LLMRateLimitDeferred
    from services.llm_spend import LLMSpendCapReached

    return (LLMSpendCapReached, LLMRateLimitDeferred)


def _thumbnail_b64(name: str) -> Optional[str]:
    """The 480 px thumbnail as base64 JPEG, the way attachment_vision
    prepares any image for a model."""
    from services.attachment_vision import prepare_image_for_model

    path = hub_photos_service.thumbnail_path(name)
    if path is None:
        return None
    block = prepare_image_for_model(path)
    return block["data"] if block else None


def _reply_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return str(content or "")


def parse_tag_reply(text: str) -> Optional[Dict[str, Any]]:
    """``{"tags": [vocabulary only], "caption": str}`` or None."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("tags"), list):
        return None
    tags = [t for t in clean_tags(data["tags"]) if t in TAG_VOCABULARY]
    if ("cat" in tags or "dog" in tags) and "pets" not in tags:
        tags = (["pets"] + tags)[:8]
    caption = " ".join(clean_caption(data.get("caption")).split()[:8])
    return {"tags": tags, "caption": caption}


def _hand_tagged(entry: Dict[str, Any]) -> bool:
    return not entry.get("tags_auto") and bool(clean_tags(entry.get("tags")))


async def tag_photo(name: str) -> bool:
    """Ask the background model what one photo shows and store it.

    True when the photo is now marked looked-at. A spend-cap or deferral
    is raised (the run stops on it); any other failure is False and the
    photo stays untagged, to be tried again.
    """
    if not tagging_enabled() or not _in_album(name):
        return False

    before = _meta(await _load_state(), name)
    parsed: Optional[Dict[str, Any]] = None
    if not (_hand_tagged(before) and clean_caption(before.get("caption"))):
        # Something is the model's to fill in — otherwise there is nothing
        # to ask and the photo is simply marked.
        try:
            data = await asyncio.to_thread(_thumbnail_b64, name)
            if not data:
                return False
            from langchain_core.messages import HumanMessage

            # Built here so the ledger names this job (caller_label) and
            # the call is priced on the background route like the rest.
            llm = build_background_llm(max_tokens=200, priority="background")
            resp = await llm.ainvoke([HumanMessage(content=[
                {"type": "text", "text": TAG_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}},
            ])])
            parsed = parse_tag_reply(_reply_text(getattr(resp, "content", "")))
        except _stop_errors():
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("photo tagging failed for %s: %s", name, exc)
            return False
        if parsed is None:
            logger.info("photo tagging: no JSON in the reply for %s", name)
            return False

    # Photos that were in the album before it kept facts were never read
    # for their date; this pass is the one place every photo is looked at.
    taken: Optional[str] = None
    if not before.get("taken"):
        taken = await asyncio.to_thread(taken_date, hub_photos_service.PHOTOS_DIR / name)

    def change(state: Dict[str, Any]) -> None:
        entry = state["meta"].setdefault(name, {})
        if taken and not entry.get("taken"):
            entry["taken"] = taken
        if parsed is not None:
            if not _hand_tagged(entry):
                entry["tags"] = parsed["tags"]
                entry["tags_auto"] = True
            if not clean_caption(entry.get("caption")) and parsed["caption"]:
                entry["caption"] = parsed["caption"]
        entry["tagged_at"] = _now_iso()

    if not _in_album(name):  # deleted or rotated while the model looked
        return False
    await _mutate(change)
    return True


async def _run_tagging(names: List[str]) -> None:
    failures = 0
    for name in names:
        if not tagging_enabled():
            return
        try:
            ok = await tag_photo(name)
        except _stop_errors() as exc:
            logger.info("photo tagging stopped for now: %s", type(exc).__name__)
            return
        except Exception:  # noqa: BLE001
            logger.warning("photo tagging crashed on %s", name, exc_info=True)
            ok = False
        if ok or not _in_album(name):
            failures = 0
            continue
        failures += 1
        if failures >= MAX_CONSECUTIVE_FAILURES:
            logger.warning("photo tagging gave up after %d failures in a row", failures)
            return


async def start_tagging() -> Dict[str, Any]:
    """Start one background pass over the photos nobody has looked at."""
    global _tagging_task

    listing = _on_disk()
    state = await _load_state()
    todo = _untagged(album_order(listing["photos"], state), state)
    if not tagging_enabled() or tagging_running() or not todo:
        return {"started": False, "untagged": len(todo)}
    _tagging_task = asyncio.create_task(_run_tagging(todo[:MAX_TAGGING_RUN]))
    return {"started": True, "untagged": len(todo)}


async def _tag_quietly(name: str) -> None:
    try:
        await tag_photo(name)
    except Exception as exc:  # noqa: BLE001 — fire-and-forget
        logger.info("photo tagging skipped for %s: %s", name, type(exc).__name__)


def schedule_tagging(name: str) -> bool:
    """Tag one freshly uploaded photo in the background. False (and no
    task, no model) when tagging is off."""
    if not tagging_enabled():
        return False
    try:
        task = asyncio.create_task(_tag_quietly(name))
    except RuntimeError:  # no running loop
        return False
    _one_off_tasks.add(task)
    task.add_done_callback(_one_off_tasks.discard)
    return True
