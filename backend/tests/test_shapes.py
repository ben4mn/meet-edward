"""What Edward looks like."""

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from services import shapes_service as shapes
from services import wake_state
from services.toolset import policy as policy_mod
from services.toolset import screen as screen_tool
from services.toolset.result import ToolFailure

pytestmark = pytest.mark.unit

PLANE = {"name": "plane", "parts": [{"kind": "ball", "at": [0, 1, 0], "size": [2, 0.6, 0.6]}]}
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cf"
                    "c0f01f00050001ff89993d1d0000000049454e44ae426082")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(shapes, "folder", lambda: tmp_path / "shapes")

    async def drawn(shape):
        return PNG, []

    async def as_is(raw):
        return raw, "image/png", ""  # As model_image answers: bytes, their type, a note

    from services.toolset import look

    monkeypatch.setattr(shapes, "picture", drawn)
    monkeypatch.setattr(look, "model_image", as_is)
    return tmp_path


async def body(action, **kw):
    return await screen_tool.screen_impl(action, screen="body", **kw)


@pytest.mark.asyncio
async def test_a_shape_he_writes_is_on_every_screen_until_it_lapses():
    out = await body("wear", body=json.dumps(PLANE), seconds=600, why="Ellis asked about his flight")
    assert out[0]["text"].startswith("You are a plane on every screen") and "his flight" in out[0]["text"]
    assert out[1]["type"] == "image"
    on = wake_state._wearing_now()
    assert on["shape"] == PLANE
    later = datetime.now(timezone.utc) + timedelta(seconds=601)
    assert shapes.wearing(later) is None and "yourself" in shapes.line(later)


@pytest.mark.asyncio
async def test_trying_one_shows_only_him():
    out = await body("try", body=PLANE)
    assert "Only you" in out[0]["text"] and out[1]["type"] == "image"
    assert shapes.wearing() is None


@pytest.mark.asyncio
async def test_he_keeps_one_finds_it_by_name_and_takes_it_off():
    await body("wear", body=PLANE)
    assert "my-plane" in await body("keep", title="My plane")
    await body("reset")
    assert shapes.wearing() is None
    await body("wear", title="my plane")
    assert shapes.wearing()["shape"] == PLANE
    assert "my-plane" in await body("list")
    assert "yourself" in await body("wear", title="Pebble") and shapes.wearing() is None


@pytest.mark.asyncio
async def test_a_second_shape_says_what_the_first_was():
    await body("wear", body=PLANE)
    out = await body("wear", title="umbrella")
    assert "You were a plane" in out[0]["text"]


@pytest.mark.asyncio
async def test_no_picture_never_costs_him_the_shape(monkeypatch):
    async def down(shape):
        raise RuntimeError("no browser")

    monkeypatch.setattr(shapes, "picture", down)
    out = await body("wear", body=PLANE)
    assert len(out) == 1 and "No picture" in out[0]["text"] and shapes.wearing()
    with pytest.raises(ToolFailure, match="nothing to see"):
        await body("try", body=PLANE)


@pytest.mark.asyncio
@pytest.mark.parametrize("kw,says", [
    ({"body": "a plane"}, "not JSON"), ({"body": "{}"}, "parts"), ({"title": "zeppelin"}, "Ready-made: drop"), ({}, "needs body"),
])
async def test_what_is_not_a_shape_says_why(kw, says):
    with pytest.raises(ToolFailure, match=says):
        await body("wear", **kw)


@pytest.mark.asyncio
async def test_a_dry_run_changes_nothing():
    token = policy_mod.set_policy(policy_mod.TurnPolicy(source="test", dry_run_outward=True)) if hasattr(policy_mod, "set_policy") else None
    if token is None:
        pytest.skip("no way to set a policy here")
    try:
        assert "[dry run]" in await body("wear", body=PLANE)
    finally:
        policy_mod.reset_policy(token)
    assert shapes.wearing() is None


def test_a_broken_file_is_just_himself(home):
    (home / "shapes").mkdir()
    (home / "shapes" / ".wearing.json").write_text("{half")
    assert shapes.wearing() is None


def test_the_ready_ones_and_the_guide_are_whole():
    for name in shapes.ready():
        assert shapes.find(name)["parts"]
    example = shapes.GUIDE.read_text().split("Example:\n")[1]
    assert shapes.parse(example)["name"] == "teapot"
    assert re.search(r"window\.edward=", shapes.PAGE.read_text())


def test_mind_now_carries_it():
    now = datetime.now(timezone.utc)
    kw = dict(now=now, waking=None, recent=[], next_wake_at=None, approvals_waiting=0, unread_thoughts=0, quota=None, hands=None)
    assert wake_state.compose_now(**kw)["wearing"] is None
    row = shapes.wear(PLANE, by="a chat (abc)")
    assert wake_state.compose_now(**kw, wearing=row)["wearing"] == {"shape": PLANE, "name": "plane", "until": row["until"]}
