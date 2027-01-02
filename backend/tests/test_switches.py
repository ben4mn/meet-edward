"""Ellis's settings page: every switch that was an environment variable on the host Mac, readable and
changeable, and every panel one row away."""

import json
import os
import re
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from services import loops_seed, noticing_service, quiet_hours, switches_service as sw

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def dotenv(tmp_path, monkeypatch):
    path = tmp_path / "state" / ".env"
    path.parent.mkdir()
    path.write_text("# mine\nANTHROPIC_API_KEY='sk'\nexport EDWARD_PROACTIVITY = off\nOTHER=1\nEDWARD_PROACTIVITY=shadow\n")
    path.chmod(0o600)
    link = tmp_path / ".env"
    link.symlink_to(path)
    monkeypatch.setenv(sw.ENV_FILE_ENV, str(link))
    for s in sw.SWITCHES:
        # Setenv first, so whatever a test's change leaves is undone too
        monkeypatch.setenv(s.env, "x")
        monkeypatch.delenv(s.env)
    return path


async def test_a_change_counts_now_and_after_a_restart(dotenv):
    out = await sw.change("speak_up", "notice")
    assert out["shown"] == "When it matters" and out["changed"]
    assert noticing_service.mode() == "notice"
    assert dotenv.read_text() == "# mine\nANTHROPIC_API_KEY='sk'\nEDWARD_PROACTIVITY=notice\nOTHER=1\n"
    assert stat.S_IMODE(dotenv.stat().st_mode) == 0o600
    assert (dotenv.parent.parent / ".env").is_symlink()
    assert [p.name for p in dotenv.parent.iterdir()] == [".env"], "nothing left beside it"

    back = await sw.change("speak_up", None)
    assert not back["changed"] and "EDWARD_PROACTIVITY" not in os.environ
    assert "PROACTIVITY" not in dotenv.read_text()


def test_one_hour_is_every_hour():
    floor = next(s for s in sw.SWITCHES if s.env == "EDWARD_WAKE_FLOOR_HOURS")
    assert [sw.shown(floor, v) for v in ("1", "1.5", "3")] == ["Every hour", "Every 1.5 hours", "Every 3 hours"]


async def test_quiet_hours_move_everywhere():
    from services import mind_service, push_ledger

    assert quiet_hours.window() == (22, 7) and sw.shown(sw.BY_ID["quiet_hours"], "22-7") == "10 pm to 7 am"
    assert push_ledger.hold_reason(local_hour=21, respect_quiet_hours=True) is None
    assert (await sw.change("quiet_hours", "21-8"))["shown"] == "9 pm to 8 am"
    assert push_ledger.hold_reason(local_hour=21, respect_quiet_hours=True) == "quiet_hours"
    assert "(9 pm–8 am)" in mind_service.night_line(None)
    assert (await sw.change("quiet_hours", "off"))["shown"] == "None"
    assert not any(quiet_hours.inside(h) for h in range(24))


@pytest.mark.parametrize("raw,window", [("22-7", (22, 7)), ("1-6", (1, 6)), ("off", (0, 0)), ("5-5", (0, 0)),
                                        ("", None), ("22", None), ("25-7", None), ("ten-7", None)])
def test_reading_a_window(raw, window):
    assert quiet_hours.parse(raw) == window


@pytest.mark.parametrize("id,raw,stored", [
    ("credit_warn", "$5, 30 10", "30,10,5"), ("big_day", "$25", "25"), ("free_time", "4 hours", "4"), ("redraw", "off", "0"),
    ("backup_model", "deepseek/deepseek-chat", "deepseek/deepseek-chat"), ("fade", False, "hold"), ("pings", True, "on"),
    ("model_chat", "Opus 5.6", "claude-opus-5-6")])
async def test_what_a_switch_takes(id, raw, stored, monkeypatch):
    async def nothing(_):
        return None

    monkeypatch.setattr(sw, "_took", nothing)
    out = await sw.change(id, raw)
    assert out["value"] == stored and out["shown"]
    assert out["kind"] != "choice" or stored in [o["value"] for o in out["options"]]


@pytest.mark.parametrize("id,raw", [("speak_up", "loud"), ("quiet_hours", "late"), ("big_day", "-3"), ("guardrails", "maybe"),
                                    ("model_chat", "gpt-5"), ("big_day", "5\nEDWARD_GUARDRAILS=on"), ("backup_model", "a/b\nX=1")])
async def test_a_value_it_does_not_take_changes_nothing(id, raw, dotenv):
    before = dotenv.read_text()
    with pytest.raises(sw.BadValue, match="takes"):
        await sw.change(id, raw)
    assert dotenv.read_text() == before


async def test_pings_start_and_stop_with_their_switch(monkeypatch):
    from services.pings import hooks

    done = []

    async def start():
        done.append("start")

    async def stop():
        done.append("stop")

    monkeypatch.setattr(hooks, "start", start)
    monkeypatch.setattr(hooks, "stop", stop)
    await sw.change("pings", False)
    await sw.change("pings", True)
    assert done == ["stop", "start"]


def test_the_defaults_are_the_codes_own():
    """An unset switch says what the code does when it is unset."""
    from services import expression_service, llm_spend, prep_look, spend_watch, wake_floor
    from services.owner_channel import channel
    from services.pings import hooks

    said = {s.id: sw.value_of(s) for s in sw.SWITCHES}
    assert said["speak_up"] == noticing_service.mode()
    assert said["where"] == channel()
    assert said["failover"] == llm_spend.failover_mode()
    assert float(said["free_time"]) == wake_floor.floor_hours()
    assert float(said["redraw"]) == expression_service.novelty_hours()
    assert float(said["big_day"]) == spend_watch.pace_line()
    assert tuple(float(v) for v in said["credit_warn"].split(",")) == spend_watch.credit_floors()
    assert (said["pings"] == "on") == hooks.enabled() and (said["prepare"] == "on") == prep_look.enabled()


def test_every_switch_is_a_variable_the_code_reads():
    code = "\n".join(p.read_text() for d in ("services", "routers") for p in (REPO / "backend" / d).rglob("*.py")
                     if p.name != "switches_service.py")
    for s in sw.SWITCHES:
        name = "EDWARD_CLAUDE_" if s.env.startswith("EDWARD_CLAUDE_") else s.env
        assert f'"{name}' in code, s.env


def test_every_panel_has_one_row_and_every_id_is_its_own():
    index = (REPO / "frontend/components/settings/settingsIndex.ts").read_text()
    slugs = re.findall(r'\{ slug: "([^"]+)"', index)
    assert sorted(row[1] for row in sw.LINKS) == sorted(slugs)
    ids = [s.id for s in sw.SWITCHES] + [row[0] for row in sw.LISTENERS] + [row[1] for row in sw.LINKS]
    assert len(ids) == len(set(ids))
    assert {s.section for s in sw.SWITCHES} | {row[0] for row in sw.LINKS} == set(sw.SECTION_IDS)
    for s in sw.SECTIONS:
        assert not s.lead or sw.BY_ID[s.lead].section == s.id
    for s in sw.SWITCHES:
        assert not s.under or sw.BY_ID[s.under].section == s.section


async def test_the_page_still_draws_when_a_source_is_down(monkeypatch):
    async def down():
        raise RuntimeError("no database")

    monkeypatch.setattr(sw, "_listening", down)
    monkeypatch.setattr(sw, "_credit", down)
    monkeypatch.setattr(sw, "_lately", lambda _: down())
    page = await sw.board()
    rows = {r["id"]: r for s in page["sections"] for r in s["rows"]}
    assert rows["usage"]["shown"] == "" and rows["usage"]["link"] == "/settings/usage"
    assert "listen_messages" not in rows and rows["quiet_hours"]["value"] == "22-7"
    assert page["credit"] is None and page["lately"] == []
    said = {s["id"]: s["shown"] for s in page["sections"]}
    assert said["quiet"] == "10 pm to 7 am" and said["messages"] == said["money"] == ""


def test_a_closed_section_says_its_value(monkeypatch):
    every = {field: True for _, field, _, _ in sw.LISTENERS}
    assert sw.section_shown("messages", listening=every) == "All on"
    assert sw.section_shown("messages", listening={**every, "email_enabled": False}) == "2 on"
    assert sw.section_shown("messages", listening=dict.fromkeys(every, False)) == "Off"
    assert sw.section_shown("money", credit={"left": 84.4, "of": 200}) == "$84 left"
    monkeypatch.setenv("EDWARD_PROACTIVITY", "shadow")
    monkeypatch.setenv("EDWARD_WAKE_FLOOR_HOURS", "4")
    assert [sw.section_shown(i) for i in ("notifications", "models", "memory", "background", "skills")] == [
        "Silent", "Sonnet 5.6", "Fading on", "Every 4 h", "Strict"]
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")
    assert sw.section_shown("skills", skills="10 on") == "10 on"
    free = sw.row(sw.BY_ID["free_time"])
    assert [o["value"] for o in free["options"]] == ["2", "3", "4", "6", "12", "24"], "his own value stands in order"


def test_what_changed_lately_can_be_put_back_only_while_it_holds():
    def event(id, was, now, by="owner"):
        return {"id": id, "by": by, "at": "2026-12-31T20:00:00Z", "detail": {"from": was, "to": now}}

    rows = sw.lately_rows(
        [event("redraw", "3", "6", "edward"), event("redraw", "12", "3"), event("listen_mail", "on", "off"),
         event("listen_gmail", "", "on"), event("retired", "a", "b"), event("quiet_hours", "21-8", None), event("fade", "on", "hold")],
        {"redraw": "6", "listen_mail": "off", "quiet_hours": "22-7", "fade": "on"})
    assert [(r["id"], r["who"], r["from_shown"], r["to_shown"], r["undo"]) for r in rows] == [
        ("redraw", "edward", "Every 3 hours", "Every 6 hours", True),
        ("listen_mail", "owner", "On", "Off", True), ("quiet_hours", "owner", "9 pm to 8 am", "10 pm to 7 am", True),
        ("fade", "owner", "On", "Off", False)]


@pytest.mark.integration
async def test_listening_is_a_switch_too(clean_db, monkeypatch):
    from services.heartbeat import listener_imessage

    done = []

    async def start(*_):
        done.append("start")

    monkeypatch.setattr(listener_imessage, "start_imessage_listener", start)
    row = await sw.change("listen_messages", True)
    assert row["on"] and done == ["start"]
    assert row["section"] == "messages" and row["section_shown"]
    assert next(r for s in (await sw.board())["sections"] for r in s["rows"] if r["id"] == "listen_messages")["on"]

    out = await sw.change("speak_up", "shadow", by="edward")
    assert out["section_shown"] == "Silent"
    assert [(c["id"], c["who"], c["undo"]) for c in out["lately"]] == [("speak_up", "edward", True), ("listen_messages", "owner", True)]
    assert "you: Proactive messages from Only when you ask to Notice, but don't say" in sw.text(await sw.board())


# ---- his own way to them -----------------------------------------------------------

def _client(host="127.0.0.1"):
    from fastapi import FastAPI

    from routers import settings

    app = FastAPI()
    app.include_router(settings.router, prefix="/api")
    return AsyncClient(transport=ASGITransport(app=app, client=(host, 1)), base_url="http://test")


async def test_only_a_program_on_the_mini_uses_his_route():
    body = {"id": "speak_up", "value": "notice"}
    async with _client() as c:
        for headers in ({"origin": "http://evil.example"}, {"x-forwarded-for": "1.2.3.4"}, {"sec-fetch-site": "cross-site"}):
            assert (await c.post("/api/settings/own", json=body, headers=headers)).status_code == 403
        assert "EDWARD_PROACTIVITY" not in os.environ
        assert (await c.post("/api/settings/own", json=body)).json()["shown"] == "When it matters"
        assert (await c.post("/api/settings/own", json={"id": "nope"})).status_code == 404
        bad = await c.patch("/api/settings/board", json={"id": "speak_up", "value": "loud"})
        assert bad.status_code == 400 and "off, shadow, notice" in bad.json()["detail"]
    async with _client("192.168.1.9") as c:
        assert (await c.get("/api/settings/own")).status_code == 403


def test_a_word_finds_a_switch_by_its_older_names():
    page = {"sections": [
        {"title": "Notifications", "rows": [{**sw.row(s), "kind": s.kind} for s in sw.SWITCHES if s.section == "notifications"]},
        {"title": "Skills and permissions", "rows": [sw.row(sw.BY_ID["guardrails"])]}], "lately": []}

    def found(ask):
        return [line.split()[0] for line in sw.text(page, ask).splitlines() if line.startswith("  ")]

    assert found("speaking up on my own") == ["speak_up"]
    assert found("hold me to fixed rules") == ["guardrails"]
    assert "speak_up" in found("SPEAK")
    assert found("zebra") == [] and sw.text(page, "zebra") == ""
    assert sw.text(page, "notifications").splitlines()[0] == "Notifications"
    assert sw.text(page).count("\n  ") == sum(len(s["rows"]) for s in page["sections"])


def test_the_command_lists_and_sets(tmp_path):
    got, asks = [], []

    class Backend(BaseHTTPRequestHandler):
        def _say(self, code, body):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self):
            asks.append(self.path)
            self._say(200, "" if "nope" in self.path else "  quiet_hours = 22-7")

        def do_POST(self):
            item = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            got.append(item)
            if item["id"] == "nope":
                self._say(404, '{"detail": "there is no setting called nope"}')
            else:
                self._say(200, '{"title": "Quiet hours", "shown": "9 pm to 8 am"}')

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Backend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cli = tmp_path / "bin" / "edward"
    cli.parent.mkdir()
    cli.write_text(loops_seed.CLI_TEXT)
    env = {**os.environ, "EDWARD_SETTINGS_URL": f"http://127.0.0.1:{server.server_port}/"}

    def run(*args):
        return subprocess.run([sys.executable, str(cli), *args], env=env, capture_output=True, text=True, timeout=30)

    try:
        assert run("settings", "quiet").stdout == "  quiet_hours = 22-7\n"
        run("settings", "speaking", "up")
        run("settings")
        assert asks == ["/?word=quiet", "/?word=speaking+up", "/"]
        assert run("settings", "nope").stdout == "nothing about nope\n"
        assert run("set", "quiet_hours", "21-8").stdout == "Quiet hours: 9 pm to 8 am\n"
        run("set", "quiet_hours", "default")
        bad = run("set", "nope", "1")
    finally:
        server.shutdown()
    assert got[:2] == [{"id": "quiet_hours", "value": "21-8"}, {"id": "quiet_hours", "value": None}]
    assert bad.returncode == 1 and "no setting called nope" in bad.stderr
