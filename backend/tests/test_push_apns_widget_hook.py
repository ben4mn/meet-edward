"""When what the widget shows changes, the native app is told."""

from __future__ import annotations

import pytest

from services import push_apns, widget_service

pytestmark = pytest.mark.integration


@pytest.fixture
def told(monkeypatch):
    calls = []
    monkeypatch.setattr(push_apns, "widget_changed", lambda fingerprint=None: calls.append(fingerprint))
    return calls


async def test_storing_new_sections_tells_the_native_widget(clean_db, told):
    await widget_service.update_widget_state([{"type": "text", "content": "Vet at 3:40"}], title="Edward")
    assert len(told) == 1 and told[0], "one nudge, with a fingerprint of what was stored"


async def test_the_same_content_has_the_same_fingerprint_and_new_content_a_new_one(clean_db, told):
    """``push_apns`` drops a fingerprint it already sent, so the pulse re-storing an unchanged widget
    spends none of WidgetKit's budget."""
    sections = [{"type": "text", "content": "Vet at 3:40"}]
    await widget_service.update_widget_state(sections, title="Edward")
    await widget_service.update_widget_state(sections, title="Edward")
    await widget_service.update_widget_state([{"type": "text", "content": "Vet moved to 4:10"}], title="Edward")
    assert told[0] == told[1] and told[2] != told[0]


async def test_a_new_picture_tells_the_widget(clean_db, told):
    await widget_service.store_widget_picture("<p>hi</p>", b"\x89PNG-one", "a note", [])
    await widget_service.store_widget_picture("<p>hi</p>", b"\x89PNG-two", "a note", [])
    assert len(told) == 2 and told[0] != told[1], "a redrawn picture is a change"


async def test_a_nudge_that_blows_up_never_reaches_the_write(clean_db, monkeypatch):
    def boom(fingerprint=None):
        raise RuntimeError("apple is on fire")

    monkeypatch.setattr(push_apns, "widget_changed", boom)
    out = await widget_service.update_widget_state([{"type": "text", "content": "still stored"}], title="Edward")
    assert out["sections"] == [{"type": "text", "content": "still stored"}]
    assert (await widget_service.get_widget_state())["sections"][0]["content"] == "still stored"


async def test_with_apns_unset_the_real_hook_starts_nothing(clean_db, monkeypatch):
    started = []
    monkeypatch.setattr(push_apns, "notify_widget_changed", lambda *a, **k: started.append(a))
    await widget_service.update_widget_state([{"type": "text", "content": "x"}], title="Edward")
    assert started == []
