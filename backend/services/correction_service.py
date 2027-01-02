"""A correction retires what it corrects.

A correction ("+12065550190 belongs to Ian Cho, not Hal Ortiz") stored beside
the rows it corrects leaves both versions to be retrieved, so Edward would keep
naming the wrong person.

Code only, and conservative. ``parse_correction`` reads an explicit
correction of who a phone number or an email belongs to ("<handle> belongs
to A, not B", "A's number is <handle> (not B's)", "Corrected: <handle> is
A, not B"). ``corrected_rows`` picks the older live rows that pair the same
handle with the wrong name's first name as its label (``names_handle_as``) and do not
name the right person —
never a ``heard`` row (what the owner said), never a ``owner_confirmed`` pin, never
another correction. ``retire_corrected`` stamps them ``valid_until`` (one
stamp per correction, so ``run_memory_decay.py --revert-stamp`` undoes it)
and notes ``superseded_by`` in their ``source_ref``. ``store_memory`` calls
it for every new row that parses as a correction.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional
from services.owner import owner_name

_NAME = r"[A-Z][A-Za-z'’.-]+(?: [A-Z][A-Za-z'’.-]+){0,2}"
_PHONE = r"\+?1?[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}"
_EMAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
_HANDLE = rf"(?:{_EMAIL}|{_PHONE})"
_POSS = r"(?:['’]s)?"
_CORRECTION_RES = (
    # "+1206… belongs to Ian Cho (ian@…), not Hal Ortiz"; "… is Dana Ruiz, not Ana Ruiz"
    re.compile(rf"(?P<handle>{_HANDLE}) (?:belongs to|is(?: actually)?) (?P<right>{_NAME}){_POSS}"
               rf"(?: (?:phone|number|email|cell|mobile)\w*)?(?: \([^)]*\))?,? (?:and )?\(?not (?P<wrong>{_NAME})"),
    # "Theo's phone number is +1206… (not Nico Fern's)"
    re.compile(rf"(?P<right>{_NAME})['’]s (?:\w+ )?(?:number|email(?: address)?) is (?P<handle>{_HANDLE}),? "
               rf"\(?not (?P<wrong>{_NAME})"),
)
_CORRECTED_PREFIX = re.compile(r"^\s*(?:corrected|correction)\s*:\s*", re.I)
# Words the name pattern may swallow at a sentence start.
_NOT_A_NAME = frozenset({"The", "A", "An", "This", "That", "Corrected", "Correction", f"{owner_name()}"})
CORRECTION_BY = "correction"


@dataclass(frozen=True)
class Correction:
    handle: str   # a phone's last 10 digits, or a lower-cased email
    right: str
    wrong: str


def normalize_handle(raw: str) -> str:
    raw = (raw or "").strip()
    if "@" in raw:
        return raw.lower()
    digits = re.sub(r"\D", "", raw)
    return digits[-10:]


def _clean_name(name: str) -> str:
    words = [w for w in (name or "").strip(" .,'’").split() if w]
    while words and words[0] in _NOT_A_NAME:
        words = words[1:]
    return " ".join(words).removesuffix("'s").removesuffix("’s")


def parse_correction(content: Optional[str]) -> Optional[Correction]:
    """The correction the text states explicitly, or None. Pure."""
    text = " ".join((content or "").split())
    if not text or " not " not in f" {text} ".replace("(not ", " not "):
        return None
    text = _CORRECTED_PREFIX.sub("", text)
    for rx in _CORRECTION_RES:
        m = rx.search(text)
        if m is None:
            continue
        right, wrong = _clean_name(m.group("right")), _clean_name(m.group("wrong"))
        handle = normalize_handle(m.group("handle"))
        if right and wrong and handle and right.split()[0] != wrong.split()[0]:
            return Correction(handle=handle, right=right, wrong=wrong)
    return None


def _ref(memory: Any) -> Dict[str, Any]:
    raw = getattr(memory, "source_ref", None)
    if isinstance(raw, dict):
        return dict(raw)
    try:
        ref = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return ref if isinstance(ref, dict) else {}


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _word(name: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(name)}\b", text or ""))


# How close before a handle the wrong name must stand to be its label
# ("Hal Ortiz (+1206…", "Hal is +1206…"). A name a sentence before the
# number ("Hal's House", an app) is not its label.
LABEL_WINDOW_CHARS = 40


def names_handle_as(text: str, handle: str, name: str) -> bool:
    """Whether ``name`` labels ``handle`` in the text: the name within
    ``LABEL_WINDOW_CHARS`` before one of its occurrences. Pure."""
    text = text or ""
    pattern = _EMAIL if "@" in handle else _PHONE
    for m in re.finditer(pattern, text):
        if normalize_handle(m.group(0)) != handle:
            continue
        if _word(name, text[max(0, m.start() - LABEL_WINDOW_CHARS):m.start()]):
            return True
    return False


def corrected_rows(correction: Correction, correcting: Any, rows: Iterable[Any]) -> List[Any]:
    """The live rows ``correction`` (stated by the row ``correcting``)
    proves wrong: older, not the owner's word or pin, not a correction
    themselves, naming the handle with the wrong first name and not the
    right one. Pure."""
    from services.memory_decay_service import OWNER_CONFIRMED_KIND

    wrong_first = correction.wrong.split()[0]
    right_first = correction.right.split()[0]
    before = _naive(getattr(correcting, "created_at", None))
    out = []
    for r in rows:
        if str(getattr(r, "id", "")) == str(getattr(correcting, "id", "")):
            continue
        if getattr(r, "valid_until", None) is not None:
            continue
        if (getattr(r, "origin", None) or "heard") == "heard":
            continue
        if _ref(r).get("kind") == OWNER_CONFIRMED_KIND:
            continue
        created = _naive(getattr(r, "created_at", None))
        if before is not None and created is not None and created > before:
            continue
        text = getattr(r, "content", None) or ""
        if not names_handle_as(text, correction.handle, wrong_first) or _word(right_first, text):
            continue
        if parse_correction(text) is not None:
            continue
        out.append(r)
    return out


async def retire_corrected(memory_id: str, *, dry_run: bool = False,
                           now: Optional[datetime] = None) -> Dict[str, Any]:
    """Retire what the stored row ``memory_id`` corrects. Never raises into
    a caller that stores memories: a failure is a log line and nothing
    written. Returns ``{"candidates": [ids], "retired", "stamp"}``."""
    from sqlalchemy import select

    from services.database import MemoryModel, async_session

    out: Dict[str, Any] = {"candidates": [], "retired": 0, "stamp": None, "dry_run": dry_run}
    async with async_session() as session:
        correcting = await session.get(MemoryModel, memory_id)
        correction = parse_correction(getattr(correcting, "content", None)) if correcting else None
        if correction is None:
            return out
        like = correction.wrong.split()[0]
        rows = (await session.execute(
            select(MemoryModel).where(MemoryModel.valid_until.is_(None),
                                      MemoryModel.content.ilike(f"%{like}%")))).scalars().all()
        doomed = corrected_rows(correction, correcting, rows)
        out["candidates"] = [r.id for r in doomed]
        if dry_run or not doomed:
            return out
        stamp = _naive(now) or datetime.utcnow()
        for r in doomed:
            ref = _ref(r)
            ref["superseded_by"] = {"id": correcting.id, "stamp": stamp.isoformat(), "by": CORRECTION_BY,
                                    "handle": correction.handle, "right": correction.right,
                                    "wrong": correction.wrong}
            r.source_ref = json.dumps(ref)
            r.valid_until = stamp
        await session.commit()
        out.update(retired=len(doomed), stamp=stamp.isoformat())
    print(f"[correction] {memory_id} retired {len(doomed)} rows naming {correction.handle} as {correction.wrong}")
    return out
