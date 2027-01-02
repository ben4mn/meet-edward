"""Environment for anything Edward spawns to work on his own code.

pytest and the evals run inside a git worktree or a scratch directory. An
inherited live ``DATABASE_URL`` would have the test suite's ``clean_db``
fixture truncate the production database. This module says
which database is a test database, and ``tests/conftest.py`` refuses any
other.

A shell of Edward's gets a filtered PATH: the live backend runs from
``start.sh``, which activates ``backend/.venv``, so its PATH carries
``<live repo>/backend/.venv/bin`` — the only ``pip`` and
``python`` on this machine's PATH. A session's ``pip install`` then aimed
at the venv production runs on, one approved escalation away. Every entry
that is, or is inside, Edward's live code is dropped; a
session that needs Edward's dependencies calls that python by its full
path, read-only.

The test database lives on its own Postgres cluster on :5433 with fsync
off (``scripts/test-pg-cluster.sh``). A full suite run on the production
cluster (:5432) made its checkpointer fsync hundreds of thousands of
relation files and starved the live backend's pool, so a URL on :5432 is never a test URL, whatever
its name.
"""

from __future__ import annotations

import os
from typing import Optional

from services import repo_paths

PRODUCTION_PG_PORT = 5432
TEST_PG_PORT = 5433
DEFAULT_TEST_DATABASE_URL = f"postgresql+asyncpg://edward:edward@localhost:{TEST_PG_PORT}/edward_test"
# Starts (and initialises) the test cluster; ``ensure`` is idempotent.
TEST_CLUSTER_SCRIPT = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "scripts", "test-pg-cluster.sh"))


def db_port(url: Optional[str]) -> int:
    """The TCP port ``url`` connects to; Postgres's default when it names none."""
    if not url:
        return PRODUCTION_PG_PORT
    rest = url.split("://", 1)[-1]
    hostpart = rest.split("/", 1)[0].rsplit("@", 1)[-1]
    if hostpart.startswith("["):  # [::1]:5433
        _, _, after = hostpart.partition("]")
        port = after.lstrip(":")
    else:
        port = hostpart.rpartition(":")[2] if ":" in hostpart else ""
    try:
        return int(port) if port else PRODUCTION_PG_PORT
    except ValueError:
        return PRODUCTION_PG_PORT


def _db_name(url: str) -> str:
    return url.rsplit("/", 1)[-1].split("?", 1)[0]


def is_test_db_url(url: Optional[str]) -> bool:
    """True when ``url`` names a ``*_test`` database *off* the production
    cluster — a test database on :5432 still stalls production."""
    if not url:
        return False
    return _db_name(url).endswith("_test") and db_port(url) != PRODUCTION_PG_PORT


def ensure_test_cluster(url: Optional[str], runner=None) -> Optional[str]:
    """Start the test cluster ``url`` connects to, and create its database
    when it is not ``edward_test``; None when that worked or ``url`` is not
    on the test cluster, else what went wrong.

    Only ``with-test-db-lock.sh`` started it, and nothing brings it back
    after a reboot, so the judgement check failed on a refused connection
    before any scenario ran."""
    import subprocess

    if not url or db_port(url) != TEST_PG_PORT:
        return None
    run = runner or subprocess.run
    steps = [[TEST_CLUSTER_SCRIPT, "ensure"]]
    db = _db_name(url)
    if db != _db_name(DEFAULT_TEST_DATABASE_URL):
        steps.append([TEST_CLUSTER_SCRIPT, "createdb", db])
    for cmd in steps:
        try:
            done = run(cmd, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"could not run {' '.join(cmd)}: {exc}"
        if done.returncode != 0:
            detail = (done.stderr or done.stdout or "").strip().splitlines()
            return (f"{' '.join(cmd)} failed ({done.returncode})"
                    + (f": {detail[-1]}" if detail else "") + " — see /tmp/edward-test-pg.log")
    return None


def refuse_production_cluster(url: Optional[str]) -> None:
    """Raise when ``url`` would put test churn on the production cluster."""
    if db_port(url) == PRODUCTION_PG_PORT:
        raise RuntimeError(
            f"refusing to run tests on the production Postgres cluster (:{PRODUCTION_PG_PORT}); "
            f"edward_test lives on :{TEST_PG_PORT} — start it with scripts/test-pg-cluster.sh ensure"
        )


def safe_test_database_url(inherited: Optional[str]) -> str:
    """The URL a test run may use: the inherited one if it already names a
    test database, else an explicit TEST_DATABASE_URL if *that* does, else
    the default ``edward_test``."""
    if is_test_db_url(inherited):
        return inherited  # type: ignore[return-value]
    explicit = os.getenv("TEST_DATABASE_URL")
    if is_test_db_url(explicit):
        return explicit  # type: ignore[return-value]
    return DEFAULT_TEST_DATABASE_URL


def eval_database_url(inherited: Optional[str], name: str) -> str:
    """The database a deploy gate runs on: ``<name>_test`` on the test
    cluster, its own. An explicit test database (the inherited URL, else
    TEST_DATABASE_URL) is honoured — except the shared ``edward_test``.

    Every pytest run truncates ``edward_test``, ``skills`` included. A check
    sitting on it beside a test run had its skills wiped mid-run, the
    registry dropped ``send_message`` and ``messages``, and the gate scored
    Edward as failing to reply."""
    shared = _db_name(DEFAULT_TEST_DATABASE_URL)
    for candidate in (inherited, os.getenv("TEST_DATABASE_URL")):
        if is_test_db_url(candidate) and _db_name(candidate) != shared:
            return candidate  # type: ignore[return-value]
    return DEFAULT_TEST_DATABASE_URL.rsplit("/", 1)[0] + f"/{name}_test"


# The per-database lock ``scripts/with-test-db-lock.sh`` takes: a directory,
# made atomically, removed on the way out, and treated as abandoned once it
# has not been touched for 20 minutes.
TEST_DB_LOCK_DIR = "/tmp"


class TestDbLock:
    """A held lock (or the wrapper's, when ``mine`` is False)."""

    __test__ = False  # not a pytest class

    def __init__(self, path: str, mine: bool):
        self.path, self.mine = path, mine

    def touch(self) -> None:
        """Say the holder is alive: a check can outlast the 20 minutes after
        which the wrapper takes an untouched lock for abandoned."""
        if self.mine:
            try:
                os.utime(self.path, None)
            except OSError:
                pass

    def release(self) -> None:
        if self.mine:
            self.mine = False
            try:
                os.rmdir(self.path)
            except OSError:
                pass


def take_test_db_lock(url: str, wait_s: float = 1800.0) -> TestDbLock:
    """Take ``url``'s database lock, so no test run truncates the database
    under a check and no second check shares it. When this process was
    started under the wrapper for the same database the lock is already
    ours to use and is left for the wrapper to release. Raises
    ``TimeoutError`` after ``wait_s``."""
    import time

    path = os.path.join(TEST_DB_LOCK_DIR, f"edward-test-db.{_db_name(url)}.lock")
    held_by_wrapper = os.environ.get("EDWARD_TEST_DB_LOCK")
    if held_by_wrapper and os.path.realpath(held_by_wrapper) == os.path.realpath(path) and os.path.isdir(path):
        return TestDbLock(path, mine=False)
    deadline = time.monotonic() + wait_s
    while True:
        try:
            os.mkdir(path)
            return TestDbLock(path, mine=True)
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) > 20 * 60:
                    os.rmdir(path)
                    continue
            except OSError:
                pass
        if time.monotonic() >= deadline:
            raise TimeoutError(f"gave up waiting for {path}")
        time.sleep(0.1 if wait_s < 5 else 1.0)


class hold_test_db_lock:
    """``with hold_test_db_lock(url) as mine:`` — ``take_test_db_lock`` as a
    context; ``mine`` is False when the wrapper holds it for us."""

    def __init__(self, url: str, wait_s: float = 1800.0):
        self._url, self._wait_s, self._lock = url, wait_s, None

    def __enter__(self) -> bool:
        self._lock = take_test_db_lock(self._url, self._wait_s)
        return self._lock.mine

    def __exit__(self, *exc) -> None:
        if self._lock is not None:
            self._lock.release()


# Fixed for every spawned run: a test run never loads the embedding model.
FIXED_ENV = {
    "EDWARD_FAKE_EMBEDDINGS": "1",
}


def path_without_live_code(path: str) -> str:
    """``path`` without the entries that are, or are inside, a protected root
    (``repo_paths.protected_roots``: the running checkout, the live repo,
    the releases). Relative and empty entries resolve in the session's own
    directory and are left alone."""
    roots = repo_paths.protected_roots()
    kept = []
    for entry in path.split(os.pathsep):
        if entry and os.path.isabs(os.path.expanduser(entry)):
            real = repo_paths.real(entry)
            if any(repo_paths.is_under(real, root) for root in roots):
                continue
        kept.append(entry)
    return os.pathsep.join(kept)
