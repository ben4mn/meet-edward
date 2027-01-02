"""Tests for ``eval engine guard``."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

BACKEND = Path(__file__).resolve().parents[1]
PROD_URL = "postgresql+asyncpg://edward:edward@localhost:5432/edward"

_PRELUDE = textwrap.dedent('''
    import os, socket, sys
    sys.path.insert(0, {backend!r})
    os.environ["DATABASE_URL"] = {url!r}
    os.environ.pop("TEST_DATABASE_URL", None)

    def stop(what):
        def f(*a, **k):
            print("REACHED " + what, flush=True)
            os._exit(99)
        return f

    # Nothing below may reach a database, the cluster, its lock or a model.
    _real_connect = socket.socket.connect
    def _connect(self, address):
        if isinstance(address, tuple) and len(address) >= 2 and int(address[1]) in (5432, 5433):
            stop("socket :%s" % address[1])()
        return _real_connect(self, address)
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect
    import asyncpg
    asyncpg.connect = stop("asyncpg.connect")
    import httpx
    httpx.Client.send = stop("httpx")
    httpx.AsyncClient.send = stop("httpx")

    # THE ORDERING BUG: the engine binds before the script sets the test URL.
    import services.database as database
    assert ":5432/" in str(database.DATABASE_URL), database.DATABASE_URL

    from services import graph, sandbox_env
    sandbox_env.ensure_test_cluster = stop("ensure_test_cluster")
    sandbox_env.take_test_db_lock = stop("take_test_db_lock")
    database.init_db = stop("init_db")
    graph.initialize_graph = stop("initialize_graph")
''')


def _run_entry(body: str, tmp_path: Path, url: str = PROD_URL) -> subprocess.CompletedProcess:
    code = _PRELUDE.format(backend=str(BACKEND), url=url) + textwrap.dedent(body)
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "TEST_DATABASE_URL")}
    env["HOME"] = os.environ.get("HOME", str(tmp_path))
    env["EDWARD_FAKE_EMBEDDINGS"] = "1"
    env["ANTHROPIC_API_KEY"] = ""
    return subprocess.run([sys.executable, "-c", code], cwd=str(tmp_path), env=env,
                          capture_output=True, text=True, timeout=120)


def _assert_refused(out: subprocess.CompletedProcess, who: str) -> None:
    text = (out.stdout or "") + (out.stderr or "")
    assert "REACHED" not in text, f"{who} reached the database/model before refusing:\n{text[-3000:]}"
    assert out.returncode not in (0, 99), f"{who} exited {out.returncode}:\n{text[-3000:]}"
    assert "refus" in text.lower() and ":5433" in text, f"{who} did not say why:\n{text[-3000:]}"


def test_judgement_eval_refuses_an_engine_bound_before_the_test_url(tmp_path):
    out = _run_entry('''
        from scripts import judgement_eval
        sys.exit(judgement_eval.run(["--scenarios", "mention_answerable"]))
    ''', tmp_path)
    _assert_refused(out, "judgement_eval")


def test_ping_eval_refuses_an_engine_bound_before_the_test_url(tmp_path):
    out = _run_entry('''
        from scripts import ping_eval
        sys.exit(ping_eval.run())
    ''', tmp_path)
    _assert_refused(out, "ping_eval")


def test_notice_eval_refuses_an_engine_bound_before_the_test_url(tmp_path):
    out = _run_entry('''
        sys.argv = ["notice_eval.py", "--only", "xy123"]
        from scripts import notice_eval
        sys.exit(notice_eval.main())
    ''', tmp_path)
    _assert_refused(out, "notice_eval")


def test_a_test_database_on_the_production_cluster_is_refused_too(tmp_path):
    """``*_test`` on :5432 is still production's cluster (it stalled it)."""
    out = _run_entry('''
        from scripts import judgement_eval
        sys.exit(judgement_eval.run(["--scenarios", "mention_answerable"]))
    ''', tmp_path, url="postgresql+asyncpg://edward:edward@localhost:5432/judgement_test")
    _assert_refused(out, "judgement_eval (a *_test on :5432)")


def test_require_test_engine_in_process(monkeypatch):
    from services import database, eval_stores

    monkeypatch.setattr(database, "DATABASE_URL", PROD_URL)
    with pytest.raises(SystemExit, match="not a \\*_test database on :5433"):
        eval_stores.require_test_engine(who="t")
    monkeypatch.setattr(database, "DATABASE_URL", "postgresql+asyncpg://edward:edward@localhost:5433/x_test")
    # The module variable can be patched; the engine cannot lie: tests' engine is on the test cluster, so
    # this passes only when both agree.
    if str(database.engine.url.database or "").endswith("_test") and database.engine.url.port == 5433:
        eval_stores.require_test_engine(who="t")
    with pytest.raises(SystemExit, match="expected"):
        eval_stores.require_test_engine("postgresql+asyncpg://edward:edward@localhost:5433/other_test", who="t")
