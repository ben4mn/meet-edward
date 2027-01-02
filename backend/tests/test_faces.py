"""The face Edward puts on when he wants to."""

from datetime import datetime, timedelta, timezone

import pytest

from services import faces_service as faces
from services import moves_service, one_edward, shapes_service
from services.toolset import policy as policy_mod
from services.toolset import screen as screen_tool
from services.toolset.result import ToolFailure

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(shapes_service, "folder", lambda: tmp_path / "shapes")
    monkeypatch.setattr(screen_tool, "_show_macs", lambda: None)


async def body(action, **kw):
    return await screen_tool.screen_impl(action, screen="body", **kw)


@pytest.mark.parametrize("his, engine", [
    ("Shy", "shy"), ("proud and a bit shy", "proud + shy 40%"), ("curious 40% + happy", "curious 40% + happy"),
    ("love .3, grin", "love 30% + grin"), ("confused", "puzzled"), ("happy 250%", "happy 100%"),
])
def test_his_words_for_a_face(his, engine):
    assert faces.words(his) == engine
    assert faces.words(engine) == engine


def test_his_own_numbers():
    assert faces.parse('{"of": "glad", "browR": 1, "lidL": 0.4}') == {"of": "happy", "browR": 1.0, "lidL": 0.4}
    for bad in ({"nose": 1}, {"browR": "up"}, {"lid": True}, {"open": float("nan")}, {}, "{oops", "", "purple", "happy!!"):
        with pytest.raises(faces.FaceError):
            faces.parse(bad)


@pytest.mark.asyncio
async def test_every_screen_and_every_run_hears_it_until_it_lapses():
    assert moves_service.for_screens() is None and faces.line() == ""
    out = await body("face", line="proud + shy", seconds=600, why="Ellis liked it")
    assert "Your face is proud + shy" in out and "Ellis liked it" in out
    on = moves_service.for_screens()
    assert on["moves"] == [] and on["face"]["show"] == "proud + shy" and 595 <= on["face"]["left_s"] <= 600
    assert "proud + shy" in one_edward._look() and "proud + shy" in moves_service.line()
    await body("move", line="wave (delighted), dance")
    on = moves_service.for_screens()
    assert on["moves"] == ["wave:delighted", "dance"] and on["face"]["show"] == "proud + shy"
    assert "wave (delighted), dance, once" in moves_service.line()
    assert faces.current(datetime.now(timezone.utc) + timedelta(seconds=601)) is None
    assert "follows what you do" in await body("face", line="own")
    assert moves_service.for_screens()["face"] is None


@pytest.mark.asyncio
async def test_he_can_see_it_first_and_a_dry_run_changes_nothing(monkeypatch):
    seen = []

    async def picture(shape, face=None):
        seen.append((shape, face))
        return b"png", []

    async def small(png):
        return png, "image/png", ""  # What model_image gives: bytes, their type, a note

    from services.toolset import look
    monkeypatch.setattr(shapes_service, "picture", picture)
    monkeypatch.setattr(look, "model_image", small)
    text, image = await body("try", line="skeptical")
    assert seen == [(None, "skeptical")] and "Only you" in text["text"] and image
    with policy_mod.policy_scope(policy_mod.TurnPolicy(source="test", dry_run_outward=True)):
        assert "[dry run]" in await body("face", line="happy")
    with pytest.raises(ToolFailure, match="no face called 'spicy'.*skeptical"):
        await body("face", line="spicy")
    with pytest.raises(ToolFailure, match="no face called"):
        await body("move", line="wave (spicy)")
    assert faces.for_screens() is None


def test_moves_with_a_mixed_face_stay_one_move():
    assert moves_service.parse("wave (proud, shy) then sit") == ["wave:proud + shy", "sit"]


def test_a_broken_file_is_no_face():
    for bad in ({}, {"id": "a", "face": 3}, {"id": "a", "face": "happy", "at": "x", "until": "y"}):
        shapes_service._write(faces._path(), bad)
        assert faces.current() is None
