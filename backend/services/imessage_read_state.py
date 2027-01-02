"""Read state, tapbacks and inline replies from the owner's chat.db — read-only.

Why (docs/architecture/noticing.md): a relay nobody wants
is a text the owner has already read, often within minutes. The noticer's context says "read after 3
min", the gate's settle hold lets that state land, and the outcome
classifier counts the owner's tapback or inline reply on Edward's own
message as acting on it.

chat.db is opened with ``mode=ro`` and ``PRAGMA query_only=ON`` — never
``immutable=1``, which cannot see rows still in the WAL. Every function is
sync (sqlite3), returns ``{}`` when the file or a column is missing, and
never raises; ``a…`` wrappers run them in a thread. ``EDWARD_CHAT_DB``
points it elsewhere (tests use a throwaway file, never the real one).
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import quote

logger = logging.getLogger(__name__)

CHAT_DB_ENV = "EDWARD_CHAT_DB"
APPLE_EPOCH_OFFSET = 978307200
MAX_IDS = 500


def chat_db_path() -> str:
    return os.getenv(CHAT_DB_ENV) or os.path.expanduser("~/Library/Messages/chat.db")


def connect(path: Optional[str] = None) -> sqlite3.Connection:
    """A read-only connection: ``mode=ro`` and ``query_only``. Raises when
    the file is missing (callers catch)."""
    p = path or chat_db_path()
    if not Path(p).exists():
        raise FileNotFoundError(p)
    conn = sqlite3.connect(f"file:{quote(p)}?mode=ro", uri=True, timeout=2.0)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    return conn


def apple_to_datetime(value: Any) -> Optional[datetime]:
    """chat.db's dates: nanoseconds since 2001 (seconds in old rows); 0 or
    NULL is "never"."""
    try:
        v = int(value or 0)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    seconds = v / 1e9 if v > 10**11 else float(v)
    return datetime.fromtimestamp(seconds + APPLE_EPOCH_OFFSET, tz=timezone.utc).replace(microsecond=0)


def _columns(conn: sqlite3.Connection) -> Set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(message)").fetchall()}


def _clean(values: Iterable[Any], kind: type) -> List[Any]:
    out: List[Any] = []
    for v in values or ():
        try:
            out.append(kind(v))
        except (TypeError, ValueError):
            continue
        if len(out) >= MAX_IDS:
            break
    return list(dict.fromkeys(out))


def read_state(rowids: Iterable[Any], *, path: Optional[str] = None) -> Dict[int, Dict[str, Any]]:
    """``{rowid: {"is_read", "read_at", "from_me"}}`` for the rows that exist."""
    ids = _clean(rowids, int)
    if not ids:
        return {}
    try:
        conn = connect(path)
    except Exception:  # noqa: BLE001
        return {}
    try:
        cols = _columns(conn)
        if not {"is_read", "date_read"} <= cols:
            return {}
        marks = ",".join("?" * len(ids))
        rows = conn.execute(f"SELECT ROWID AS rowid, is_read, date_read, is_from_me FROM message "
                            f"WHERE ROWID IN ({marks})", ids).fetchall()
        return {int(r["rowid"]): {"is_read": bool(r["is_read"]), "read_at": apple_to_datetime(r["date_read"]),
                                  "from_me": bool(r["is_from_me"])} for r in rows}
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat.db read state failed: %s", exc)
        return {}
    finally:
        conn.close()


NO_RECEIPT_AFTER = timedelta(minutes=2)
FAILED = "failed"


def arrival(row: Any, *, sent_at: Optional[datetime], is_group: bool = False,
            now: Optional[datetime] = None) -> Optional[Tuple[str, str]]:
    """``(state, words)`` for a line sent from the Mac, or None when chat.db
    does not say: did it reach them? ``row`` holds ``send_error``, ``is_sent``,
    ``is_delivered``, ``date_read`` and ``via_service``. Pure (a
    text to a landline-style number never arrived, the thread showed it like
    any other, and Edward told the owner they "never quoted")."""
    if row["send_error"]:
        return FAILED, f"NOT DELIVERED: Messages could not send it (error {row['send_error']})"
    if row["is_sent"] is None:
        return None
    late = sent_at is None or (now or datetime.now(timezone.utc)) - (
        sent_at if sent_at.tzinfo else sent_at.replace(tzinfo=timezone.utc)) >= NO_RECEIPT_AFTER
    if not row["is_sent"]:
        return ("unsent", "NOT SENT: it has not left this Mac") if late else None
    if is_group:
        return None     # a group's bubbles carry no receipt
    if read_at := apple_to_datetime(row["date_read"]):
        from services.timezone_utils import utc_to_local

        local = utc_to_local(read_at)
        return "read", f"read {local:%b} {local.day}, {local.strftime('%-I:%M %p').lower()}"
    if str(row["via_service"] or "").upper() in ("SMS", "RCS"):
        return "text", "sent as an ordinary text: no receipt exists"
    if row["is_delivered"] is None:
        return None
    if row["is_delivered"]:
        return "delivered", "delivered"
    return ("no_receipt", "sent, but never shown as delivered: they may not have it") if late else None


def arrival_notes(messages: Iterable[Dict[str, Any]]) -> Dict[Any, str]:
    """``{rowid: " [words]"}`` for the lines of a thread worth a mark: every
    one that failed, every one of Edward's that may not have arrived, and how
    the newest line from this side of each chat stands. Words that came back
    after it (an answer, or the owner's note to himself) are the receipt. Pure."""
    out: Dict[Any, str] = {}
    newest: Set[Any] = set()
    answered: Set[Any] = set()
    for m in sorted(messages, key=lambda m: m.get("rowid") or 0, reverse=True):
        chat = m.get("chat_identifier")
        if not m.get("is_from_me"):
            answered.add(chat)
            continue
        last = chat not in newest
        newest.add(chat)
        state, words = m.get("arrival") or (None, "")
        if state == FAILED or (state in ("unsent", "no_receipt") and m.get("by_edward")
                                  and not (state == "no_receipt" and chat in answered)) or (
                last and state in ("read", "delivered", "text")):
            out[m.get("rowid")] = f" [{words}]"
    return out


def arrivals(rowids: Iterable[Any], *, path: Optional[str] = None) -> Dict[int, Tuple[str, str]]:
    """``arrival`` for lines by their ROWID; the ones chat.db says nothing of are left out."""
    ids = _clean(rowids, int)
    if not ids:
        return {}
    try:
        conn = connect(path)
    except Exception:  # noqa: BLE001
        return {}
    try:
        if not {"error", "is_sent", "is_delivered", "date_read", "service", "date"} <= _columns(conn):
            return {}
        rows = conn.execute(
            "SELECT m.ROWID AS rowid, m.date, m.error AS send_error, m.is_sent, m.is_delivered, m.date_read, "
            "m.service AS via_service, (SELECT max(c.style) FROM chat_message_join j JOIN chat c ON c.ROWID = j.chat_id "
            f"WHERE j.message_id = m.ROWID) AS style FROM message m WHERE m.ROWID IN ({','.join('?' * len(ids))}) "
            "AND m.is_from_me = 1", ids).fetchall()
        found = {int(r["rowid"]): arrival(r, sent_at=apple_to_datetime(r["date"]), is_group=r["style"] == 43)
                 for r in rows}
        return {k: v for k, v in found.items() if v}
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat.db arrivals failed: %s", exc)
        return {}
    finally:
        conn.close()


def _target_guid(associated: Optional[str]) -> str:
    """``p:0/<guid>`` / ``bp:<guid>`` → ``<guid>``."""
    a = str(associated or "")
    if "/" in a:
        return a.split("/", 1)[1]
    if ":" in a:
        return a.split(":", 1)[1]
    return a


def reactions_to(guids: Iterable[Any], *, path: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Tapbacks (``associated_message_type`` 2000–2005; a removal is 3000+
    and is not one) on each message guid: ``{guid: [{"type", "from_me", "at"}]}``."""
    wanted = _clean(guids, str)
    if not wanted:
        return {}
    try:
        conn = connect(path)
    except Exception:  # noqa: BLE001
        return {}
    try:
        if not {"associated_message_guid", "associated_message_type"} <= _columns(conn):
            return {}
        likes = []
        params: List[str] = []
        for g in wanted:
            likes.append("associated_message_guid LIKE ?")
            params.append(f"%{g}")
        rows = conn.execute(
            "SELECT associated_message_guid AS target, associated_message_type AS t, is_from_me, date FROM message "
            f"WHERE associated_message_type BETWEEN 2000 AND 2005 AND ({' OR '.join(likes)})", params).fetchall()
        out: Dict[str, List[Dict[str, Any]]] = {}
        want = set(wanted)
        for r in rows:
            g = _target_guid(r["target"])
            if g in want:
                out.setdefault(g, []).append({"type": int(r["t"]), "from_me": bool(r["is_from_me"]),
                                              "at": apple_to_datetime(r["date"])})
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat.db reactions failed: %s", exc)
        return {}
    finally:
        conn.close()


def replies_to(guids: Iterable[Any], *, path: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Inline replies (``thread_originator_guid``) to each message guid:
    ``{guid: [{"rowid", "from_me", "at"}]}``."""
    wanted = _clean(guids, str)
    if not wanted:
        return {}
    try:
        conn = connect(path)
    except Exception:  # noqa: BLE001
        return {}
    try:
        if "thread_originator_guid" not in _columns(conn):
            return {}
        marks = ",".join("?" * len(wanted))
        rows = conn.execute(f"SELECT ROWID AS rowid, thread_originator_guid AS g, is_from_me, date FROM message "
                            f"WHERE thread_originator_guid IN ({marks}) ORDER BY ROWID", wanted).fetchall()
        out: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            out.setdefault(str(r["g"]), []).append({"rowid": int(r["rowid"]), "from_me": bool(r["is_from_me"]),
                                                    "at": apple_to_datetime(r["date"])})
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat.db replies failed: %s", exc)
        return {}
    finally:
        conn.close()


async def aread_state(rowids: Iterable[Any], *, path: Optional[str] = None) -> Dict[int, Dict[str, Any]]:
    return await asyncio.to_thread(read_state, list(rowids or ()), path=path)


async def areactions_to(guids: Iterable[Any], *, path: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    return await asyncio.to_thread(reactions_to, list(guids or ()), path=path)


async def areplies_to(guids: Iterable[Any], *, path: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    return await asyncio.to_thread(replies_to, list(guids or ()), path=path)
