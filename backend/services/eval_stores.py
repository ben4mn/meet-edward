"""Fixture stores for the evals: no eval turn reads the owner's real
messages, address book, mail or calendar, or is judged against them.

What this gives the three evals (``scripts/judgement_eval.py``,
``ping_eval.py``, ``notice_eval.py``), per case:

* :func:`build` — a Messages ``chat.db`` holding only the case's lines, on
  the case's clock (tests' ``FakeChatDB`` schema, the one the readers are
  pinned against), an AddressBook store with the case's people, an empty
  Mail Envelope Index, and nothing where Calendar, Reminders and EventKit
  would be;
* :func:`point` — every reader at those stores (``listener_imessage.
  CHAT_DB_PATH``, ``EDWARD_CHAT_DB``, ``EDWARD_ADDRESSBOOK_DIR``, Mail's two
  ``MAIL_DB_PATH``, ``EDWARD_CALENDAR_DB``, ``EDWARD_REMINDERS_DIR``,
  ``EDWARD_EVENTKIT``), undone after the case;
* :func:`fixture_calendar` — ``calendar_service.read_between`` (under every
  calendar reader) serves the case's events, never the owner's day;
* :func:`refuse_real_stores` — the backstop, a process audit hook: once an
  eval arms it, opening anything under the owner's Messages, Mail, AddressBook,
  Calendar or Reminders stores raises ``PermissionError`` and is
  recorded (:func:`refused`). It sees ``open`` and ``sqlite3.connect`` in
  this process, not a subprocess (a shell's ``sqlite3``): the judgement
  check runs ``bash`` dry; the ping and notice checks do not.

Eval-only code. It imports the tests' fixture builders on purpose: the
store an eval reads is the store the readers' own tests pin.
"""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple
from services.owner import owner_name

# ------------------------------------------------------------- the lines --


@dataclass(frozen=True)
class Line:
    """One message of a case, as chat.db would hold it. ``sender`` is a
    handle (a phone or an email); ``at`` is aware."""
    chat: str
    text: str
    at: datetime
    sender: Optional[str] = None
    from_me: bool = False
    chat_name: Optional[str] = None
    group: Optional[bool] = None


@dataclass
class Stores:
    root: Path
    chat_db: Path
    addressbook_dir: Path
    mail_index: Path
    calendar_db: Path
    reminders_dir: Path
    eventkit: Path
    chats: Dict[str, Dict[str, Any]] = field(default_factory=dict)


_HANDLE = re.compile(r"^\+?\d[\d\s().-]{6,}$|^[^@\s]+@[^@\s]+$")


def looks_like_handle(value: Any) -> bool:
    return bool(_HANDLE.match(str(value or "").strip()))


def looks_like_chat_id(value: Any) -> bool:
    """``chat-trivia``, ``chat777…``, ``iMessage;+;chat…``: a chat, not a person."""
    v = str(value or "").strip().lower()
    return v.startswith("chat") or ";" in v


class Handles:
    """Stable synthetic handles for a case's people: a name that is not a
    handle gets ``+1201555 02NN`` (the 555-01xx block is the fixtures'
    own), the same name always the same number. ``known`` maps names to
    the handles the case already gives them."""

    def __init__(self, known: Optional[Mapping[str, str]] = None, start: int = 200):
        self._by_name: Dict[str, str] = {}
        self._names: Dict[str, str] = {}
        self._next = start
        for name, handle in (known or {}).items():
            self._by_name[name.casefold()] = handle
            self._names[name.casefold()] = name

    def of(self, who: Optional[str]) -> Optional[str]:
        w = str(who or "").strip()
        if not w:
            return None
        if looks_like_handle(w):
            return w
        key = w.casefold()
        if key not in self._by_name:
            self._by_name[key] = f"+1201555{self._next:04d}"
            self._names[key] = w
            self._next += 1
        return self._by_name[key]

    def people(self) -> Dict[str, List[str]]:
        """Name → handles for the address book: one person per handle, under
        the fullest name the case uses for them."""
        by_handle: Dict[str, str] = {}
        for key, handle in self._by_name.items():
            name = self._names[key]
            if len(name) > len(by_handle.get(handle, "")):
                by_handle[handle] = name
        return {name: [handle] for handle, name in by_handle.items()}


def _aware(at: Any) -> datetime:
    if isinstance(at, str):
        at = datetime.fromisoformat(at)
    if not isinstance(at, datetime):
        raise TypeError(f"a line's time must be a datetime, not {type(at).__name__}")
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


# ------------------------------------------------------------- building --

_ADDRESSBOOK_SCHEMA = """
CREATE TABLE ZABCDRECORD (Z_PK INTEGER PRIMARY KEY, ZFIRSTNAME VARCHAR, ZMIDDLENAME VARCHAR, ZLASTNAME VARCHAR,
                          ZNICKNAME VARCHAR, ZORGANIZATION VARCHAR);
CREATE TABLE ZABCDPHONENUMBER (Z_PK INTEGER PRIMARY KEY, ZOWNER INTEGER, ZFULLNUMBER VARCHAR, ZLASTFOURDIGITS VARCHAR);
CREATE TABLE ZABCDEMAILADDRESS (Z_PK INTEGER PRIMARY KEY, ZOWNER INTEGER, ZADDRESS VARCHAR);
"""


def build_addressbook(directory: Path, people: Mapping[str, Sequence[str]]) -> Path:
    """An AddressBook store with ``people`` (name → handles). Always made,
    even empty: with a readable store the lookups never fall back to
    AppleScript and Contacts.app."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "AddressBook-v22.abcddb"
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(_ADDRESSBOOK_SCHEMA)
        for pk, (name, handles) in enumerate(sorted(people.items()), start=1):
            first, _, last = str(name).strip().partition(" ")
            conn.execute("INSERT INTO ZABCDRECORD (Z_PK, ZFIRSTNAME, ZLASTNAME) VALUES (?, ?, ?)",
                         (pk, first, last or None))
            for h in handles:
                if "@" in h:
                    conn.execute("INSERT INTO ZABCDEMAILADDRESS (ZOWNER, ZADDRESS) VALUES (?, ?)", (pk, h))
                else:
                    conn.execute("INSERT INTO ZABCDPHONENUMBER (ZOWNER, ZFULLNUMBER, ZLASTFOURDIGITS) "
                                 "VALUES (?, ?, ?)", (pk, h, h[-4:]))
        conn.commit()
    finally:
        conn.close()
    return path


def build(root: Path, lines: Iterable[Line], people: Optional[Mapping[str, Sequence[str]]] = None) -> Stores:
    """The case's stores under ``root`` (made fresh): chat.db with ``lines``
    in time order, the address book with ``people``, an empty Mail index,
    and nothing at the calendar, reminders and EventKit paths."""
    from tests.fixtures.fake_chatdb import FakeChatDB
    from tests.fixtures.fake_mail import FakeMailStore

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "Messages").mkdir(exist_ok=True)
    chat_db = FakeChatDB(root / "Messages" / "chat.db")
    ordered = sorted(lines, key=lambda ln: _aware(ln.at))
    by_chat: Dict[str, List[Line]] = {}
    for ln in ordered:
        by_chat.setdefault(ln.chat, []).append(ln)
    chats: Dict[str, Dict[str, Any]] = {}
    for chat, chat_lines in by_chat.items():
        group = _group_of(chat, chat_lines)
        members = sorted({ln.sender for ln in chat_lines if ln.sender and not ln.from_me})
        name = next((ln.chat_name for ln in chat_lines if ln.chat_name), None)
        chat_db.add_chat(chat, display_name=name if group else None, is_group=group, participants=members)
        chats[chat] = {"group": group, "name": name, "members": members}
    for ln in ordered:
        chat_db.add_message(ln.chat, ln.text, is_from_me=ln.from_me, sender=None if ln.from_me else ln.sender,
                            date=_aware(ln.at))
    book = root / "AddressBook"
    build_addressbook(book, {k: list(v) for k, v in (people or {}).items()})
    mail = FakeMailStore(root)
    reminders = root / "Reminders"
    reminders.mkdir(exist_ok=True)
    return Stores(root=root, chat_db=chat_db.path, addressbook_dir=book, mail_index=mail.index,
                  calendar_db=root / "Calendar" / "Calendar.sqlitedb", reminders_dir=reminders,
                  eventkit=root / "no-eventkit" / "edward-eventkit", chats=chats)


def _group_of(chat: str, lines: Sequence[Line]) -> bool:
    """A group when a line says so, or when more than one person writes in it."""
    explicit = [ln.group for ln in lines if ln.group is not None]
    if explicit:
        return bool(explicit[0])
    senders = {ln.sender for ln in lines if not ln.from_me and ln.sender}
    return len(senders) > 1


# ------------------------------------------------------------- pointing --

_ENV = ("EDWARD_CHAT_DB", "EDWARD_ADDRESSBOOK_DIR", "EDWARD_CALENDAR_DB", "EDWARD_REMINDERS_DIR", "EDWARD_EVENTKIT")


def point(stores: Stores, *, environ: Optional[Dict[str, str]] = None) -> Callable[[], None]:
    """Every reader at ``stores``; returns the undo. Clears the listener's
    name cache both ways (a name from one case never labels the next)."""
    from services import email_management_service
    from services.heartbeat import listener_email, listener_imessage

    env = os.environ if environ is None else environ
    saved_env = {k: env.get(k) for k in _ENV}
    saved_attrs: List[Tuple[Any, str, Any]] = [
        (listener_imessage, "CHAT_DB_PATH", listener_imessage.CHAT_DB_PATH),
        (email_management_service, "MAIL_DB_PATH", email_management_service.MAIL_DB_PATH),
        (listener_email, "MAIL_DB_PATH", listener_email.MAIL_DB_PATH),
    ]
    env["EDWARD_CHAT_DB"] = str(stores.chat_db)
    env["EDWARD_ADDRESSBOOK_DIR"] = str(stores.addressbook_dir)
    env["EDWARD_CALENDAR_DB"] = str(stores.calendar_db)
    env["EDWARD_REMINDERS_DIR"] = str(stores.reminders_dir)
    env["EDWARD_EVENTKIT"] = str(stores.eventkit)
    listener_imessage.CHAT_DB_PATH = str(stores.chat_db)
    email_management_service.MAIL_DB_PATH = str(stores.mail_index)
    listener_email.MAIL_DB_PATH = str(stores.mail_index)
    _reset_caches()

    def undo() -> None:
        for obj, name, value in reversed(saved_attrs):
            setattr(obj, name, value)
        for k, v in saved_env.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        _reset_caches()

    return undo


def _reset_caches() -> None:
    try:
        from services.heartbeat import listener_imessage

        listener_imessage._contact_name_cache.clear()
    except Exception:  # noqa: BLE001
        pass
    try:
        from services import mail_service

        mail_service.reset_for_tests()
    except Exception:  # noqa: BLE001
        pass


@contextlib.contextmanager
def pointed(root: Path, lines: Iterable[Line], people: Optional[Mapping[str, Sequence[str]]] = None
            ) -> Iterator[Stores]:
    """:func:`build` then :func:`point`, undone on the way out."""
    stores = build(root, lines, people)
    undo = point(stores)
    try:
        yield stores
    finally:
        undo()


@contextlib.contextmanager
def guarded_run() -> Iterator[None]:
    """For a whole eval run, from the script's ``run()``: arm
    :func:`refuse_real_stores`, print :func:`report_line` at the end. It
    imports nothing of Edward's — pointing the stores imports the readers,
    and they import ``services.database``, whose engine binds to whatever
    ``DATABASE_URL`` says at that moment (pointed here, before the script
    has set the test URL, a run would write its turns to production). Point them with :func:`run_stores` inside ``main``."""
    refuse_real_stores()
    try:
        yield
    finally:
        print(report_line(), flush=True)


def _safe_url(url: str) -> str:
    """``url`` without its password."""
    return re.sub(r"//([^:/@]+):[^@]*@", r"//\1:***@", url)


def require_test_engine(expected: Optional[str] = None, *, who: str = "eval") -> str:
    """Every eval's first act in ``main``, once it has set ``DATABASE_URL``:
    exit unless the engine ``services.database`` built — the module's URL
    and the engine's own — is a ``*_test`` database on the test cluster
    (:5433), and, given ``expected``, that very database. An import of
    ``services.database`` before the script set the test URL binds the
    engine to production however the environment reads afterwards. Raises
    ``SystemExit`` before any model call, lock or write; returns the URL."""
    from services import database
    from services.sandbox_env import TEST_PG_PORT, _db_name, db_port

    bound = {"DATABASE_URL": str(database.DATABASE_URL)}
    try:
        bound["engine"] = database.engine.url.render_as_string(hide_password=False)
    except Exception:  # noqa: BLE001 — the module URL is still checked
        pass
    for label, url in bound.items():
        if not _db_name(url).endswith("_test") or db_port(url) != TEST_PG_PORT:
            raise SystemExit(
                f"{who}: refusing to run — the database engine ({label}) is bound to {_safe_url(url)}, "
                f"not a *_test database on :{TEST_PG_PORT}. services.database was imported before the "
                "test URL was set; nothing was written.")
    if expected is not None:
        for label, url in bound.items():
            if _db_name(url) != _db_name(expected) or db_port(url) != db_port(expected):
                raise SystemExit(
                    f"{who}: refusing to run — the database engine ({label}) is bound to {_safe_url(url)}, "
                    f"but this run expected {_safe_url(expected)} on :{TEST_PG_PORT}; nothing was written.")
    return bound["DATABASE_URL"]


# Kept by ``fresh_database``: LangGraph's own migration ledger (emptied, the
# next ``initialize_graph`` replays every migration over live tables).
FRESH_KEEP = frozenset({"checkpoint_migrations", "alembic_version"})


async def fresh_database(expected: Optional[str] = None, *, who: str = "eval") -> str:
    """Empty every table of this run's own test database: what an
    earlier run's wakes wrote — documents, notes, ``Edward: playbook`` edits,
    memories, threads — would colour the next run (its documents read as
    "already handled"). The
    engine guard comes first and is the same as every eval's:
    ``require_test_engine`` exits unless the engine is a ``*_test`` database
    on :5433 (and ``expected``, given). The caller seeds after (skills,
    fixtures). Returns the line the run prints."""
    from sqlalchemy import text

    from services import database
    from services.sandbox_env import _db_name

    url = require_test_engine(expected, who=who)
    async with database.engine.begin() as conn:
        await conn.execute(text("SET LOCAL lock_timeout = '30s'"))
        names = (await conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"))).scalars().all()
        tables = sorted(t for t in names if t not in FRESH_KEEP)
        if tables:
            await conn.execute(text(
                "TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))
    return (f"(fresh database: {_db_name(url)} — {len(tables)} tables emptied; "
            "nothing an earlier run wrote carries over)")


def _assert_test_engine() -> None:
    require_test_engine(who="eval stores")


@contextlib.contextmanager
def run_stores(prefix: str) -> Iterator[Stores]:
    """Inside ``main``, once ``DATABASE_URL`` is the test database: point every
    reader at empty fixture stores for the run, so what runs between cases
    (enabling the skills, building the registry) never reaches for the owner's. Each case points its own stores inside this. Refuses
    when the engine is not on a test database."""
    import tempfile

    _assert_test_engine()
    with tempfile.TemporaryDirectory(prefix=f"{prefix}-stores-") as td:
        with pointed(Path(td) / "run", []) as stores:
            yield stores


@contextlib.contextmanager
def fixture_calendar(events: Sequence[Any]) -> Iterator[None]:
    """``calendar_service.read_between`` serves ``events`` (``CalEvent``s),
    never the owner's calendar database; put back after."""
    from services import calendar_service

    evs = list(events)

    async def read_between(start: datetime, end: datetime, query: Optional[str] = None):
        got = [e for e in evs if e.start < end and e.end > start
               and (not query or str(query).lower() in e.title.lower())]
        return got, False

    real = calendar_service.read_between
    calendar_service.read_between = read_between
    try:
        yield
    finally:
        calendar_service.read_between = real


# ------------------------------------------------- the real-store guard --

REAL_STORE_DIRS = (
    "Library/Messages",
    "Library/Mail",
    "Library/Application Support/AddressBook",
    "Library/Calendars",
    "Library/Group Containers/group.com.apple.calendar",
    "Library/Group Containers/group.com.apple.reminders",
)

_ARMED = False
_PREFIXES: Tuple[str, ...] = ()
_REFUSED: List[str] = []
_HOOKED = False


def real_store_prefixes(home: Optional[Path] = None) -> Tuple[str, ...]:
    """The owner's stores under ``home`` (default: this user's), each as given and
    as resolved (a big directory may be a link to another volume)."""
    base = Path(home) if home is not None else Path(os.path.expanduser("~"))
    out: List[str] = []
    for rel in REAL_STORE_DIRS:
        p = str(base / rel)
        for candidate in (p, os.path.realpath(p)):
            c = candidate.rstrip("/") + "/"
            if c not in out:
                out.append(c)
    return tuple(out)


def _path_of(value: Any) -> Optional[str]:
    if isinstance(value, int):
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("file:"):
        value = value[5:].split("?", 1)[0]
    if value.startswith("//"):
        value = value[2:]
    return os.path.abspath(os.path.expanduser(value))


def _hook(event: str, args: Tuple[Any, ...]) -> None:
    if not _ARMED or event not in ("open", "sqlite3.connect") or not args:
        return
    path = _path_of(args[0])
    if path is None:
        return
    probe = path.rstrip("/") + "/"
    for prefix in _PREFIXES:
        if probe.startswith(prefix):
            _REFUSED.append(path)
            print(f"[eval] refused to open {owner_name()}'s real store: {path}", file=sys.stderr, flush=True)
            raise PermissionError(f"an eval never opens {owner_name()}'s real stores: {path}")


def refuse_real_stores(*, home: Optional[Path] = None) -> None:
    """Arm the guard (installing the audit hook once per process)."""
    global _ARMED, _PREFIXES, _HOOKED
    _PREFIXES = real_store_prefixes(home)
    if not _HOOKED:
        sys.addaudithook(_hook)
        _HOOKED = True
    _ARMED = True


def disarm() -> None:
    """Tests only: an audit hook cannot be removed, only stood down."""
    global _ARMED
    _ARMED = False
    _REFUSED.clear()


def refused() -> List[str]:
    """Every real-store open the guard refused in this process."""
    return list(_REFUSED)


def report_line() -> str:
    """One line for an eval's report."""
    got = refused()
    if not got:
        return f"({owner_name()}'s real stores: never opened)"
    return f"({owner_name()}'s real stores: {len(got)} open(s) refused — {sorted(set(got))[:5]})"
