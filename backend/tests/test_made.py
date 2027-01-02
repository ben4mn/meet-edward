"""``/api/made`` — the widget render surface."""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.integration

# An OpenAI-shaped key the secret scanner recognises (split so this file is not itself a leak).
SK = "sk" + "-"
SECRET = SK + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4"


# --------------------------------------------------------------- helpers --

def _html(title: str | None, body: str = "<p>hi</p>") -> str:
    head = f"<title>{title}</title>" if title is not None else ""
    return f"<!doctype html><html><head>{head}</head><body>{body}</body></html>"


def _write(dir_path, name: str, html: str, *, mtime: float | None = None) -> None:
    p = dir_path / name
    p.write_text(html, encoding="utf-8")
    if mtime is not None:
        os.utime(p, (mtime, mtime))


@pytest.fixture
def widgets(tmp_path, monkeypatch):
    """Point ``~/edward-home`` at a temp dir and hand back its widgets dir."""
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
    from services import made_service

    d = made_service.widgets_dir()
    return d


def _app():
    from fastapi import FastAPI
    from middleware.auth import AuthMiddleware
    from routers import made

    app = FastAPI()
    app.include_router(made.router, prefix="/api", tags=["made"])
    app.add_middleware(AuthMiddleware)
    return app


def _client(*, owner: bool = True) -> AsyncClient:
    app = _app()
    cookies = {}
    if owner:
        from services.auth_service import create_access_token

        cookies["edward_token"] = create_access_token()
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t", cookies=cookies)


# ----------------------------------------------------------------- pure --

class TestPure:
    pytestmark = pytest.mark.unit

    def test_widgets_dir_follows_edward_home_and_is_created(self, tmp_path, monkeypatch):
        monkeypatch.setenv("EDWARD_HOME", str(tmp_path))
        from services import made_service

        d = made_service.widgets_dir()
        assert d == (tmp_path / "widgets").resolve()
        assert d.is_dir()

    def test_parse_title_prefers_title_tag_then_falls_back(self):
        from services import made_service

        assert made_service.parse_title(_html("Sunset clock"), "x") == "Sunset clock"
        assert made_service.parse_title(_html(None), "fallback") == "fallback"
        # Whitespace collapsed
        assert made_service.parse_title("<title>  a\n  b  </title>", "x") == "a b"

    def test_resolve_refuses_traversal_and_bad_names(self, widgets):
        from services import made_service

        assert made_service.resolve_widget("../secret.html") is None
        assert made_service.resolve_widget("a/b.html") is None
        assert made_service.resolve_widget("notes.txt") is None
        assert made_service.resolve_widget("..html") is not None  # A legal, odd basename
        # A real file resolves
        _write(widgets, "clock.html", _html("Clock"))
        assert made_service.resolve_widget("clock.html") == (widgets / "clock.html").resolve()

    def test_resolve_refuses_symlink_escaping_the_dir(self, widgets, tmp_path):
        from services import made_service

        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.html").write_text(_html("leak"), encoding="utf-8")
        (widgets / "escape.html").symlink_to(outside / "secret.html")
        assert made_service.resolve_widget("escape.html") is None


# ----------------------------------------------------------------- list --

class TestList:
    async def test_lists_newest_first_with_parsed_titles(self, widgets):
        _write(widgets, "old.html", _html("Older one"), mtime=1_000_000)
        _write(widgets, "new.html", _html("Newer one"), mtime=2_000_000)
        async with _client() as c:
            r = await c.get("/api/made")
        assert r.status_code == 200
        items = r.json()["widgets"]
        assert [w["name"] for w in items] == ["new", "old"]
        assert items[0]["title"] == "Newer one"
        assert items[0]["modified_at"].endswith("Z")
        assert items[0]["size"] > 0

    async def test_title_falls_back_to_name(self, widgets):
        _write(widgets, "untitled.html", _html(None))
        async with _client() as c:
            r = await c.get("/api/made")
        items = r.json()["widgets"]
        assert items[0]["title"] == "untitled"

    async def test_skips_non_html_and_oversized(self, widgets):
        from services import made_service

        _write(widgets, "ok.html", _html("Fine"))
        _write(widgets, "notes.txt", "not a widget")
        _write(widgets, "big.html", "<html>" + ("x" * (made_service.MAX_BYTES + 10)) + "</html>")
        async with _client() as c:
            r = await c.get("/api/made")
        names = {w["name"] for w in r.json()["widgets"]}
        assert names == {"ok"}

    async def test_empty_dir_is_empty_list(self, widgets):
        async with _client() as c:
            r = await c.get("/api/made")
        assert r.status_code == 200
        assert r.json()["widgets"] == []


# ---------------------------------------------------------------- serve --

class TestServe:
    async def test_serves_html_with_csp_and_nosniff(self, widgets):
        _write(widgets, "clock.html", _html("Clock", "<main>tick</main>"))
        async with _client() as c:
            r = await c.get("/api/made/clock.html")
        assert r.status_code == 200
        assert "tick" in r.text
        assert r.headers["content-type"].startswith("text/html")
        csp = r.headers["content-security-policy"]
        assert "default-src 'none'" in csp
        assert r.headers["x-content-type-options"] == "nosniff"

    async def test_serving_redacts_a_secret(self, widgets):
        _write(widgets, "leaky.html", _html("Leaky", f"<pre>{SECRET}</pre>"))
        async with _client() as c:
            r = await c.get("/api/made/leaky.html")
        assert r.status_code == 200
        assert SECRET not in r.text
        assert "[redacted:" in r.text

    async def test_bad_name_is_400(self, widgets):
        async with _client() as c:
            r = await c.get("/api/made/notes.txt")
        assert r.status_code == 400

    async def test_missing_is_404(self, widgets):
        async with _client() as c:
            r = await c.get("/api/made/ghost.html")
        assert r.status_code == 404

    async def test_symlink_escape_is_404(self, widgets, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.html").write_text(_html("leak"), encoding="utf-8")
        (widgets / "escape.html").symlink_to(outside / "secret.html")
        async with _client() as c:
            r = await c.get("/api/made/escape.html")
        assert r.status_code == 404

    async def test_oversized_is_413(self, widgets):
        from services import made_service

        _write(widgets, "big.html", "<html>" + ("x" * (made_service.MAX_BYTES + 10)) + "</html>")
        async with _client() as c:
            r = await c.get("/api/made/big.html")
        assert r.status_code == 413


# --------------------------------------------------------------- delete --

class TestDelete:
    async def test_delete_removes_the_widget(self, widgets):
        _write(widgets, "gone.html", _html("Bye"))
        async with _client() as c:
            r = await c.delete("/api/made/gone.html")
            assert r.status_code == 200
            after = await c.get("/api/made/gone.html")
        assert after.status_code == 404
        assert not (widgets / "gone.html").exists()

    async def test_delete_bad_name_is_400(self, widgets):
        async with _client() as c:
            r = await c.delete("/api/made/notes.txt")
        assert r.status_code == 400


# ----------------------------------------------------------------- auth --

class TestAuth:
    async def test_list_requires_cookie(self, widgets):
        async with _client(owner=False) as c:
            r = await c.get("/api/made")
        assert r.status_code == 401

    async def test_serve_requires_cookie(self, widgets):
        _write(widgets, "clock.html", _html("Clock"))
        async with _client(owner=False) as c:
            r = await c.get("/api/made/clock.html")
        assert r.status_code == 401
