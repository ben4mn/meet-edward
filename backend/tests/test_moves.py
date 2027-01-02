"""What Edward asks his body to do."""

from datetime import datetime, timedelta, timezone

import pytest

from services import moves_service as moves
from services import one_edward, shapes_service, wake_state
from services.toolset import policy as policy_mod
from services.toolset import screen as screen_tool
from services.toolset.result import ToolFailure

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(shapes_service, "folder", lambda: tmp_path / "shapes")


async def body(action, **kw):
    return await screen_tool.screen_impl(action, screen="body", **kw)


def test_his_words_for_moves():
    assert moves.parse("walk to the left, dance then a wave") == ["left", "dance", "wave"]
    assert moves.parse("center; jump") == ["middle", "joyhop"]
    with pytest.raises(moves.MoveError, match="no move called 'backflip'.*sneeze"):
        moves.parse("dance, backflip")


@pytest.mark.asyncio
async def test_left_alone_he_stands_and_every_screen_hears_what_he_picks():
    assert moves.for_screens() is None and "standing in one place" in moves.line()
    assert one_edward._look() == ""
    out = await body("move", line="left, dance", why="the news is good")
    assert "left, dance, once" in out and "the news is good" in out
    on = wake_state._moving_now()
    assert on["moves"] == ["left", "dance"] and not on["loop"] and not on["roam"] and on["age_s"] == 0
    assert "left, dance" in one_edward._look()
    assert moves.current(datetime.now(timezone.utc) + timedelta(seconds=moves.ONCE_SECONDS + 1)) is None


@pytest.mark.asyncio
async def test_over_and_over_strolling_and_staying():
    await body("move", line="tune", seconds=600)
    on = moves.for_screens()
    assert on["loop"] and 595 <= on["left_s"] <= 600
    out = await body("roam", seconds=1200)
    assert "strolling about until" in out
    assert moves.for_screens()["roam"] and moves.for_screens()["moves"] == [] and not moves.for_screens()["loop"]
    assert "standing in one place" in await body("stay")
    assert moves.for_screens() is None


@pytest.mark.asyncio
async def test_what_he_cannot_do_is_said_and_a_dry_run_moves_nothing():
    with pytest.raises(ToolFailure, match="needs line"):
        await body("move")
    with pytest.raises(ToolFailure, match="no move called"):
        await body("move", line="cartwheel")
    assert "Moves: look" in await body("list")
    with policy_mod.policy_scope(policy_mod.TurnPolicy(source="test", dry_run_outward=True)):
        assert "[dry run]" in await body("roam")
    assert moves.for_screens() is None


def test_a_broken_file_is_no_move():
    for bad in ({}, {"id": "a", "moves": "dance"}, {"id": "a", "moves": [], "at": "x", "until": "y"}):
        shapes_service._write(moves._path(), bad)
        assert moves.current() is None
