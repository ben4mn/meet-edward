"""Tests for backend/scripts/backup_memories.sh."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup_memories.sh"


def _write_executable(path: Path, content: str) -> Path:
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@pytest.fixture
def stubs(tmp_path):
    """Stub pg_dump/pg_restore mimicking the real post-evolution DB.

    The fake TOC has the memories line ~300 lines in, followed by enough
    output (>64KB pipe buffer) that a `grep -q` reader exiting early
    guarantees the writer receives SIGPIPE.
    """
    stub_dir = tmp_path / "stubs"
    stub_dir.mkdir()
    pg_dump = _write_executable(
        stub_dir / "pg_dump",
        '#!/bin/bash\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do if [ "$1" = "-f" ]; then out="$2"; shift; fi; shift; done\n'
        '[ -n "$out" ] || exit 2\n'
        'echo "FAKE-PGDMP" > "$out"\n',
    )
    pg_restore = _write_executable(
        stub_dir / "pg_restore",
        '#!/bin/bash\n'
        '[ "$1" = "-l" ] || exit 2\n'
        '[ -f "$2" ] || exit 1\n'
        'grep -q FAKE-PGDMP "$2" || { echo "pg_restore: error: did not find magic string" >&2; exit 1; }\n'
        'for i in $(seq 1 5000); do\n'
        '  if [ "$i" -eq 300 ]; then\n'
        '    echo "300; 1259 16385 TABLE DATA public memories me"\n'
        '  else\n'
        '    echo "$i; 1259 $((16000 + i)) TABLE DATA public evolution_table_$i me padding-padding-padding-padding"\n'
        '  fi\n'
        'done\n',
    )
    return {"pg_dump": pg_dump, "pg_restore": pg_restore}


def _run_backup(tmp_path, stubs, extra_env=None):
    backup_dir = tmp_path / "backups"
    env = os.environ.copy()
    env.update(
        {
            "EDWARD_BACKUP_DIR": str(backup_dir),
            "EDWARD_PG_DUMP_BIN": str(stubs["pg_dump"]),
            "EDWARD_PG_RESTORE_BIN": str(stubs["pg_restore"]),
            "EDWARD_BACKUP_KEEP": "14",
            # Never the real checkpoint GC: its default is the live venv's
            # python running gc_checkpoints.py --apply against the default
            # (live) database.
            "EDWARD_GC_PYTHON": str(tmp_path / "no-such-python"),
            # The success stamp goes to a scratch state dir, never ~/.edward-health.
            "EDWARD_HEALTH_STATE": str(tmp_path / "health-state"),
            # Never the checkout's own .env: only what this test sets counts.
            "EDWARD_ENV_FILE": str(tmp_path / "no-such.env"),
        }
    )
    for key in ("EDWARD_BACKUP_KEEP_KUZU", "EDWARD_BACKUP_STAMP", "EDWARD_BACKUP_USER", "EDWARD_DB_NAME"):
        env.pop(key, None)
    if extra_env:
        env.update(extra_env)
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, backup_dir


def test_valid_dump_with_large_toc_survives_verification(tmp_path, stubs):
    """A readable dump containing the memories table must be kept (exit 0)."""
    result, backup_dir = _run_backup(tmp_path, stubs)
    dumps = list(backup_dir.glob("edward-db-*.dump"))
    assert result.returncode == 0, (
        f"backup script failed (rc={result.returncode}):\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
    assert dumps, "valid dump was deleted by verification"
    log = (backup_dir / "backup.log").read_text()
    assert "verify ok" in log


def test_unreadable_dump_is_still_rejected(tmp_path, stubs):
    """Verification must still catch genuinely bad dumps."""
    # pg_dump stub that writes garbage the pg_restore stub rejects
    _write_executable(
        stubs["pg_dump"],
        '#!/bin/bash\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do if [ "$1" = "-f" ]; then out="$2"; shift; fi; shift; done\n'
        '[ -n "$out" ] || exit 2\n'
        'echo "GARBAGE" > "$out"\n',
    )
    result, backup_dir = _run_backup(tmp_path, stubs)
    assert result.returncode == 1
    assert not list(backup_dir.glob("edward-db-*.dump")), (
        "bad dump should have been removed"
    )


# ── No graph copy ───────────────────────────────────────────────────── The Graphiti/kuzu memory graph is
# gone; its last file is archived on the backup drive.

def _seed_old_kuzu_copies(backup_dir, n=5):
    backup_dir.mkdir(parents=True, exist_ok=True)
    made = []
    for i in range(n):
        kuzu = backup_dir / f"graphiti-202607{i + 1:02d}-030000.kuzu"
        kuzu.write_text("fake-graph\n")
        kuzu.chmod(0o644)
        os.utime(kuzu, (1_700_000_000 + i * 86400,) * 2)
        made.append(kuzu)
    return made


def test_no_graph_is_copied(tmp_path, stubs):
    graph = tmp_path / "graph.kuzu"
    graph.write_text("graph")
    result, backup_dir = _run_backup(tmp_path, stubs, extra_env={"GRAPHITI_DB_PATH": str(graph)})
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert not list(backup_dir.glob("graphiti-*.kuzu"))
    assert "kuzu" not in (backup_dir / "backup.log").read_text()


def test_old_graph_copies_are_left_alone(tmp_path, stubs):
    backup_dir = tmp_path / "backups"
    made = _seed_old_kuzu_copies(backup_dir, n=5)
    result, backup_dir = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert sorted(backup_dir.glob("graphiti-*.kuzu")) == sorted(made), "never pruned"
    assert all(_mode(k) == 0o644 for k in made), "never touched"


def test_the_script_names_no_graph():
    text = SCRIPT.read_text().lower()
    assert "kuzu" not in text and "graphiti" not in text


# ── The success stamp ─────────────────────────────────────────────────
# 2026-09-25 audit: the deep health check reported "no database backups"
# every morning while the nightly backups were fine. It runs as bash under
# launchd, which has no permission to list a removable backup volume;
# the backup itself runs under the Full-Disk-Access python. So the backup
# now leaves a stamp the health check can always read:
# ~/.edward-health/backup.ok (EDWARD_HEALTH_STATE / EDWARD_BACKUP_STAMP),
# written only after the dump verified.


def _stamp_fields(path: Path) -> dict:
    fields = {}
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        fields[key] = value
    return fields


def test_a_verified_backup_writes_the_stamp(tmp_path, stubs):
    import time

    before = int(time.time())
    result, backup_dir = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"

    stamp = tmp_path / "health-state" / "backup.ok"
    assert stamp.exists(), "a verified backup must leave ~/.edward-health/backup.ok"
    fields = _stamp_fields(stamp)
    (dump,) = backup_dir.glob("edward-db-*.dump")
    assert fields["dump"] == dump.name
    assert int(fields["size_bytes"]) == dump.stat().st_size
    assert before - 1 <= int(fields["verified_at"]) <= int(time.time()) + 1
    assert fields["verified_at_iso"].endswith("Z")
    assert "backup stamp written" in (backup_dir / "backup.log").read_text()


def test_the_stamp_path_can_be_overridden(tmp_path, stubs):
    target = tmp_path / "elsewhere" / "ok.stamp"
    result, _ = _run_backup(tmp_path, stubs, extra_env={"EDWARD_BACKUP_STAMP": str(target)})
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert target.exists()
    assert not (tmp_path / "health-state" / "backup.ok").exists()


def test_a_failed_verification_leaves_the_old_stamp_alone(tmp_path, stubs):
    state = tmp_path / "health-state"
    state.mkdir()
    old = "verified_at=1700000000\nverified_at_iso=2023-11-14T22:13:20Z\ndump=edward-db-old.dump\nsize_bytes=1\n"
    (state / "backup.ok").write_text(old)
    _write_executable(
        stubs["pg_dump"],
        '#!/bin/bash\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do if [ "$1" = "-f" ]; then out="$2"; shift; fi; shift; done\n'
        'echo "GARBAGE" > "$out"\n',
    )
    result, _ = _run_backup(tmp_path, stubs)
    assert result.returncode == 1
    assert (state / "backup.ok").read_text() == old, "only a verified dump may refresh the stamp"


def test_an_unwritable_stamp_does_not_fail_the_backup(tmp_path, stubs):
    blocker = tmp_path / "health-state"
    blocker.write_text("a file where the state dir should be")
    result, backup_dir = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert list(backup_dir.glob("edward-db-*.dump"))
    assert "could not write the backup stamp" in (backup_dir / "backup.log").read_text()


def test_the_health_check_reads_the_stamp_the_backup_writes(tmp_path, stubs):
    """The two scripts agree on the stamp: the deep check calls a fresh one
    fine even when it cannot list the backup directory."""
    result, _ = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    stamp = tmp_path / "health-state" / "backup.ok"
    health = Path(__file__).resolve().parents[2] / "scripts" / "health_check.sh"
    probe = subprocess.run(
        ["bash", "-c",
         'HEALTH_CHECK_LIB_ONLY=1 . "$1"; backup_verdict "$2" 26 "$3" "" 48',
         "_", str(health), str(stamp), str(tmp_path / "unlistable")],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, "EDWARD_HEALTH_STATE": str(tmp_path / "health-state")},
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
    assert "last verified backup 0h ago (edward-db-" in probe.stdout


# ── Defaults for a fresh install ──────────────────────────────────────
# The public build backs up to ~/edward-backups (no removable drive
# assumed), as the role Homebrew's Postgres makes its superuser (the macOS
# user), and finds the kuzu graph and the checkpoint GC inside this
# checkout. .env counts when the environment does not set a value, because
# launchd starts the job without .env.


def _env_for_defaults(tmp_path, stubs, **extra):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("EDWARD_") and k not in ("PGUSER", "GRAPHITI_DB_PATH", "FILE_STORAGE_ROOT")
    }
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env.update(
        {
            "HOME": str(home),
            "EDWARD_PG_DUMP_BIN": str(stubs["pg_dump"]),
            "EDWARD_PG_RESTORE_BIN": str(stubs["pg_restore"]),
            "EDWARD_GC_PYTHON": str(tmp_path / "no-such-python"),
            "EDWARD_ENV_FILE": str(tmp_path / "no-such.env"),
        }
    )
    env.update(extra)
    return env, home


def _recording_pg_dump(stubs, tmp_path):
    seen = tmp_path / "pg_dump.args"
    _write_executable(
        stubs["pg_dump"],
        '#!/bin/bash\n'
        f'echo "$*" > "{seen}"\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do if [ "$1" = "-f" ]; then out="$2"; shift; fi; shift; done\n'
        'echo "FAKE-PGDMP" > "$out"\n',
    )
    return seen


def test_default_backup_dir_is_edward_backups_in_home(tmp_path, stubs):
    env, home = _env_for_defaults(tmp_path, stubs)
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert list((home / "edward-backups").glob("edward-db-*.dump"))
    assert (home / ".edward-health" / "backup.ok").exists()


def test_default_role_is_pguser_else_the_macos_user(tmp_path, stubs):
    seen = _recording_pg_dump(stubs, tmp_path)
    env, _ = _env_for_defaults(tmp_path, stubs, PGUSER="pg_owner_role")
    assert subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, timeout=60).returncode == 0
    assert "-U pg_owner_role -d edward" in seen.read_text()

    env, _ = _env_for_defaults(tmp_path, stubs)
    env.pop("PGUSER", None)
    assert subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, timeout=60).returncode == 0
    me = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    assert f"-U {me} -d edward" in seen.read_text()


def test_dotenv_settings_count_when_the_environment_has_none(tmp_path, stubs):
    seen = _recording_pg_dump(stubs, tmp_path)
    target = tmp_path / "from-dotenv"
    dotenv = tmp_path / "edward.env"
    dotenv.write_text(
        f"EDWARD_BACKUP_DIR={target}   # where the dumps go\n"
        "EDWARD_BACKUP_USER='dotenv_role'\n"
    )
    env, _ = _env_for_defaults(tmp_path, stubs, EDWARD_ENV_FILE=str(dotenv))
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert list(target.glob("edward-db-*.dump"))
    assert "-U dotenv_role " in seen.read_text()

    # The environment still wins over .env.
    other = tmp_path / "from-env"
    env["EDWARD_BACKUP_DIR"] = str(other)
    assert subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, timeout=60).returncode == 0
    assert list(other.glob("edward-db-*.dump"))


def test_no_private_paths_in_the_script():
    text = SCRIPT.read_text()
    assert "/Users/" not in text
    assert "/opt/homebrew" not in text


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_directory_and_everything_written_are_owner_only(tmp_path, stubs):
    result, backup_dir = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert _mode(backup_dir) == 0o700
    dumps = list(backup_dir.glob("edward-db-*.dump"))
    assert dumps
    for path in dumps + [backup_dir / "backup.log"]:
        assert _mode(path) == 0o600, path


def test_older_backups_are_locked_down_too(tmp_path, stubs):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    backup_dir.chmod(0o755)
    old = backup_dir / "edward-db-20260101-033000.dump"
    old.write_text("FAKE-PGDMP\n")
    old.chmod(0o644)
    log = backup_dir / "backup.log"
    log.write_text("old lines\n")
    log.chmod(0o644)
    result, _ = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert _mode(backup_dir) == 0o700
    assert (_mode(old), _mode(log)) == (0o600, 0o600)


def test_the_health_stamp_is_owner_only(tmp_path, stubs):
    result, _ = _run_backup(tmp_path, stubs)
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    stamp = tmp_path / "health-state" / "backup.ok"
    assert stamp.exists() and _mode(stamp) & 0o077 == 0


def test_the_script_sets_a_private_umask_before_writing_anything():
    text = SCRIPT.read_text()
    assert "umask 077" in text
    assert text.index("umask 077") < text.index('mkdir -p "$BACKUP_DIR"')


def _planted_home(tmp_path):
    home = tmp_path / "home"
    for d in (home / ".local" / "bin", home / "bin"):
        d.mkdir(parents=True)
        for name in ("pg_dump", "du", "cut", "date", "mkdir", "tee", "ls"):
            _write_executable(d / name, '#!/bin/bash\necho "PLANTED $0" >> "$PLANTED_LOG"\nexit 0\n')
    return home


def test_pg_dump_is_postgres_16s_and_nothing_planted_runs(tmp_path, stubs):
    brew = tmp_path / "brew"
    pg16 = brew / "opt" / "postgresql@16" / "bin"
    pg16.mkdir(parents=True)
    (brew / "bin").mkdir(parents=True)
    path_seen = tmp_path / "path.txt"
    _write_executable(
        pg16 / "pg_dump",
        '#!/bin/bash\nprintf "%s" "$PATH" > "' + str(path_seen) + '"\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do if [ "$1" = "-f" ]; then out="$2"; shift; fi; shift; done\n'
        'echo "FAKE-PGDMP" > "$out"\n',
    )
    _write_executable(brew / "bin" / "pg_dump", '#!/bin/bash\necho "PLANTED $0" >> "$PLANTED_LOG"\nexit 1\n')
    home = _planted_home(tmp_path)
    planted = tmp_path / "planted.log"
    env = {k: v for k, v in os.environ.items() if k != "EDWARD_PG_DUMP_BIN"}
    env.update({
        "HOME": str(home),
        "PATH": f"{home}/.local/bin:{home}/bin:{brew}/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOMEBREW_PREFIX": str(brew),
        "EDWARD_ENV_FILE": str(tmp_path / "no-such.env"),
        "PLANTED_LOG": str(planted),
        "EDWARD_BACKUP_DIR": str(tmp_path / "backups"),
        "EDWARD_PG_RESTORE_BIN": str(stubs["pg_restore"]),
        "EDWARD_GC_PYTHON": str(tmp_path / "no-such-python"),
        "EDWARD_HEALTH_STATE": str(tmp_path / "health-state"),
        # Should a real pg_dump ever run here (the bug under test, on a script that still puts
        # /opt/homebrew/bin first), it must reach no database.
        "PGHOST": str(tmp_path / "no-such-socket-dir"), "PGPORT": "1", "PGCONNECT_TIMEOUT": "1",
        "EDWARD_DB_NAME": "no_such_db_test", "EDWARD_BACKUP_USER": "no_such_role",
    })
    result = subprocess.run(["/bin/bash", str(SCRIPT)], env=env, cwd=tmp_path, capture_output=True,
                            text=True, timeout=60)
    assert not planted.exists(), planted.read_text()
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    parts = path_seen.read_text().split(":")
    assert parts[:4] == ["/usr/bin", "/bin", "/usr/sbin", "/sbin"], parts
    assert parts[4:6] == [str(pg16), f"{brew}/bin"], parts
    assert not any(p.startswith(str(home)) for p in parts), "never the caller's PATH"
