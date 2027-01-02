"""What is inside a page's embedded frames: what he is shown, and what goes to the frame and what to the
tab."""

import pytest

from services import browser_ext_service as bx
from services import browser_frames as bf
from services import browser_hands as bh
from services.toolset import browsers

pytestmark = pytest.mark.unit

FORM = {"url": "https://claims.example/form", "title": "Claim form", "text": "Your claim goes in here.",
        "elements": [{"ref": 3, "tag": "input", "type": "text", "text": "Full name"}, {"ref": 4, "tag": "button", "text": "Send"}]}


def page(**kw):
    return {"url": "https://shop.example", "title": "Shop", "text": "Hello",
            "elements": [{"ref": 1, "tag": "button", "text": "Buy"}, {"ref": 2, "tag": "a", "href": "https://x", "text": "Help"}], **kw}


class TestWhatHeReads:
    def test_a_frame_is_its_title_its_place_its_text_and_its_elements(self):
        out = bh.format_page_read(page(frames=[FORM]))
        assert out.index("[2] link Help") < out.index("Embedded frame: Claim form — https://claims.example/form")
        assert "Your claim goes in here.\n[3] input Full name\n[4] button Send" in out

    def test_an_empty_frame_is_left_out_and_one_out_of_reach_is_named(self):
        out = bh.format_page_read(page(frames=[{"url": "https://ads.example/1", "title": "", "text": " ", "elements": []},
                                               {"url": "https://pay.example/x?y", "error": "No frame"}], unread_why=": why"))
        assert "ads.example" not in out
        assert out.endswith("Embedded, but not readable from here: pay.example: why")

    def test_one_that_only_did_not_answer_yet_is_worth_another_look(self):
        out = bh.format_page_read(page(frames=[{"url": "https://pay.example/x", "error": "Chrome extension did not answer cdp in 2s"}]))
        assert out.endswith("Embedded, but not readable from here: pay.example (no answer; read again)")

    def test_a_page_that_is_only_a_frame_does_not_say_nothing_is_there(self):
        out = bh.format_page_read({"url": "u", "title": "t", "text": "", "elements": [], "frames": [FORM]})
        assert "nothing interactive" not in out and "[4] button Send" in out

    def test_frames_share_the_room_the_page_itself_has(self):
        many = [{"ref": n, "tag": "button", "text": f"b{n}"} for n in range(1, 91)]
        out = bh.format_page_read(page(frames=[{"title": "one", "text": "x" * 3000, "elements": many},
                                               {"title": "two", "text": "y" * 3000, "elements": many}]))
        assert out.count("x") >= 3000 and out.count("y") < 1100
        assert out.count(" button b") == bh.MAX_PAGE_ELEMENTS
        assert "… 60 more: find(query) lists them" in out

    def test_a_cut_list_on_the_page_itself_says_so_too(self):
        els = [{"ref": n, "tag": "button", "text": f"b{n}"} for n in range(1, 131)]
        assert "… 10 more: find(query) lists them" in bh.format_page_read({"url": "u", "title": "t", "elements": els})


class Tab:
    """A page whose one frame is another site's: it records who was asked."""

    tab_id = 7

    def __init__(self):
        self.sent = []

    async def sessions(self):
        return {"F1": "S1"}

    async def send(self, method, params=None, *, timeout=None, session_id=None):
        params = params or {}
        self.sent.append((method, session_id, params))
        said = params.get("expression", "")
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 40 + len(params["frameId"])}
        if "data-edward-frames" in said and "JSON.parse" in said:
            return {"result": {"value": self.way}}
        if "data-edward-frame=" in said:
            return {"result": {"value": self.corners.pop(0)}}
        return {"result": {"value": {"x": 5, "y": 6}}}


class TestWhoIsAsked:
    async def test_the_document_is_asked_in_the_frame_and_the_hand_acts_in_the_tab(self):
        tab = Tab()
        tab.way = ["F1", "F22"]                                  # A frame in a frame; the inner one runs with F1
        tab.corners = [{"x": 1, "y": 2}, {"x": 100, "y": 200}]
        inner = await bf.place(tab, 4)
        assert (inner.frame_id, inner.session_id, inner.tab_id, inner.page) == ("F22", "S1", 7, tab)
        assert await bf.corner(inner) == (101, 202)
        tab.sent.clear()
        tab.corners = [{"x": 1, "y": 2}, {"x": 100, "y": 200}]
        await bh._click_ref(inner, 4)
        clicks = [(s, p["x"], p["y"]) for m, s, p in tab.sent if m == "Input.dispatchMouseEvent"]
        assert clicks == [(None, 106, 208)] * 3
        asked = [(s, p.get("contextId")) for m, s, p in tab.sent if m == "Runtime.evaluate"]
        assert asked == [("S1", 43), ("S1", 42), (None, None)]   # The element, its frame in F1, F1 in the page

    async def test_an_element_of_the_page_itself_needs_no_frame(self):
        tab = Tab()
        tab.way = None
        assert await bf.place(tab, 1) is tab
        assert await bf.corner(tab) == (0, 0)

    async def test_a_frame_the_page_took_away_is_gone(self):
        tab = Tab()
        tab.way, tab.corners = ["F1"], [None, None]
        frame = await bf.place(tab, 4)
        assert await bf.gone(frame) and not await bf.gone(tab)
        with pytest.raises(RuntimeError, match="read again"):
            await bh._click_ref(frame, 4)


class Stuck(Tab):
    """The process its frame runs in hangs: Chrome gives up on each question."""

    async def send(self, method, params=None, *, timeout=None, session_id=None):
        self.sent.append((method, session_id, timeout))
        if session_id:
            raise bx.ExtensionUnavailable("Chrome extension did not answer cdp")
        if "querySelectorAll('iframe" in (params or {}).get("expression", ""):
            return {"result": {"objectId": "frames"}}
        return {"Runtime.getProperties": {"result": [{"name": "0", "value": {"objectId": "ad"}}]},
                "DOM.describeNode": {"node": {"frameId": "F1"}},
                "Runtime.callFunctionOn": {"result": {"value": {"url": "https://ads.example/1"}}},
                "Page.createIsolatedWorld": {}}.get(method, {"result": {"value": page()}})


class TestAFrameThatHangs:
    async def test_it_is_asked_once_and_not_for_long(self):
        tab = Stuck()
        got = await bf.read(tab, lambda last: "what is there?")
        assert got["title"] == "Shop" and [f["url"] for f in got["frames"]] == ["https://ads.example/1"]
        assert "did not answer" in got["frames"][0]["error"]
        (patience,) = [timeout for _, session, timeout in tab.sent if session]
        assert patience <= 3

    async def test_a_press_in_one_that_answers_takes_the_time_it_takes(self):
        """The page's own code runs in it."""
        tab = Stuck()
        await bf.FrameTarget(tab, "F1", {"F1": "S1"}).send("Input.dispatchMouseEvent", {"type": "mousePressed"})
        assert tab.sent == [("Input.dispatchMouseEvent", None, None)]

    async def test_a_page_whose_frames_chrome_does_not_name_is_read(self):
        class Mute(Stuck):
            async def sessions(self):
                raise bx.ExtensionUnavailable("Chrome extension did not answer frames")
        assert (await bf.read(Mute(), lambda last: "what is there?"))["title"] == "Shop"

    def test_his_hands_are_not_down_when_a_page_does_not_answer(self, monkeypatch):
        monkeypatch.setenv("EDWARD_CHROME_HANDS", "on")
        slow = bx.ExtensionUnavailable("Chrome extension did not answer cdp in 25s")
        monkeypatch.setattr(bx, "_link", bx.ExtensionLink(None))
        assert "did not answer" in str(browsers._chrome_failure(slow, "read"))
        assert "hands in Chrome are down" not in str(browsers._chrome_failure(slow, "read"))
        monkeypatch.setattr(bx, "_link", None)
        assert "hands in Chrome are down" in str(browsers._chrome_failure(slow, "read"))


class TestTheExtension:
    async def test_a_frames_session_goes_with_the_command(self, monkeypatch):
        asked = []

        async def call(method, params=None, *, timeout=None):
            asked.append((method, params))
            return {"frames": [{"frameId": "F1", "sessionId": "S1"}]}
        monkeypatch.setattr(bx, "call", call)
        link = bx.ExtensionLink(None)
        monkeypatch.setattr(bx, "_link", link)
        tab = bh.ChromeTarget(5)
        assert await tab.sessions() == {} and asked == []            # An extension that was not reloaded
        link.handle_message('{"type": "hello", "version": 3, "tabs": []}')
        assert await tab.sessions() == {"F1": "S1"} and asked == [("frames", {"tabId": 5})]
        await tab.send("DOM.enable", session_id="S1")
        await tab.send("DOM.enable")
        assert [p.get("sessionId") for _, p in asked[1:]] == ["S1", None]

    async def test_an_old_extension_is_named_when_a_frame_is_out_of_reach(self, monkeypatch):
        async def read(page, script):
            return page_with
        page_with = page(frames=[{"url": "https://pay.example/x", "error": "No frame"}])
        monkeypatch.setattr(bf, "read", read)
        monkeypatch.setattr(bx, "_link", bx.ExtensionLink(None))
        assert "chrome://extensions" in await bh.read_page(target=bh.ChromeTarget(5))
        page_with = page(frames=page_with["frames"])
        assert "chrome://extensions" not in await bh.read_page(target=Tab())
