"""Widget facts and riddles: never a repeat, never a leaked answer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services import expression_service as es
from services import widget_cards as wc
from tests.test_expression_service import _signals

UTC = timezone.utc


def _card(at, kind, title, *, answer=None, answered_at=None, source="pulse", note=""):
    return {"id": hash((at, title)) % 100000, "at": at, "kind": kind, "title": title, "note": note,
            "spark": None, "answer": answer, "answered_at": answered_at, "source": source}


def _production_history():
    """A slice of the real history, oldest first."""
    return [
        _card(datetime(2026, 10, 28, 1, 0, tzinfo=UTC), "answer", "a keyboard", source="backfill"),
        _card(datetime(2026, 10, 29, 5, 15, tzinfo=UTC), "answer", "footsteps", source="backfill"),
        _card(datetime(2026, 11, 1, 13, 0, tzinfo=UTC), "riddle", "candle riddle", source="backfill"),
        _card(datetime(2026, 11, 4, 0, 0, tzinfo=UTC), "word", "crepuscular", source="backfill"),
        _card(datetime(2026, 11, 14, 16, 15, tzinfo=UTC), "word", "petrichor, rain due after 3"),
        _card(datetime(2026, 11, 17, 6, 0, tzinfo=UTC), "fact", "earth travels 2.57 million km Tuesday, asleep"),
        _card(datetime(2026, 11, 24, 13, 0, tzinfo=UTC), "word", "tsundoku, japanese, buying books and letting the"),
        _card(datetime(2026, 12, 12, 9, 2, tzinfo=UTC), "history", "Sat 6:00 AM: Dec 12, 1901, Marconi hears three d"),
        _card(datetime(2026, 12, 18, 22, 45, tzinfo=UTC), "fact", "Fri 4:45 PM: the geese gone south for"),
    ]


# ---- (a) the shown ledger in the pack -----------------------------------------------------

@pytest.mark.unit
class TestAlreadyShown:
    def test_a_riddle_from_45_days_ago_is_listed_by_its_answer(self):
        now = datetime(2026, 12, 16, 17, 55, tzinfo=UTC)
        text = "\n".join(wc.shown_lines(_production_history(), now))
        assert "Already shown" in text
        assert "candle" in text, text
        assert "keyboard" in text and "footsteps" in text, text

    def test_a_word_at_the_edge_of_the_four_week_window_is_listed(self):
        # Dec 12 13:00 is 27.9 days after Nov 14: the digest's word line names five subjects of a busy month
        # ("+3 more") and a day later none at all — the 90-day list always has it.
        now = datetime(2026, 12, 12, 13, 0, tzinfo=UTC)
        assert "petrichor" in "\n".join(wc.shown_lines(_production_history(), now))
        later = now + timedelta(days=1)
        assert "petrichor" not in "\n".join(wc.history_lines(_production_history(), later))
        assert "petrichor" in "\n".join(wc.shown_lines(_production_history(), later))

    def test_nothing_older_than_90_days(self):
        now = datetime(2026, 12, 12, 13, 0, tzinfo=UTC)
        old = [_card(now - timedelta(days=120), "word", "sonder")]
        assert "sonder" not in "\n".join(wc.shown_lines(old + _production_history(), now))

    def test_it_is_bounded(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        many = [_card(now - timedelta(hours=3 * i), ("word", "fact", "riddle", "history")[i % 4],
                      f"subject number {i} zebra{i}", answer=f"thing{i}" if i % 4 == 2 else None)
                for i in range(600)][::-1]
        lines = wc.shown_lines(many, now)
        assert len("\n".join(lines)) <= wc.MAX_SHOWN_CHARS

    def test_the_next_pack_carries_it(self):
        s = _signals(widget_cards=_production_history())
        s.now = datetime(2026, 12, 12, 13, 0, tzinfo=UTC)
        t = es.build_pulse_trigger(s, sparks=[("word", "a word")])
        assert "Already shown" in t and "petrichor" in t

    def test_never_in_signal_parts(self):
        assert es.signal_parts(_signals()) == es.signal_parts(_signals(widget_cards=_production_history()))


# ---- (a) a near-repeat is a fact on the result --------------------------------------------

@pytest.mark.unit
class TestNearRepeat:
    def test_petrichor_again_is_named(self):
        now = datetime(2026, 12, 12, 13, 0, tzinfo=UTC)
        fact = wc.near_repeat(_production_history(), kind="word", title="Sat 7:00 AM: word, petrichor (the smell of rain",
                              answer=None, text="<h1>petrichor</h1><p>the smell of rain on dry ground</p>", now=now)
        assert fact and "petrichor" in fact and "Nov 14" in fact, fact

    def test_the_earth_again_is_named(self):
        now = datetime(2026, 12, 17, 19, 0, tzinfo=UTC)
        fact = wc.near_repeat(_production_history(), kind="travel", title="Thu 1 PM: Earth since midnight, about 1.4 millio",
                              answer=None, text="<p>Since midnight the Earth has travelled about 1.4 million km "
                                                "around the Sun.</p>", now=now)
        assert fact and "Nov 17" in fact, fact

    def test_the_candle_riddle_again_is_named_by_its_answer(self):
        now = datetime(2026, 12, 16, 18, 0, tzinfo=UTC)
        fact = wc.near_repeat(_production_history(), kind="riddle", title="Riddle, Wed noon: what gets shorter the more you",
                              answer="candle", text="<p>What gets shorter the more you use it?</p>", now=now)
        assert fact and "candle" in fact.lower() and "Nov 1" in fact, fact

    def test_something_new_is_not_flagged(self):
        now = datetime(2026, 12, 19, 19, 15, tzinfo=UTC)
        assert wc.near_repeat(_production_history(), kind="word", title="a word from Yaghan, mamihlapinatapai",
                              answer=None, text="<p>mamihlapinatapai</p>", now=now) is None

    def test_a_fix_within_minutes_is_not_a_repeat(self):
        now = datetime(2026, 11, 14, 16, 20, tzinfo=UTC)
        cards = [c for c in _production_history() if c["at"] <= now]
        assert wc.near_repeat(cards, kind="word", title="petrichor, rain due after 3pm", answer=None,
                              text="<p>petrichor</p>", now=now) is None


# ---- (b) the riddle's answer: hidden, revealable, never leaked ----------------------------

@pytest.mark.unit
class TestHiddenAnswer:
    def test_the_open_riddle_is_the_hidden_field(self):
        now = datetime(2026, 12, 16, 20, 0, tzinfo=UTC)
        cards = _production_history() + [
            _card(datetime(2026, 12, 16, 18, 0, tzinfo=UTC), "riddle", "what gets shorter the more you use it",
                  answer="candle")]
        got = wc.hidden_riddle(cards, now)
        assert got and got["answer"] == "candle" and "shorter" in got["question"]

    def test_none_once_revealed_or_from_the_ledger(self):
        now = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
        cards = _production_history() + [
            _card(datetime(2026, 12, 16, 18, 0, tzinfo=UTC), "riddle", "what gets shorter", answer="candle",
                  answered_at=datetime(2026, 12, 17, 9, 2, tzinfo=UTC))]
        assert wc.hidden_riddle(cards, now) is None

    def test_the_answer_is_scrubbed_from_a_visible_line(self):
        out = wc.scrub_answer("A riddle at noon; the answer, a candle, is owed tomorrow.", "a candle")
        assert "candle" not in out.lower()
        assert wc.scrub_answer("Three solstice countdowns is one too many.", "candle") == \
            "Three solstice countdowns is one too many."


@pytest.fixture
def drawing(monkeypatch):
    import services.toolset.skills as sk
    from services import widget_card_store as store
    from services import widget_picture as wp

    drawn, kept = [], []

    async def on(skill_id):
        return True

    async def fake_set(html, note="", sections=None):
        drawn.append((html, sections))
        return {"note": note, "bytes": 2048}

    async def fake_record(**kw):
        kept.append(kw)
        return {"kind": wc.kind_of(kw.get("kind"), kw.get("note") or ""),
                "repeat": "You drew something close before: word “petrichor, rain due after 3” on Nov 14."}

    monkeypatch.setattr(sk, "skill_enabled", on)
    monkeypatch.setattr(wp, "set_picture", fake_set)
    monkeypatch.setattr(store, "record_card", fake_record)
    return drawn, kept


@pytest.mark.unit
class TestTheTool:
    async def test_a_repeat_is_a_fact_on_the_result_and_the_card_is_up(self, drawing):
        from services.toolset import screen as SC

        drawn, _kept = drawing
        out = await SC.screen_impl(action="widget_picture", body="<h1>petrichor</h1>", why="a word", kind="word",
                                   title="petrichor")
        assert len(drawn) == 1
        assert "petrichor, rain due after 3" in out and "Nov 14" in out, out

    async def test_the_answer_in_the_sections_over_a_picture_is_caught(self, drawing):
        from services.toolset import screen as SC
        from services.toolset.result import ToolFailure

        drawn, _kept = drawing
        with pytest.raises(ToolFailure) as err:
            await SC.screen_impl(action="widget_picture", body="<p>What gets shorter the more you use it?</p>",
                                 why="a riddle", kind="riddle", line="candle",
                                 sections=[{"type": "text", "content": "Answer: a candle"}])
        assert "candle" in str(err.value)
        assert drawn == []


# ---- the store: one riddle, one reveal; the repeat fact -----------------------------------

@pytest.fixture
async def cards_db(clean_db):
    from services import widget_card_store as store

    store.reset_for_tests()
    yield store
    store.reset_for_tests()


@pytest.mark.integration
class TestStore:
    async def test_a_riddle_redrawn_hours_later_is_still_one_riddle(self, cards_db, monkeypatch):
        """A riddle redrawn later is one riddle with one reveal."""
        store = cards_db
        clock = {"now": datetime(2026, 12, 16, 18, 0)}
        monkeypatch.setattr(store, "_now", lambda: clock["now"])
        await store.record_card(note="A riddle at noon; the answer is owed tomorrow.", kind="riddle",
                                title="Riddle, Wed noon: what gets shorter the more you", answer="candle",
                                source="pulse", text="<p>What gets shorter the more you use it?</p>")
        clock["now"] += timedelta(hours=6, minutes=30)
        again = await store.record_card(note="Redrew the riddle for dusk, same question.", kind="riddle",
                                        title="Riddle, Wed evening redraw: same question (what", answer="candle",
                                        source="pulse", text="<p>What gets shorter the more you use it?</p>")
        now = clock["now"].replace(tzinfo=UTC)
        assert len(wc.open_riddles(await store.recent_cards(), now)) == 1
        assert again and "same riddle" in (again.get("repeat") or ""), again
        clock["now"] = datetime(2026, 12, 17, 9, 2)
        await store.record_card(note="Riddle answer: candle.", kind="riddle answer", title="candle",
                                source="pulse", text="<p>candle</p>")
        assert wc.open_riddles(await store.recent_cards(), clock["now"].replace(tzinfo=UTC)) == []

    async def test_one_reveal_closes_every_open_riddle_with_that_answer(self, cards_db, monkeypatch):
        """Rows already in production: two open riddles, answer candle."""
        from services.database import WidgetCardModel, async_session

        store = cards_db
        async with async_session() as session:
            for at in (datetime(2026, 12, 16, 18, 0), datetime(2026, 12, 17, 0, 30)):
                session.add(WidgetCardModel(created_at=at, kind="riddle", title="what gets shorter",
                                            answer="candle", source="pulse"))
            await session.commit()
        monkeypatch.setattr(store, "_now", lambda: datetime(2026, 12, 17, 9, 2))
        await store.record_card(note="Riddle answer: candle.", kind="riddle answer", title="candle", source="pulse",
                                text="<p>candle</p>")
        assert wc.open_riddles(await store.recent_cards(), datetime(2026, 12, 17, 9, 3, tzinfo=UTC)) == []

    async def test_a_repeat_comes_back_as_a_fact(self, cards_db, monkeypatch):
        store = cards_db
        clock = {"now": datetime(2026, 11, 14, 15, 0)}
        monkeypatch.setattr(store, "_now", lambda: clock["now"])
        await store.record_card(note="a word for the rain", kind="word", title="petrichor, rain due after 3",
                                source="pulse", text="<h1>petrichor</h1>")
        clock["now"] = datetime(2026, 12, 12, 13, 0)
        kept = await store.recent_cards()
        assert len(kept) == 1
        again = await store.record_card(note="a word", kind="word", title="Sat 7:00 AM: word, petrichor (the smell of rain",
                                        source="pulse", text="<h1>petrichor</h1><p>the smell of rain</p>")
        assert again and "petrichor" in (again.get("repeat") or "") and "Nov 14" in again["repeat"], again
        assert len(await store.recent_cards()) == 2, "a repeat is still kept: it is a fact, not a refusal"


@pytest.mark.integration
class TestTheRoute:
    async def _get(self):
        from httpx import ASGITransport, AsyncClient
        from main import app
        from services import widget_service as ws

        token = await ws.get_or_create_token()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            return await client.get(f"/api/widget?token={token}")

    async def test_the_answer_is_hidden_from_what_shows_and_present_where_it_is_hidden(self, cards_db):
        from services import widget_service as ws

        store = cards_db
        await ws.store_widget_picture("<p>What gets shorter the more you use it?</p>", b"\x89PNG0000",
                                      "A riddle at noon; the answer, a candle, is owed tomorrow.",
                                      [{"type": "text", "content": "Tap for the answer"}])
        await store.record_card(note="A riddle at noon.", kind="riddle", title="what gets shorter the more you use it",
                                answer="a candle", source="pulse", text="<p>What gets shorter the more you use it?</p>")
        r = await self._get()
        assert r.status_code == 200, r.text
        body = r.json()
        visible = " ".join([body.get("title") or "", body.get("subtitle") or "", (body.get("picture") or {}).get("note", ""),
                            " ".join(str(s) for s in body.get("sections") or [])])
        assert "candle" not in visible.lower(), visible
        assert body["riddle"]["answer"] == "a candle"
        assert "shorter" in body["riddle"]["question"]

    async def test_no_riddle_no_hidden_field(self, cards_db):
        r = await self._get()
        assert r.status_code == 200, r.text
        assert r.json().get("riddle") is None
