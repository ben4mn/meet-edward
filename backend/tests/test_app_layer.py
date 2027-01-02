"""Edward's changes to the app Ellis sees him in."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from httpx import ASGITransport, AsyncClient

from services import app_layer, own_rules

PIECE = '<!-- on: /today, /chat/; after: section[aria-label="For you"] -->\n<p>hi</p>'


@pytest.fixture
def app_home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("EDWARD_APP_LAYER", raising=False)
    root = tmp_path / "home" / "app"
    root.mkdir(parents=True)
    return root


def test_the_first_comment_says_where_a_file_goes():
    piece = app_layer.parse("count.html", PIECE)
    assert (piece["on"], piece["place"], piece["at"]) == (["/today", "/chat"], "after", 'section[aria-label="For you"]')
    assert app_layer.parse("a.css", "/* on: /today */ h1 { color: red }")["on"] == ["/today"]
    assert app_layer.parse("a.css", "h1 { color: red }")["on"] == []
    assert app_layer.shown_on(["/today"], "/today/x") and not app_layer.shown_on(["/today"], "/todayish")


def test_the_app_gets_what_he_saved_and_nothing_else(app_home, monkeypatch, tmp_path):
    empty = app_layer.layer()
    assert empty["items"] == []
    (app_home / "calm.css").write_text("h1 { color: red }")
    (app_home / "count.html").write_text(PIECE)
    (app_home / "lost.html").write_text("<p>no place</p>")
    (app_home / "notes.txt").write_text("x")
    (app_home / "big.css").write_text("x" * (app_layer.MAX_BYTES + 1))
    (tmp_path / "outside.css").write_text("x")
    (app_home / "link.css").symlink_to(tmp_path / "outside.css")
    now = app_layer.layer()
    assert [i["name"] for i in now["items"]] == ["calm.css", "count.html"] and now["version"] != empty["version"]
    assert "NOT SHOWN" in app_layer.listing()
    monkeypatch.setenv("EDWARD_APP_LAYER", "off")
    assert app_layer.layer() == empty and "OFF" in app_layer.listing()


async def test_every_version_is_kept_and_undo_goes_back_to_nothing(clean_db, app_home):
    own_rules._live.clear()
    (app_home / "calm.css").write_text("one")
    await own_rules.sweep()
    (app_home / "calm.css").write_text("two")
    await own_rules.change("app:calm.css", why="too loud", undo=True)
    assert (app_home / "calm.css").read_text() == "one"
    assert "too loud" in await own_rules.history("app:calm.css")
    said = await own_rules.change("app:new.css", why="calmer", new_text="three")
    assert (app_home / "new.css").read_text() == "three" and "seconds" in said["live"]
    await own_rules.change("app:new.css", why="no", undo=True)
    assert not (app_home / "new.css").exists()
    await own_rules.change("app:new.css", why="yes after all", undo=True)
    assert (app_home / "new.css").read_text() == "three"
    for bad in ("app:../x.css", "app:x.js"):
        with pytest.raises(own_rules.BadRule):
            await own_rules.change(bad, why="w", new_text="x")


async def test_the_routes(app_home, monkeypatch):
    from main import app
    from services import auth_service

    (app_home / "calm.css").write_text("h1 { color: red }")

    async def configured(*a, **k):
        return True

    monkeypatch.setattr(auth_service, "is_password_configured", configured)
    monkeypatch.setattr(auth_service, "is_password_configured_cached", lambda: True)
    async with AsyncClient(transport=ASGITransport(app=app, client=("127.0.0.1", 1)), base_url="http://localhost:8000") as c:
        assert (await c.get("/api/app/layer")).status_code == 401
        c.cookies.set("edward_token", auth_service.create_access_token())
        got = (await c.get("/api/app/layer")).json()
        assert got["items"][0]["text"] == "h1 { color: red }"
        assert (await c.get("/api/app/layer", params={"have": got["version"]})).json() == {"version": got["version"]}
        assert "calm.css" in (await c.get("/api/app/own")).text
        outside = {"cf-connecting-ip": "1.2.3.4"}
        assert (await c.get("/api/app/own", headers=outside)).status_code == 403
        assert (await c.post("/api/app/see", json={}, headers=outside)).status_code == 403
        assert (await c.post("/api/app/see", json={"page": "//evil.example"})).status_code == 400
        assert (await c.post("/api/app/see", json={"base": "https://evil.example"})).status_code == 400


class _Route:
    def __init__(self, url, method="GET"):
        self.request, self.did = type("R", (), {"url": url, "method": method})(), []

    async def fulfill(self, **k):
        self.did.append(("fulfill", k))

    async def continue_(self, **k):
        self.did.append(("continue", k))


async def test_a_look_changes_nothing(monkeypatch):
    from services import headless_browser as hb

    outside = []

    async def guard(route, request=None):
        outside.append(route.request.url)

    monkeypatch.setattr(hb, "_route_guard", guard)

    async def ask(url, method="GET", draft=None):
        route = _Route(url, method)
        await app_layer._only_read(route, app_layer.APP_URL, draft)
        return route.did

    assert (await ask("http://localhost:3000/api/presence/beacon", "POST"))[0][1]["status"] == 204
    assert await ask("http://localhost:3000/api/today") == [("continue", {})]
    assert await ask("http://localhost:3000/api/greeting/stream?fresh=1") == [
        ("continue", {"url": "http://localhost:3000/api/greeting/stream"})]
    draft = {"version": "d", "items": []}
    assert json.loads((await ask("http://localhost:3000/api/app/layer", draft=draft))[0][1]["body"]) == draft
    assert await ask("http://localhost:5432/x") == [] and outside == ["http://localhost:5432/x"]


def test_his_command(tmp_path):
    """``edward app``: what each form asks the backend."""
    from services.loops_seed import CLI_TEXT

    cli = tmp_path / "bin" / "edward"
    cli.parent.mkdir()
    cli.write_text(CLI_TEXT.replace('if __name__ == "__main__":', '''def settings(change=None, url=None):
    print("ASKED", url.split("/api/")[1], json.dumps(change))
    return "{}"


if __name__ == "__main__":'''))

    def run(*args):
        return subprocess.run([sys.executable, str(cli), "app", *args], capture_output=True, text=True)

    assert "ASKED app/own null" in run().stdout
    seen = run("see", "/chat", "--phone", "--draft", str(tmp_path)).stdout
    assert "ASKED app/see" in seen and '"size": "phone"' in seen and '"page": "/chat"' in seen and str(tmp_path) in seen
    undo = run("undo", "calm.css", "--why", "no").stdout
    assert "ASKED rules/own" in undo and '"rule": "app:calm.css"' in undo and '"undo": true' in undo
    assert "history=True" in run("history").stdout
    assert run("undo", "calm.css").returncode == 2


def test_a_change_that_came_off_on_a_device_is_said_until_he_changes_it(app_home):
    (app_home / "bad.css").write_text("body * { display: none }")
    now = app_layer.layer()["version"]
    assert not app_layer.note_trouble("an older one", "hid") and app_layer.trouble() is None
    assert app_layer.note_trouble(now, "froze")
    assert "TAKEN OFF by Ellis's app: the app froze" in app_layer.listing()
    assert app_layer.layer()["version"] == now  # Its own note is no change
    (app_home / "bad.css").unlink()
    assert "TAKEN OFF" not in app_layer.listing()
