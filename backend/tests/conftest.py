"""
Test fixtures for Edward backend.

Strategy:
- Most tests are unit tests that mock I/O (LLM calls, DB, chat.db).
- Integration tests marked with @pytest.mark.integration use a live test
  Postgres DB (edward_test on the test cluster, :5433 — see
  ``scripts/test-pg-cluster.sh``). Skipped automatically if the DB isn't
  reachable.
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

# The owner in tests is a fictional person. Set before any service imports:
# model-facing text renders the owner's name once, at import
# (services/owner.py).
os.environ["EDWARD_OWNER_NAME"] = "Ellis"
os.environ["EDWARD_OWNER_FULL_NAME"] = "Ellis Reed"
os.environ.pop("EDWARD_OWNER_ALIASES", None)
os.environ.pop("EDWARD_HOUSEHOLD", None)

# Make `services.*` imports resolve when running pytest from the backend dir.
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Route tests to a dedicated test DB. Tests that touch Postgres will skip if
# this URL can't be reached.
#
# NEVER trust an inherited DATABASE_URL: a run from the backend's own
# environment once emptied a live database through ``clean_db``. Only a URL
# whose database name ends in ``_test`` is ever used, and never one on the
# production cluster (:5432): edward_test has a cluster of its own on :5433
# (``scripts/test-pg-cluster.sh``). A test database named on :5432 is refused
# rather than redirected, so the run fails loudly.
from services.sandbox_env import (  # noqa: E402
    is_test_db_url,
    refuse_production_cluster,
    safe_test_database_url,
)

for _var in ("DATABASE_URL", "TEST_DATABASE_URL"):
    _inherited = os.environ.get(_var) or ""
    if _inherited.rsplit("/", 1)[-1].split("?", 1)[0].endswith("_test"):
        refuse_production_cluster(_inherited)

TEST_DATABASE_URL = safe_test_database_url(os.environ.get("DATABASE_URL"))
refuse_production_cluster(TEST_DATABASE_URL)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["TEST_DATABASE_URL"] = TEST_DATABASE_URL

# The live model keys are blanked so ``load_dotenv`` cannot bring them in (the
# hosts are refused at the transport regardless).
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["OPENROUTER_API_KEY"] = ""
# Nor is the Gmail OAuth client file ever read.
os.environ["GMAIL_CLIENT_SECRETS_FILE"] = ""
# No test rings a phone: blank means unset to ``push_apns.config``. A test
# that wants APNs sets its own throwaway key and fakes ``push_apns._post``
# (``_never_reach_apple`` below refuses the real one).
for _var in ("APNS_TEAM_ID", "APNS_KEY_ID", "APNS_P8_PATH", "APNS_TOPIC", "APNS_ENV"):
    os.environ[_var] = ""

# Edward's home and the backend's computer dir: no test writes into the live
# ~/edward-home or ~/.edward-computer. A test that needs its own sets these
# again with monkeypatch.
_edward_test_home = tempfile.mkdtemp(prefix="edward-test-home-")
os.environ["EDWARD_HOME"] = os.path.join(_edward_test_home, "edward-home")
os.environ["EDWARD_COMPUTER_DIR"] = os.path.join(_edward_test_home, "computer")
# Settings' switches write .env: here one of the suite's own (services/switches_service.py).
os.environ["EDWARD_ENV_FILE"] = os.path.join(_edward_test_home, "dotenv")
os.environ["CODEX_AUTH_PATH"] = os.path.join(_edward_test_home, "codex-auth.json")  # ``secret_scan`` reads it
os.environ["EDWARD_HUB_PI"] = "off"  # no test reaches the kitchen screen's Pi
# No test starts the real `claude`, or reads its transcripts.
os.environ["AGENTS_CLAUDE_BIN"] = os.path.join(_edward_test_home, "no-claude-in-tests")
os.environ["AGENTS_CLAUDE_HOME"] = os.path.join(_edward_test_home, "no-claude-in-tests")
# The real embedding model (EDWARD_FAKE_EMBEDDINGS=0) loads from the local
# Hugging Face cache only: the network guard below refuses huggingface.co.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


async def _engine_reachable(url: str) -> bool:
    try:
        from sqlalchemy.ext.asyncio import create_async_engine
        from sqlalchemy import text

        eng = create_async_engine(url, pool_pre_ping=True)
        try:
            async with eng.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await eng.dispose()
        return True
    except Exception:
        return False


@pytest_asyncio.fixture
async def db_available() -> bool:
    """True if the test Postgres DB is reachable. Used to skip integration tests."""
    return await _engine_reachable(TEST_DATABASE_URL)


@pytest_asyncio.fixture
async def clean_db(db_available):
    """Empty all tables before each integration test. Skips if DB unavailable.

    The schema is built once per session; each test gets empty tables.
    The app-wide engine is disposed after the test so asyncpg doesn't hold
    connections across the pytest-asyncio per-test event loop boundary.
    """
    if not db_available:
        pytest.skip("Test database not reachable")

    from services import database
    from sqlalchemy import text

    # Belt and braces: whatever the engine was built from, refuse to
    # truncate anything that is not a test database.
    if not is_test_db_url(str(database.DATABASE_URL)):
        raise RuntimeError(
            f"clean_db refuses to truncate a non-test database: {database.DATABASE_URL}"
        )

    # A test that ran its own loop (asyncio.run, a sync helper) can leave
    # pooled connections bound to that closed loop; the next clean_db then
    # fails at setup with "attached to a different loop". Drop the pool
    # without closing those connections on this loop.
    await database.engine.dispose(close=False)

    # Build the schema once per session (it is idempotent but slow: ~150
    # CREATE/ALTER IF NOT EXISTS per call). A test that drops one of the app's
    # tables gets it back through the retry below.
    global INIT_DB_RUNS
    if INIT_DB_RUNS == 0:
        await database.init_db()
        INIT_DB_RUNS += 1

    try:
        await _truncate_all(database, text)
    except CleanDbBlocked:
        raise
    except Exception:
        await database.engine.dispose(close=False)
        await database.init_db()
        INIT_DB_RUNS += 1
        await _truncate_all(database, text)
    yield
    # The test's leftover background tasks first: one that still holds a
    # session keeps its connection idle in a transaction, and the next
    # TRUNCATE would wait on its lock.
    await _settle_tasks()
    # Dispose the engine so asyncpg releases connections before the per-test
    # event loop closes (avoids "Event loop is closed" during teardown).
    await database.engine.dispose()


INIT_DB_RUNS = 0


class CleanDbBlocked(RuntimeError):
    """clean_db's TRUNCATE could not get its locks, twice."""


# How long clean_db's TRUNCATE waits for a table lock, and for the statement
# at all, before it says who is in the way. Two tries stay well
# inside the 120 s per-test timeout, which ends the whole run.
CLEAN_DB_LOCK_TIMEOUT_S = 20.0
CLEAN_DB_STATEMENT_TIMEOUT_S = 50.0


def _loud(message: str) -> None:
    """To the terminal even under capture (``sys.__stderr__``) and to the
    test's own stderr."""
    for stream in {id(sys.stderr): sys.stderr, id(sys.__stderr__): sys.__stderr__}.values():
        try:
            print(message, file=stream, flush=True)
        except Exception:  # noqa: BLE001
            pass


async def _settle_tasks(timeout_s: float = 5.0) -> None:
    """Cancel every other task still on this loop and wait (bounded) for
    them to finish, so each closes its session on a live loop and hands its
    connection back before the pool is disposed. The loop's close would
    cancel them a moment later anyway, with nothing left to roll back on."""
    me = asyncio.current_task()
    pending = [t for t in asyncio.all_tasks() if t is not me and not t.done()]
    if not pending:
        return
    for t in pending:
        t.cancel()
    _done, still = await asyncio.wait(pending, timeout=timeout_s)
    if still:
        _loud(f"[clean_db] {len(still)} task(s) did not finish within {timeout_s:.0f} s of being cancelled: "
              f"{sorted(getattr(t.get_coro(), '__qualname__', repr(t)) for t in still)}")


def _lock_timed_out(exc: BaseException) -> bool:
    orig = getattr(exc, "orig", None) or exc
    state = getattr(orig, "sqlstate", None) or getattr(getattr(orig, "__cause__", None), "sqlstate", None)
    return state in ("55P03", "57014") or "lock timeout" in str(exc) or "statement timeout" in str(exc)


async def _lock_holders(database, text) -> list:
    """Every other session in this database that holds a lock."""
    async with database.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT DISTINCT a.pid, a.state, a.application_name, "
            "round(extract(epoch FROM now() - a.xact_start)) AS xact_s, left(a.query, 120) AS query "
            "FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
            "WHERE a.datname = current_database() AND a.pid <> pg_backend_pid()"))).mappings().all()
        await conn.rollback()
    return [dict(r) for r in rows]


async def _truncate_all(database, text) -> None:
    """Empty every table a test may have written, bounded and loud:
    the TRUNCATE waits ``CLEAN_DB_LOCK_TIMEOUT_S`` for a lock; on a
    timeout it names every session holding one in this database, terminates
    them (only ever in a ``*_test`` database — a lock there is a leaked
    connection of this run's, the wrapper's lock keeps other runs out) and
    tries once more. A second timeout fails the test at setup with the
    holders named, instead of the per-test timeout ending the run."""
    if not is_test_db_url(str(database.DATABASE_URL)):
        raise RuntimeError(f"clean_db refuses to truncate a non-test database: {database.DATABASE_URL}")
    holders: list = []
    for attempt in (1, 2):
        try:
            await _truncate_once(database, text)
            return
        except Exception as exc:  # noqa: BLE001
            if not _lock_timed_out(exc):
                raise
            holders = await _lock_holders(database, text)
            _loud(f"[clean_db] TRUNCATE waited {CLEAN_DB_LOCK_TIMEOUT_S:.0f} s for a lock (try {attempt}); "
                  f"sessions holding locks in this test database: {holders or 'none'}")
            if attempt == 2:
                break
            async with database.engine.connect() as conn:
                for h in holders:
                    await conn.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": int(h["pid"])})
                await conn.commit()
            if holders:
                _loud(f"[clean_db] terminated {[h['pid'] for h in holders]} and trying again")
    raise CleanDbBlocked(f"clean_db: TRUNCATE still blocked after terminating the lock holders: {holders}")


# Which of ``:tables``, and of the tables CASCADE reaches from them, were
# written since they were last emptied: the file holds a page (the first row
# adds one, committed or not) or the id sequence was used. A name that is not
# a table fails, as in the TRUNCATE: ``clean_db`` then rebuilds the schema.
_WRITTEN_TABLES_SQL = """
WITH RECURSIVE reach(oid) AS (
    SELECT trim(t)::regclass::oid FROM unnest(string_to_array(CAST(:tables AS text), ',')) AS t
    UNION
    SELECT fk.conrelid FROM pg_constraint fk JOIN reach ON fk.confrelid = reach.oid WHERE fk.contype = 'f'
)
SELECT oid::regclass::text FROM reach
WHERE pg_relation_size(oid) > 0 OR EXISTS (
    SELECT 1 FROM pg_depend d JOIN pg_sequence q ON q.seqrelid = d.objid
    WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass AND d.refobjid = reach.oid
      AND d.deptype IN ('a', 'i') AND pg_sequence_last_value(q.seqrelid) IS NOT NULL)
"""


async def _truncate_once(database, text) -> None:
    """Empty only the tables a test wrote: a TRUNCATE gives each table it
    names, and each of their indexes, a new file even when it was empty."""
    async with database.engine.begin() as conn:
        await conn.execute(text(f"SET LOCAL lock_timeout = '{int(CLEAN_DB_LOCK_TIMEOUT_S * 1000)}ms'"))
        await conn.execute(text(f"SET LOCAL statement_timeout = '{int(CLEAN_DB_STATEMENT_TIMEOUT_S * 1000)}ms'"))
        written = (await conn.execute(
            text(_WRITTEN_TABLES_SQL),
            {"tables": (
                "memories, heartbeat_events, heartbeat_config, "
                "memory_enrichments, memory_changes, self_observations, self_observation_hits, turn_log, "
                "user_signals, ledger_events, own_rule_versions, wake_records, stories, story_records, noticings, "
                "pursuits, calls, llm_calls, pending_approvals, wishlist_items, external_contacts, "
                "scheduled_events, contact_identity_aliases, "
                "imessage_outgoing_sends, imessage_chat_conversations, "
                "skills, skills_audit, chat_standdowns, push_subscriptions, documents, "
                "presence_beacons, widget_tokens, widget_state, widget_cards, interrupt_deliveries, "
                "hub_canvas, push_log, edward_notes, heartbeat_feedback, conversations, message_reactions, "
                "entities, entity_mentions, pings, media_items, commitments, "
                "live_activity_tokens, "
                "settings"
            )},
        )).scalars().all()
        if written:
            await conn.execute(text(f"TRUNCATE {', '.join(written)} RESTART IDENTITY CASCADE"))


class FakeBackgroundLLM:
    """Drop-in replacement for ``build_background_llm()`` output.

    Scripts a sequence of responses. Used to simulate a model returning
    various JSON shapes (clean array, dict-wrapped, preambled, malformed).
    """

    def __init__(self, scripted_responses):
        self._responses = list(scripted_responses)
        self.calls = []  # Record every ainvoke call for assertions

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if not self._responses:
            raise AssertionError("FakeBackgroundLLM exhausted — no more scripted responses")
        content = self._responses.pop(0)

        class _Response:
            def __init__(self, c):
                self.content = c

        return _Response(content)


@pytest.fixture(autouse=True)
def _guardrails_on_by_default(monkeypatch):
    """The public default (``services/guardrails.py``), said out loud so a
    developer's own ``.env`` never changes a run. A test of the free
    behaviour sets ``off`` itself (``test_guardrails_off.py``). Not a
    protection of the tests: every guard below holds whatever it says."""
    monkeypatch.setenv("EDWARD_GUARDRAILS", "on")
    monkeypatch.delenv("EDWARD_OWN_INITIATIVE", raising=False)
    yield


@pytest.fixture
def own_initiative(monkeypatch):
    """``EDWARD_OWN_INITIATIVE=free``: his own turns act like the owner's
    (``ask`` is the default)."""
    monkeypatch.setenv("EDWARD_OWN_INITIATIVE", "free")


@pytest.fixture(autouse=True)
def _no_look_before_a_speak_wake(monkeypatch):
    """The look before a speak wake is a model call of its own; its tests
    (``test_lighter_wakes.py``) turn it on."""
    monkeypatch.setenv("EDWARD_SPEAK_LOOK", "off")
    yield


@pytest.fixture(autouse=True)
def _no_shell_outlives_its_test():
    """Edward's persistent bash shells die with the test that started them.
    The test's event loop is gone by now, so the kill is a plain SIGKILL to
    each session's process group."""
    import sys

    yield
    shell = sys.modules.get("services.computer.shell")
    pool = getattr(shell, "_pool", None) if shell is not None else None
    sessions = getattr(pool, "_sessions", None)
    if not sessions:
        return
    import signal

    for session in list(sessions.values()):
        pgid = getattr(session, "pgid", None)
        if pgid and pgid != os.getpgrp():  # never the test process's own group
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
    sessions.clear()


@pytest.fixture(autouse=True)
def _clear_dream_cache():
    """Reset the DreamContext shared query cache before every test so
    messages reused across tests don't accidentally pick up each other's
    LLM stub output."""
    try:
        from services.recall_cache import context as _dream_ctx

        _dream_ctx._cache.clear()
        _dream_ctx._inflight.clear()
    except Exception:
        pass
    yield


@pytest.fixture
def fake_llm_factory(monkeypatch):
    """Patch ``build_background_llm`` to return a FakeBackgroundLLM.

    Usage:
        def test_foo(fake_llm_factory):
            llm = fake_llm_factory(['[{"content": "x", "memory_type": "fact"}]'])
            ...
    """
    instances = []

    def _factory(responses):
        fake = FakeBackgroundLLM(responses)
        instances.append(fake)

        def _build(*args, **kwargs):
            return fake

        monkeypatch.setattr("services.llm_utils.build_background_llm", _build)
        return fake

    return _factory


@pytest.fixture(autouse=True)
def _never_touch_chrome(monkeypatch):
    """screen_window_service drives the owner's real Chrome over
    AppleScript; no test may reach osascript."""
    try:
        from services import screen_window_service as sw
    except Exception:  # noqa: BLE001
        return

    async def fake_ensure(*, url=None):
        return {"ok": True, "opened": False, "faked": True}

    monkeypatch.setattr(sw, "ensure_screen_tab", fake_ensure)

    async def fake_recover(*, url=None):
        return {"action": "none", "reason": "tests never touch Chrome"}

    monkeypatch.setattr(sw, "recover_hands", fake_recover)
    monkeypatch.setattr(sw, "ensure_in_background", lambda *a, **k: None)
    _never_look_or_launch(monkeypatch)
    # The owner's calendar database is readable with Full Disk Access; no test
    # reads it (test_calendar_service points the reader at a fixture).
    monkeypatch.setenv("EDWARD_CALENDAR_SQLITE", "off")
    monkeypatch.setenv("EDWARD_REMINDERS_SQLITE", "off")
    monkeypatch.setenv("EDWARD_EVENTKIT", os.path.join(tempfile.gettempdir(), "edward-tests-no-eventkit"))
    _never_reach_eventkit(monkeypatch)


def _never_reach_eventkit(monkeypatch):
    """With the real helper built, the env var above is only the first
    guard: ``_run`` itself refuses unless the test patched it or
    ``subprocess.run``."""
    try:
        from services import eventkit_service as ek
    except Exception:  # noqa: BLE001
        return
    real = ek._run

    def _refuse_real_helper(command, payload=None, timeout_s=ek.RUN_TIMEOUT_S):
        if ek.available() and ek.subprocess.run is _REAL_SUBPROCESS_RUN:
            raise RuntimeError("tests never reach EventKit: patch eventkit_service._run")
        return real(command, payload, timeout_s=timeout_s)

    monkeypatch.setattr(ek, "_run", _refuse_real_helper)


def _never_look_or_launch(monkeypatch):
    """No test photographs the Mac's display or the owner's Chrome tab, and
    none launches the headless browser unless EDWARD_TEST_BROWSER=1."""
    try:
        from services import browser_hands as bh
    except Exception:  # noqa: BLE001
        bh = None
    if bh is not None:
        async def no_display(*a, **k):
            raise RuntimeError("tests never capture the Mac's display (screencapture)")

        async def no_tab(*a, **k):
            raise RuntimeError("tests never capture the owner's Chrome")

        monkeypatch.setattr(bh, "screenshot_display", no_display)
        monkeypatch.setattr(bh, "screenshot_tab", no_tab)

        # The tabs he holds are the module's own memory: each test starts with none.
        from services import chrome_tabs

        for name, none in (("_tabs", {}), ("_hands", {}), ("_seen", None), ("_windows", set())):
            monkeypatch.setattr(chrome_tabs, name, none)
    if os.environ.get("EDWARD_TEST_BROWSER") == "1":
        return
    try:
        from services import headless_browser as hb
    except Exception:  # noqa: BLE001
        return

    async def no_launch(*a, **k):
        raise RuntimeError("tests never launch the headless browser (set EDWARD_TEST_BROWSER=1 for the integration run)")

    monkeypatch.setattr(hb, "_launch", no_launch)
    monkeypatch.setattr(hb, "_launch_renderer", no_launch)


# ── No test ever sends a real message ─────────────────────────────────────
#
# ``imessage_service`` calls ``osascript`` through ``subprocess``, a Shortcut
# can send from the owner's account, and ``open`` launches apps. Any
# subprocess whose program is one of these raises here, whatever a test
# forgot to patch.
_NEVER_RUN_IN_TESTS = frozenset({"osascript", "shortcuts", "open"})


def _program_of(args) -> str:
    if isinstance(args, (list, tuple)) and args:
        return os.path.basename(str(args[0]))
    if isinstance(args, (str, bytes)):
        text = args.decode() if isinstance(args, bytes) else args
        parts = text.split()
        return os.path.basename(parts[0]) if parts else ""
    return os.path.basename(str(args or ""))


@pytest.fixture(autouse=True)
def _never_run_osascript(monkeypatch):
    import subprocess

    real_popen = subprocess.Popen

    class _GuardedPopen(real_popen):  # type: ignore[misc, valid-type]
        def __init__(self, args, *a, **kw):
            if _program_of(args) in _NEVER_RUN_IN_TESTS:
                raise RuntimeError(f"tests never run {_program_of(args)} (it can message real people)")
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", _GuardedPopen)


class RealApnsRequestRefused(RuntimeError):
    """A test tried to send a push through Apple's real transport."""


class _AppleGuard:
    """What ``_never_reach_apple`` hands a test: every refused request, and
    the check its teardown runs."""

    def __init__(self):
        self.attempts: list = []

    async def refuse(self, url, *_a, **_k):
        self.attempts.append(str(url)[:60])
        raise RealApnsRequestRefused(
            f"a test tried to reach Apple ({str(url)[:40]}…): fake push_apns._post where the code looks it up")

    def verify(self) -> None:
        if self.attempts:
            pytest.fail(
                f"REAL_APNS_REFUSED: {len(self.attempts)} request(s) went for Apple's real transport "
                f"({self.attempts[0]}…). push_apns reports a refusal as a failed delivery, so the code under "
                "test carried on as if Apple were down — a 'falls back when Apple fails' test would pass with "
                "its fake never installed. Replace push_apns._post in the test.", pytrace=False)


@pytest.fixture(autouse=True)
def _never_reach_apple(monkeypatch):
    """The one function that talks to ``api.push.apple.com`` raises unless a
    test replaces it. ``push_apns`` turns a transport error into a failed
    delivery, which is what a fallback test wants to see, so the refusal is
    also recorded and **fails the test at teardown**."""
    from services import push_apns

    guard = _AppleGuard()
    monkeypatch.setattr(push_apns, "_post", guard.refuse)
    yield guard
    guard.verify()


import subprocess as _subprocess  # noqa: E402

_REAL_SUBPROCESS_RUN = _subprocess.run


@pytest.fixture(autouse=True)
def _never_reach_messages(monkeypatch):
    """No test sends a real iMessage or reads the owner's chat.db. The
    transport's one way to osascript (``imessage_service._run_osascript``)
    refuses unless the test patched it or ``subprocess.run``; chat.db points
    at a file that doesn't exist until a test points it at its own
    (``FakeChatDB.point_listener``)."""
    try:
        from services import imessage_service as imsg
        from services.heartbeat import listener_imessage
    except Exception:  # noqa: BLE001
        return
    monkeypatch.setattr(listener_imessage, "CHAT_DB_PATH",
                        os.path.join(tempfile.gettempdir(), "edward-tests-no-chat-db", "chat.db"))
    # The read-only readers (imessage_read_state, the noticing precheck)
    # follow EDWARD_CHAT_DB; a test that wants lines points it at its own.
    monkeypatch.setenv("EDWARD_CHAT_DB", os.path.join(tempfile.gettempdir(), "edward-tests-no-chat-db", "chat.db"))
    # Nor the owner's address book, nor Contacts.app:
    # with no store the lookups fall back to AppleScript, which first runs
    # ``open -ga Contacts`` — a no-op here unless the test faked subprocess.run.
    monkeypatch.setenv("EDWARD_ADDRESSBOOK_DIR",
                       os.path.join(tempfile.gettempdir(), "edward-tests-no-addressbook"))
    try:
        from services import contacts_service as _contacts
    except Exception:  # noqa: BLE001
        _contacts = None
    if _contacts is not None:
        _real_wake = _contacts._ensure_contacts_running

        def _no_real_wake():
            if _contacts.subprocess.run is not _REAL_SUBPROCESS_RUN:
                _real_wake()

        monkeypatch.setattr(_contacts, "_ensure_contacts_running", _no_real_wake)
    # Nor Twilio: the Settings rows ask the account.
    try:
        from services import twilio_service as _twilio
    except Exception:  # noqa: BLE001
        _twilio = None
    if _twilio is not None and hasattr(_twilio, "_fetch_account"):
        async def _never_twilio(*_a, **_k):
            raise RuntimeError("tests never reach Twilio")

        monkeypatch.setattr(_twilio, "_fetch_account", _never_twilio)
        monkeypatch.setattr(_twilio, "_account_cache", None)
    real = getattr(imsg, "_run_osascript", None)
    if real is None:
        return

    def _refuse_real_osascript(script, timeout=30):
        if imsg.subprocess.run is _REAL_SUBPROCESS_RUN:
            raise RuntimeError("tests never reach osascript: patch imessage_service._run_osascript")
        return real(script, timeout=timeout)

    monkeypatch.setattr(imsg, "_run_osascript", _refuse_real_osascript)


@pytest.fixture(autouse=True)
def _never_reach_mail(monkeypatch):
    """No test reads the owner's mail or reaches Google. Mail's Envelope
    Index points at a file that doesn't exist until a test points it at its
    own (``tests/fixtures/fake_mail.FakeMailStore``); googleapiclient talks
    through httplib2, which the httpx host guard below never sees."""
    missing = os.path.join(tempfile.gettempdir(), "edward-tests-no-mail", "Envelope Index")
    try:
        from services import email_management_service
        from services.heartbeat import listener_email

        monkeypatch.setattr(email_management_service, "MAIL_DB_PATH", missing)
        monkeypatch.setattr(listener_email, "MAIL_DB_PATH", missing)
    except Exception:  # noqa: BLE001
        pass
    try:
        from services import gmail_service
    except Exception:  # noqa: BLE001
        return

    def _no_google(*_a, **_k):
        raise RuntimeError("tests never reach Google: patch gmail_service._build_service or _get_service")

    monkeypatch.setattr(gmail_service, "_build_service", _no_google)
    try:
        from services import mail_service

        mail_service.reset_for_tests()
    except Exception:  # noqa: BLE001
        pass


# ── No real model ────────────────────────────────────────────────────────
#
# Background paths catch every exception, so a test that stubbed the wrong
# name could spend real money and still pass. The refusal sits at the lowest
# seam every provider call goes through, httpx's network transports
# (``MockTransport``, ``ASGITransport`` and the TestClient's are other classes
# and untouched), and every refused request is recorded, so the test fails at
# teardown. Stub the LLM where the code under test looks it up; a test that
# must reach a provider says ``@pytest.mark.real_llm``.

LLM_PROVIDER_HOSTS = ("chatgpt.com", "openai.com", "anthropic.com", "openrouter.ai")


def is_llm_provider_host(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = (host or "").lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in LLM_PROVIDER_HOSTS)


class RealLLMRequestRefused(RuntimeError):
    """A test tried to send a request to a real LLM provider."""


class _LLMNetworkGuard:
    def __init__(self):
        self.attempts: list = []

    def refuse(self, request) -> RealLLMRequestRefused:
        url = str(request.url)
        self.attempts.append({"method": request.method, "url": url})
        return RealLLMRequestRefused(
            f"test tried to reach a real model: {request.method} {url}. Stub the LLM "
            "where the code under test looks it up (a module that did "
            "`from services.llm_utils import build_background_llm` keeps the real "
            "one when only llm_utils is patched), or mark the test "
            "@pytest.mark.real_llm if it truly must."
        )


# The refusal is installed once for the whole session, not per test: a
# fire-and-forget task a test leaves behind (post-turn extraction, search
# tags) can run after that test's monkeypatch has been undone. Between
# tests a request is refused and kept here; ``pytest_sessionfinish`` fails
# the run over it.
_LLM_GUARD = {"current": None, "allow": False}
_ORPHAN_LLM_ATTEMPTS = _LLMNetworkGuard()


def _llm_guard_refuses(req):
    if _LLM_GUARD["allow"] or not is_llm_provider_host(req.url.host):
        return _network_guard_refuses_request(req)
    return (_LLM_GUARD["current"] or _ORPHAN_LLM_ATTEMPTS).refuse(req)


# ---------------------------------------------------------------------------
# No test reaches beyond this machine: a non-loopback address is refused by
# host name at httpx's transport (before any DNS lookup), and at
# ``socket.connect`` / ``connect_ex`` for everything else. Refused attempts
# fail the test at teardown; between tests they fail the session.
# ``@pytest.mark.real_network`` (or ``real_llm``) lets a test out.

def is_loopback_host(host) -> bool:
    import ipaddress

    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = (host or "").strip().strip("[]").lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


class RealNetworkRefused(ConnectionRefusedError):
    """A test tried to reach a host beyond this machine."""


class _NetworkGuard:
    def __init__(self):
        self.attempts: list = []

    def refuse(self, target: str, how: str) -> RealNetworkRefused:
        self.attempts.append({"target": target, "how": how})
        return RealNetworkRefused(
            f"tests never reach the network beyond this machine: {how} {target}. Stub the "
            "client where the code under test looks it up, or mark the test "
            "@pytest.mark.real_network if it truly must."
        )


_NET_GUARD = {"current": None, "allow": False}
_ORPHAN_NET_ATTEMPTS = _NetworkGuard()


def _net_guard() -> "_NetworkGuard":
    return _NET_GUARD["current"] or _ORPHAN_NET_ATTEMPTS


def _network_guard_refuses_request(req):
    if _NET_GUARD["allow"] or is_loopback_host(req.url.host):
        return None
    return _net_guard().refuse(str(req.url), req.method)


def _socket_target(address):
    """``host:port`` for an inet address that leaves the machine, else None."""
    if not isinstance(address, tuple) or len(address) < 2 or not isinstance(address[0], (str, bytes)):
        return None
    host = address[0].decode() if isinstance(address[0], bytes) else address[0]
    if is_loopback_host(host):
        return None
    return f"{host}:{address[1]}"


@pytest.fixture(scope="session", autouse=True)
def _refuse_the_network_for_the_session():
    import socket

    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _refusal(sock, address):
        if _NET_GUARD["allow"] or sock.family not in (socket.AF_INET, socket.AF_INET6):
            return None
        target = _socket_target(address)
        return None if target is None else _net_guard().refuse(target, "connect")

    def guarded_connect(self, address):
        refused = _refusal(self, address)
        if refused is not None:
            raise refused
        return real_connect(self, address)

    def guarded_connect_ex(self, address):
        refused = _refusal(self, address)
        if refused is not None:
            import errno

            return errno.ECONNREFUSED
        return real_connect_ex(self, address)

    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    try:
        yield
    finally:
        socket.socket.connect = real_connect
        socket.socket.connect_ex = real_connect_ex


@pytest.fixture(autouse=True)
def network_guard(request):
    """Refuse every connection beyond this machine during this test; fail
    the test at teardown if one was attempted, even when the code under
    test swallowed the refusal. ``real_network`` / ``real_llm`` let it out."""
    guard = _NetworkGuard()
    allow = any(request.node.get_closest_marker(m) is not None for m in ("real_network", "real_llm"))
    _NET_GUARD.update(current=guard, allow=allow)
    try:
        yield guard
    finally:
        _NET_GUARD.update(current=None, allow=False)
    if guard.attempts:
        shown = ", ".join(f"{a['how']} {a['target']}" for a in guard.attempts[:3])
        more = f" (+{len(guard.attempts) - 3} more)" if len(guard.attempts) > 3 else ""
        pytest.fail(
            f"REAL_NETWORK_REFUSED: {len(guard.attempts)} connection(s) beyond this machine: "
            f"{shown}{more}. Stub the client where the code under test looks it up, "
            "or mark the test @pytest.mark.real_network.",
            pytrace=False,
        )


@pytest.fixture(scope="session", autouse=True)
def _refuse_llm_providers_for_the_session():
    import httpx

    real_async = httpx.AsyncHTTPTransport.handle_async_request
    real_sync = httpx.HTTPTransport.handle_request

    async def guarded_async(self, req):
        refused = _llm_guard_refuses(req)
        if refused is not None:
            raise refused
        return await real_async(self, req)

    def guarded_sync(self, req):
        refused = _llm_guard_refuses(req)
        if refused is not None:
            raise refused
        return real_sync(self, req)

    httpx.AsyncHTTPTransport.handle_async_request = guarded_async
    httpx.HTTPTransport.handle_request = guarded_sync
    try:
        yield
    finally:
        httpx.AsyncHTTPTransport.handle_async_request = real_async
        httpx.HTTPTransport.handle_request = real_sync


def pytest_sessionfinish(session, exitstatus):
    if _ORPHAN_NET_ATTEMPTS.attempts:
        shown = ", ".join(f"{a['how']} {a['target']}" for a in _ORPHAN_NET_ATTEMPTS.attempts[:3])
        print(
            f"\nREAL_NETWORK_REFUSED between tests: {len(_ORPHAN_NET_ATTEMPTS.attempts)} "
            f"connection(s) from a task a test left running: {shown}"
        )
        session.exitstatus = 1
    if _ORPHAN_LLM_ATTEMPTS.attempts:
        shown = ", ".join(f"{a['method']} {a['url']}" for a in _ORPHAN_LLM_ATTEMPTS.attempts[:3])
        print(
            f"\nREAL_LLM_REFUSED between tests: {len(_ORPHAN_LLM_ATTEMPTS.attempts)} "
            f"request(s) from a task a test left running: {shown}"
        )
        session.exitstatus = 1


@pytest.fixture(autouse=True)
def llm_network_guard(request):
    """Refuse every request to an LLM provider during this test; fail the
    test at teardown if one was attempted, even when the code under test
    swallowed the refusal. ``@pytest.mark.real_llm`` lets it through."""
    guard = _LLMNetworkGuard()
    allow = request.node.get_closest_marker("real_llm") is not None
    _LLM_GUARD.update(current=guard, allow=allow)
    try:
        yield guard
    finally:
        _LLM_GUARD.update(current=None, allow=False)
    if guard.attempts:
        shown = ", ".join(f"{a['method']} {a['url']}" for a in guard.attempts[:3])
        more = f" (+{len(guard.attempts) - 3} more)" if len(guard.attempts) > 3 else ""
        pytest.fail(
            f"REAL_LLM_REFUSED: {len(guard.attempts)} request(s) to a real model: "
            f"{shown}{more}. Stub the LLM where the code under test looks it up, "
            "or mark the test @pytest.mark.real_llm.",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _no_open_cards_without_a_database(monkeypatch, request):
    """A chat turn asks which of Edward's question cards still stand: in a
    test without ``clean_db``, a connection on a loop about to close."""
    if "clean_db" in request.fixturenames:
        return
    try:
        from services import question_service
    except Exception:  # noqa: BLE001
        return

    async def none(conversation_id):
        return ""

    monkeypatch.setattr(question_service, "still_open_line", none)


@pytest.fixture(autouse=True)
def _quiet_widget_cards(monkeypatch, request):
    """The ``screen`` tool keeps a row for every card. In a test without
    ``clean_db`` the store is off: reads are empty, writes no-ops."""
    try:
        from services import widget_card_store
    except Exception:  # noqa: BLE001
        return
    if "clean_db" not in request.fixturenames:
        monkeypatch.setattr(widget_card_store, "ENABLED", False)
    widget_card_store.reset_for_tests()
    # The pulse's material reads Edward's live home and photo album.
    try:
        from services import expression_service
    except Exception:  # noqa: BLE001
        return
    monkeypatch.setattr(expression_service, "MATERIAL_ENABLED", False)


@pytest.fixture(autouse=True)
def _nothing_stopped_without_a_database(monkeypatch, request):
    """A fired event, a wake's pack and a call ask what the owner stopped
    lately (``errands``). In a test without ``clean_db``, nothing was."""
    if "clean_db" in request.fixturenames:
        return
    try:
        from services import errands
    except Exception:  # noqa: BLE001
        return

    async def no_stops(*_a, **_kw):
        return []

    async def not_called_off(event):
        return None

    monkeypatch.setattr(errands, "stops", no_stops)
    monkeypatch.setattr(errands, "called_off", not_called_off)


# The spend knobs are read from the environment per call, and ``main.py``
# loads the repo's ``.env`` at import: each test starts from the defaults.
_SPEND_ENV = (
    "EDWARD_DAILY_SPEND_CAP_USD", "EDWARD_BACKGROUND_SPEND_SHARE", "EDWARD_INTERACTIVE_RESERVE_USD",
    "EDWARD_CREDITS_START_USD", "EDWARD_CREDITS_START_DATE", "EDWARD_TURN_MAX_USD", "EDWARD_AUTONOMOUS_TURN_MAX_USD",
    "EDWARD_MAX_TOOL_ROUNDS", "EDWARD_CREDIT_GRANT_USD", "EDWARD_CREDIT_GRANT_DAY", "EDWARD_CREDIT_EXTRA_USD",
    "EDWARD_EVAL_SPEND_STOP_USD", "EDWARD_CREDIT_WARN_USD", "EDWARD_SPEND_PACE_WARN_USD",
)


@pytest.fixture(autouse=True)
def _quiet_llm_spend(monkeypatch, request):
    """Each test starts with the default limits, an empty in-memory day (as
    after a restart) and no fire-and-forget ``llm_calls`` writes; a test that
    pins the ledger sets ``llm_spend.WRITES_ENABLED`` back on. Without
    ``clean_db`` the day reads $0, never another test's rows."""
    for name in _SPEND_ENV:
        monkeypatch.delenv(name, raising=False)
    try:
        from services import llm_spend
    except Exception:  # noqa: BLE001
        yield
        return
    monkeypatch.setattr(llm_spend, "WRITES_ENABLED", False)
    if "clean_db" not in request.fixturenames:
        async def _nothing_spent(start, end):
            return 0.0

        monkeypatch.setattr(llm_spend, "_db_spent_between", _nothing_spent)

    llm_spend.reset_cache()
    yield
    llm_spend.reset_cache()


@pytest.fixture(autouse=True)
def _fake_embeddings_when_offline(monkeypatch):
    """Deterministic bag-of-words embeddings when ``EDWARD_FAKE_EMBEDDINGS=1``
    (the test wrapper sets it: the real model is large and a download).

    Every token is hashed into one of 384 buckets and the vector is
    normalised: identical texts embed identically (so reinforcement at
    >= 0.92 still fires) and texts that share words score high."""
    if os.environ.get("EDWARD_FAKE_EMBEDDINGS") != "1":
        return
    import hashlib
    import math
    import re as _re

    def _embed(text: str):
        vec = [0.0] * 384
        for tok in _re.findall(r"[a-z0-9']+", (text or "").lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % 384] += 1.0
            vec[(h >> 16) % 384] += 0.5
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    try:
        from services import memory_service

        monkeypatch.setattr(memory_service, "get_embedding", _embed)
    except Exception:  # noqa: BLE001
        pass
    try:
        from services import document_service

        if hasattr(document_service, "get_embedding"):
            monkeypatch.setattr(document_service, "get_embedding", _embed)
    except Exception:  # noqa: BLE001
        pass
