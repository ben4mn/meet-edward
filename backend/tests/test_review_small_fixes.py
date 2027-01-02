"""The small things a review of Edward's week turned up."""

import json
import os
import pwd
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from services import loops_seed, noticing_service, pursuit_service as ps, scheduled_events_service as ses, thought_journal
from services.toolset import memory as memory_tool
from services.toolset.result import ToolFailure


def _utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _intention(mid, content="Look at the used cards on Friday", valid_until=None, ping=False):
    from services.database import MemoryModel, async_session

    ref = {"kind": "extraction", "turn_source": "ping", "ping_id": 12, "chat_identifier": "chat-trivia"} if ping else {}
    async with async_session() as s:
        s.add(MemoryModel(id=mid, content=content, memory_type="intention", origin="thought", about="self",
                          source_ref=json.dumps(ref), created_at=_utc() - timedelta(hours=1), valid_until=valid_until))
        await s.commit()


async def _row(mid):
    from services.database import MemoryModel, async_session

    async with async_session() as s:
        return await s.get(MemoryModel, mid)


# ---- a booked look -----------------------------------------------------------

async def test_a_note_leaves_a_look_booked_for_later_alone(clean_db):
    p = await ps.start(title="VASA", goal="cancelled before Jan 3", created_by="edward", watch={"who": ["VASA"]})
    booked = await ps.add_note(p.id, "Look again before the deadline.", next_check_in_seconds=3 * 86400)
    after = await ps.add_note(p.id, "Nothing new tonight.")
    assert after.next_check_at is not None and after.next_check_at == booked.next_check_at


async def test_a_look_he_has_taken_is_not_kept_booked(clean_db):
    p = await ps.start(title="VASA", goal="cancelled before Jan 3", created_by="edward", watch={"who": ["VASA"]})
    await ps.add_note(p.id, "Look again soon.", next_check_in_seconds=3600)
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    assert [x.id for x in (await ps.due_now(later))[0]] == [p.id]
    await ps.count_the_look(now=later)
    after = await ps.add_note(p.id, "Looked; it stands.", now=later + timedelta(minutes=3))
    assert after.next_check_at is None


# ---- a cancelled job ---------------------------------------------------------

async def test_a_cancelled_job_closes_its_promise(clean_db, monkeypatch):
    from services.database import ScheduledEventModel, async_session

    monkeypatch.setenv("EDWARD_PROACTIVITY", "notice")
    await _intention("p1", valid_until=_utc() + timedelta(hours=1), ping=True)
    async with async_session() as s:
        s.add(ScheduledEventModel(id="ev1", description="fix it", status="pending", scheduled_at=_utc(),
                                  next_fire_at=_utc() + timedelta(hours=1), event_metadata=json.dumps({"memory_id": "p1"})))
        await s.commit()
    assert await ses.cancel_event("ev1") is True
    row = await _row("p1")
    assert "cancelled" in json.loads(row.source_ref)["closed"]["outcome"]
    out = await noticing_service._sweep_intentions(datetime.now(timezone.utc) + timedelta(minutes=5))
    assert out["intentions"] == 0


# ---- several at once ---------------------------------------------------------

async def test_several_intentions_close_at_once(clean_db):
    for mid in ("i1", "i2", "i3"):
        await _intention(mid, content=f"Promise {mid}")
    said = await memory_tool._close("i1, i2,i3", "done: all of it")
    assert all(mid in said for mid in ("i1", "i2", "i3")) and "Not closed" not in said
    for mid in ("i1", "i2", "i3"):
        assert json.loads((await _row(mid)).source_ref)["closed"]


async def test_commitments_and_intentions_close_together_and_a_wrong_id_is_said(clean_db):
    from services import commitment_service

    await _intention("i1")
    made = await commitment_service.create_commitment("Send Jo the quote", owner="edward")
    cid = made["id"] if isinstance(made, dict) else getattr(made, "id", made)
    said = await memory_tool._close(f"{cid},i1,nobody", "done: sent")
    assert "1 commitment(s) closed" in said and "i1 closed" in said
    assert "Not closed" in said and "nobody" in said
    assert (await commitment_service.get_commitments([cid]))[0]["status"] == "done"


async def test_one_wrong_id_alone_is_an_error(clean_db):
    with pytest.raises(ToolFailure, match="no memory with id nobody"):
        await memory_tool._close("nobody", "done")


# ---- the journal's words -----------------------------------------------------

@pytest.mark.parametrize("args, line", [
    ({"resolve": "ab12", "message": "Ellis paid it"}, "Took a note off Today: Ellis paid it"),
    ({"resolve": "ab12"}, "Took a note off Today"),
])
def test_a_note_taken_off_today_is_told_as_that(args, line):
    assert thought_journal.describe_action({"name": "tell_owner", "args": args, "ok": True, "result": "Took note"}) == line


def test_a_note_left_without_a_title_is_told_by_its_words():
    line = thought_journal.describe_action({"name": "tell_owner", "args": {"message": "The parcel came."}, "ok": True,
                                            "result": "Left Ellis a note on Today."})
    assert line.startswith("Left a note on Today: ") and "The parcel came." in line


# ---- edward health -----------------------------------------------------------

def test_the_key_is_in_the_macs_home_wherever_his_own_home_really_is(tmp_path):
    """``~/edward-home`` may be a link, and his shell's ``HOME`` is that."""
    disk, link = tmp_path / "disk" / "edward-home", tmp_path / "edward-home"
    (disk / "bin").mkdir(parents=True)
    link.symlink_to(disk)
    (disk / "bin" / "edward").write_text(loops_seed.CLI_TEXT)
    env = {**{k: v for k, v in os.environ.items() if k != "EDWARD_HEALTH_STATE"}, "HOME": str(link)}
    ask = f"import runpy; print(runpy.run_path({str(link / 'bin' / 'edward')!r}, run_name='x')['TOKEN'])"
    out = subprocess.run([sys.executable, "-c", ask], env=env, capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == pwd.getpwuid(os.getuid()).pw_dir + "/.edward-health/audit.token", out.stderr


def test_he_reads_his_own_health_report(tmp_path):
    asked = []

    class Backend(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers.get("Authorization")))
            body = json.dumps({"claude": {"usd": 3}} if "spend" in self.path
                              else {"pings": {"total": 34}, "turns": {"by": "x" * 900}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Backend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cli = tmp_path / "edward-home" / "bin" / "edward"
    cli.parent.mkdir(parents=True)
    cli.write_text(loops_seed.CLI_TEXT)
    env = {**os.environ, "EDWARD_HEALTH_STATE": str(tmp_path / ".edward-health")}
    env["EDWARD_SETTINGS_URL"] = f"http://127.0.0.1:{server.server_port}/api/settings/own"

    def run(*args):
        return subprocess.run([sys.executable, str(cli), "health", *args], env=env, capture_output=True, text=True, timeout=30)

    try:
        missing = run()
        (tmp_path / ".edward-health").mkdir()
        (tmp_path / ".edward-health" / "audit.token").write_text("k3y\n")
        whole, one, spend, wrong = run(), run("pings", "--days", "2"), run("spend"), run("nope")
    finally:
        server.shutdown()
    assert missing.returncode == 1 and "no key" in missing.stderr
    assert 'pings: {"total": 34}' in whole.stdout and "(edward health turns)" in whole.stdout and len(whole.stdout) < 600
    assert json.loads(one.stdout) == {"total": 34} and json.loads(spend.stdout) == {"claude": {"usd": 3}}
    assert wrong.returncode == 1 and "pings, turns" in wrong.stderr
    assert asked[0] == ("/api/health/report", "Bearer k3y") and asked[1][0] == "/api/health/report?days=2"
    assert asked[2][0] == "/api/health/spend"
