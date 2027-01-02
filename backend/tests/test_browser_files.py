"""Files on a web page, in either browser."""

import os
import time

import pytest

from services import browser_ext_service as bx
from services import browser_files as bf
from services import browser_hands as bh
from services.media import convert, viewer
from services.toolset import browsers as bt
from services.toolset import policy as P
from services.toolset._compat import ToolFailure
from tests.test_browser_tools import call, chrome, headless  # noqa: F401

pytestmark = pytest.mark.unit

HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 40
OWNER = P.TurnPolicy(source="chat", owner_asked=True)
WAKE = P.TurnPolicy(source="mind", may_reach_people=True)
FRIEND = P.TurnPolicy(source="ping", third_party=True, may_reach_people=True)


@pytest.fixture
def turn(monkeypatch):
    def begin(policy):
        monkeypatch.setattr(P, "current_policy", lambda: policy)
    begin(OWNER)
    return begin


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "front.jpg"
    path.write_bytes(b"\xff\xd8\xff-front")
    return str(path)


class TestReady:
    """The copy a page is given."""

    def test_a_copy_under_its_own_name_where_chrome_may_read(self, photo):
        from services.computer import home

        (path,), notes = bf.ready([(photo, "front.jpg")], "image/*")
        assert os.path.basename(path) == "front.jpg" and path != photo and notes == []
        assert path.startswith(str(home.computer_dir()))
        assert open(path, "rb").read() == b"\xff\xd8\xff-front"

    def test_two_photos_may_share_a_name(self, photo):
        paths, _ = bf.ready([(photo, "IMG_1.jpg"), (photo, "IMG_1.jpg")])
        assert len(set(paths)) == 2 and {os.path.basename(p) for p in paths} == {"IMG_1.jpg"}

    @pytest.mark.parametrize("accept, name, jpeg", [
        ("image/*", "IMG_1.jpg", True), ("", "IMG_1.jpg", True), (".pdf,.jpg", "IMG_1.jpg", True),
        ("image/*,image/heic", "IMG_1.heic", False), (".heic", "IMG_1.heic", False)])
    def test_an_iphone_photo_goes_as_a_full_size_jpeg_unless_the_page_wants_heic(self, tmp_path, monkeypatch, accept,
                                                                                name, jpeg):
        src = tmp_path / "x"
        src.write_bytes(HEIC)
        asked = []
        monkeypatch.setattr(convert, "to_jpeg", lambda p, *, max_edge: asked.append(max_edge) or b"\xff\xd8\xffjpeg")
        (path,), notes = bf.ready([(str(src), "IMG_1.heic")], accept)
        assert os.path.basename(path) == name
        assert open(path, "rb").read() == (b"\xff\xd8\xffjpeg" if jpeg else HEIC)
        assert (("IMG_1.heic went as a JPEG" in " ".join(notes)) is jpeg) and bool(asked) is jpeg
        assert all(edge > 20_000 for edge in asked)          # Never scaled down

    def test_a_photo_sips_cannot_read_goes_as_it_is(self, tmp_path, monkeypatch):
        src = tmp_path / "x"
        src.write_bytes(HEIC)
        monkeypatch.setattr(convert, "to_jpeg", lambda p, *, max_edge: None)
        (path,), notes = bf.ready([(str(src), "IMG_1.heic")], "image/jpeg")
        assert path.endswith("IMG_1.heic") and "may turn IMG_1.heic down" in notes[0]

    def test_a_kind_the_page_does_not_ask_for_is_said_not_stopped(self, photo):
        (path,), notes = bf.ready([(photo, "front.jpg")], ".pdf, application/msword")
        assert path and notes == ["the page asks for .pdf, application/msword here, so it may turn front.jpg down"]

    @pytest.mark.parametrize("accept, name, yes", [
        ("", "a.xyz", True), ("image/*", "a.PNG", True), ("image/*", "a.pdf", False), (".PDF", "a.pdf", True),
        ("application/pdf", "a.pdf", True), ("video/*,image/png", "a.jpg", False), ("*/*", "a.xyz", True)])
    def test_accepts(self, accept, name, yes):
        assert bf.accepts(accept, name) is yes

    async def test_a_copy_is_gone_after_a_day_also_when_he_attaches_nothing_more(self, photo, monkeypatch):
        """Copies handed to a page are swept."""
        from services import care_watch, scheduler_service, wake_floor
        from tests.policy_fakes import fake_module

        async def nothing(now=None):
            return {}

        fake_module(monkeypatch, "services.noticing_service", None)
        monkeypatch.setattr(care_watch, "check", nothing)
        monkeypatch.setattr(wake_floor, "check", nothing)
        (old,), _ = bf.ready([(photo, "old.jpg")])
        (new,), _ = bf.ready([(photo, "new.jpg")])
        folder = os.path.dirname(os.path.dirname(old))
        os.utime(folder, (time.time() - 90_000,) * 2)
        assert (await scheduler_service._run_proactive_sweep())["page_files"] == 1
        assert not os.path.exists(folder) and os.path.exists(new)
        assert "page_files" not in await scheduler_service._run_proactive_sweep()    # Nothing to tell


class Page:
    """A target whose one file input answers; ``refuse`` is Chrome's reply to being handed a path."""

    tab_id = 7

    def __init__(self, refuse=None):
        self.refuse, self.sent = refuse, []

    async def send(self, method, params=None, *, timeout=None):
        self.sent.append((method, params or {}))
        if method == "DOM.setFileInputFiles" and self.refuse:
            raise RuntimeError(self.refuse)
        if method == "Runtime.callFunctionOn":
            return {"result": {"value": {"file": True, "accept": "image/*", "multiple": True}}}
        if method == "Runtime.evaluate" and "input[type=file]" in params["expression"]:
            return {"result": {"type": "object", "objectId": "node-1"}}
        return {"result": {"value": {"url": "https://x/sell", "title": "Sell", "ready": "complete", "height": 10}}}


class TestAttachFiles:
    async def test_the_page_is_handed_the_copies(self, photo, monkeypatch):
        monkeypatch.setattr(bh, "SETTLE_MIN_S", 0)
        page = Page()
        out = await bh.attach_files([(photo, "bike.jpg")], ref=3, target=page)
        (sent,) = [p for m, p in page.sent if m == "DOM.setFileInputFiles"]
        assert sent["objectId"] == "node-1" and [os.path.basename(p) for p in sent["files"]] == ["bike.jpg"]
        assert out["attached"] == ["bike.jpg"] and out["url"] == "https://x/sell"

    async def test_a_page_that_stops_answering_is_not_waited_for_twice(self):
        class Tab(Page):
            async def send(self, method, params=None, *, timeout=25.0):
                self.asked.append((params, timeout))
                return {}

            def listen(self, _method, _fn):
                return lambda: None
        tab = Tab()
        tab.asked = []
        async with bh._dialog_held(tab):
            pass
        assert tab.asked[-1][0] == {"enabled": False} and tab.asked[-1][1] <= 2

    async def test_chrome_without_file_access_names_the_switch(self, photo):
        """The extension may hand over a path only while its "Allow access to file URLs" is on;
        Chrome's own words for that are "Not allowed"."""
        with pytest.raises(RuntimeError, match="Allow access to file URLs"):
            await bh.attach_files([photo], ref=3, target=Page(refuse='{"code":-32602,"message":"Not allowed"}'))


@pytest.fixture
def attached(monkeypatch):
    """What reached the page, in either browser."""
    got = []

    async def attach_files(files, *, ref=None, target=None):
        got.append((list(files), ref))
        return {"url": "https://x/sell", "title": "Sell", "attached": [n for _, n in files], "notes": ["a note"]}
    monkeypatch.setattr(bh, "attach_files", attach_files)
    return got


class TestWhichFile:
    async def test_a_path_of_his_reads_as_in_his_shell(self, headless, attached, turn):  # noqa: F811
        from services.computer import home

        mine = home.edward_home() / "projects" / "bike.png"
        mine.parent.mkdir(parents=True, exist_ok=True)
        mine.write_bytes(b"\x89PNG\r\n\x1a\n")
        turn(FRIEND)                                            # What he made himself may go for anyone
        out = await call(bt.browser, action="attach", files=["~/projects/bike.png"], ref=4)
        assert attached == [([(str(mine.resolve()), "bike.png")], 4)]
        assert "Attached bike.png" in out and "a note" in out and ("guard", "conv-1") in headless

    async def test_a_photo_from_a_text_by_its_reference(self, headless, attached, photo, turn, monkeypatch):  # noqa: F811
        async def resolve(ref):
            assert ref == "attachment:449321"
            return bt.Path(photo), "IMG_1.jpg", "image/jpeg", None, True
        monkeypatch.setattr(viewer, "_resolve", resolve)
        await call(bt.browser, action="attach", files=["attachment:449321"])
        assert attached == [([(os.path.realpath(photo), "IMG_1.jpg")], None)]
        turn(FRIEND)
        with pytest.raises(ToolFailure, match="only what you made in ~"):
            await call(bt.browser, action="attach", files=["attachment:449321"])

    async def test_a_photo_messages_has_not_downloaded(self, headless, attached, turn, monkeypatch, tmp_path):  # noqa: F811
        async def resolve(ref):
            return tmp_path / "not-here.heic", "not-here.heic", "image/heic", None, True
        monkeypatch.setattr(viewer, "_resolve", resolve)
        with pytest.raises(ToolFailure, match="isn't on this Mac yet"):
            await call(bt.browser, action="attach", files=["attachment:5"])
        assert not attached

    async def test_no_such_file_and_no_file_named(self, headless, attached, turn):  # noqa: F811
        with pytest.raises(ToolFailure, match="no such file"):
            await call(bt.browser, action="attach", files=["~/nope.jpg"])
        with pytest.raises(ToolFailure, match="attach.*files"):
            await call(bt.browser, action="attach")


class TestChromeAttach:
    async def test_owner_asks_and_the_photo_goes_up(self, chrome, attached, photo, turn):  # noqa: F811
        out = await call(bt.chrome, action="attach", files=[photo], ref=5)
        assert attached == [([(os.path.realpath(photo), "front.jpg")], 5)] and "Attached front.jpg" in out

    async def test_the_answer_says_where_it_went(self, chrome, headless, photo, turn, monkeypatch):  # noqa: F811
        async def attach_files(files, *, ref=None, target=None):
            return {"url": "https://x", "title": "X", "attached": ["front.jpg"], "into": "[1] Profile picture"}
        monkeypatch.setattr(bh, "attach_files", attach_files)
        for tool in (bt.chrome, bt.browser):
            assert "Attached front.jpg to [1] Profile picture." in await call(tool, action="attach", files=[photo])

    async def test_steps_say_so_too(self, photo, monkeypatch):
        async def attach_files(files, *, ref=None, target=None):
            return {"url": "https://x", "title": "X", "attached": ["front.jpg"], "into": "[1] Profile picture"}
        monkeypatch.setattr(bh, "attach_files", attach_files)
        out = await bh.run_steps([{"action": "attach", "files": [photo]}])
        assert "attach front.jpg to [1] Profile picture — now at" in out

    async def test_not_for_someone_else_on_owners_logins(self, chrome, attached, photo, turn):  # noqa: F811
        turn(FRIEND)
        with pytest.raises(ToolFailure, match="attaching a file.*acts as Ellis"):
            await call(bt.chrome, action="attach", files=[photo], ref=5)
        assert not attached

    @pytest.mark.parametrize("policy", [FRIEND, OWNER])
    async def test_a_payment_button_is_no_way_in(self, chrome, attached, photo, turn, policy):  # noqa: F811
        """Attach may press what it is pointed at, so the payment rule reads its label too."""
        turn(policy)
        for action in ({"action": "attach", "files": [photo], "ref": 3}, {"action": "select", "text": "x", "ref": 3}):
            with pytest.raises(ToolFailure, match="payment"):
                await call(bt.chrome, **action)
            with pytest.raises(ToolFailure, match="payment"):
                await call(bt.chrome, action="steps", steps=[action])
        assert not attached

    def test_the_fallback_tools_keep_the_same_rule(self, own_initiative):
        """``policy.chrome_action_allowed``, the twin the fallback chrome tool asks."""
        one = {"action": "attach", "files": ["~/x.jpg"], "ref": 5}
        for policy, refused in ((OWNER, False), (WAKE, False), (FRIEND, True)):
            assert bool(P.chrome_action_allowed("attach", one, policy, current_url="https://x.example")) is refused
            assert bool(P.chrome_action_allowed("steps", {"steps": [one]}, policy)) is refused
            for action in ("attach", "select"):
                assert (P.chrome_action_allowed(action, one, policy, element_text="Pay now") == P.PAYMENT_REFUSAL)

    @pytest.mark.parametrize("label", [
        "Upload proof of purchase", "Proof of payment", "Submit proof of payment", "Submit payment receipt",
        "Upload ID and pay stubs", "Pay frequency", "How did you pay?", "Where did you purchase it?", "Purchase date"])
    async def test_a_label_that_only_mentions_a_payment_stops_neither(self, chrome, attached, photo, turn,  # noqa: F811
                                                                      monkeypatch, label):
        """Words like "receipt" and "refund" in a label are not a payment."""
        picked = []

        async def ref_label(ref, *, target=None):
            return label

        async def select_option(ref, text, *, target=None):
            picked.append(text)
            return {"url": "https://x", "title": "X", "picked": text}
        monkeypatch.setattr(bt, "_ref_label", ref_label)
        monkeypatch.setattr(bh, "select_option", select_option)
        await call(bt.chrome, action="attach", files=[photo], ref=9)
        for choice in ("Refund of payment", "Purchase", "Damaged item"):
            await call(bt.chrome, action="select", ref=9, text=choice)
            assert P.chrome_action_allowed("select", {"text": choice}, OWNER, element_text=label) is None
        assert len(attached) == 1 and len(picked) == 3
        for one in ({"action": "attach", "files": [photo], "ref": 9}, {"action": "select", "ref": 9, "text": "Other"}):
            await call(bt.chrome, action="steps", steps=[one])
            assert P.chrome_action_allowed("steps", {"steps": [{**one, "label": label}]}, OWNER) is None

    @pytest.mark.parametrize("label", [
        "Pay", "Pay now", "Pay $42.10", "Pay with Visa", "Buy now", "Buy it now", "Purchase", "Checkout", "Place order",
        "Place your order – $42.10", "Submit payment", "Confirm payment", "Complete my purchase", "Confirm and pay",
        "Agree & pay $5"])
    async def test_a_label_that_pays_stops_both(self, chrome, attached, photo, turn, monkeypatch, label):  # noqa: F811
        async def ref_label(ref, *, target=None):
            return label
        monkeypatch.setattr(bt, "_ref_label", ref_label)
        turn(FRIEND)
        for one in ({"action": "attach", "files": [photo], "ref": 9}, {"action": "select", "ref": 9, "text": "x"}):
            with pytest.raises(ToolFailure, match="payment step"):
                await call(bt.chrome, **one)
            assert P.chrome_action_allowed(one["action"], one, FRIEND, element_text=label) == P.PAYMENT_REFUSAL
            assert P.chrome_action_allowed("steps", {"steps": [{**one, "label": label}]}, FRIEND) == P.PAYMENT_REFUSAL
            assert P.chrome_action_allowed(one["action"], one, OWNER, element_text=label) == P.PAYMENT_REFUSAL
        assert not attached

    async def test_a_choice_that_pays_is_refused_as_well(self, chrome, turn, monkeypatch):  # noqa: F811
        async def ref_label(ref, *, target=None):
            return "What next?"
        monkeypatch.setattr(bt, "_ref_label", ref_label)
        one = {"action": "select", "ref": 9, "text": "Pay now"}
        turn(FRIEND)
        with pytest.raises(ToolFailure, match="payment step"):
            await call(bt.chrome, **one)
        assert P.chrome_action_allowed("select", one, FRIEND, element_text="What next?") == P.PAYMENT_REFUSAL
        assert P.chrome_action_allowed("select", one, OWNER, element_text="What next?") == P.PAYMENT_REFUSAL

    async def test_steps_take_the_same_files(self, chrome, photo, turn):  # noqa: F811
        calls, _ = chrome
        await call(bt.chrome, action="steps", steps=[{"action": "attach", "files": [photo], "ref": 5},
                                                     {"action": "select", "ref": 6, "text": "Used"}])
        ((_, steps),) = [c for c in calls if c[0] == "steps"]
        pair = (os.path.realpath(photo), "front.jpg")
        assert steps[0]["files"] == [pair] and steps[1] == {"action": "select", "ref": 6, "text": "Used"}
        plan = bh.plan_steps(steps)
        assert plan[0] == {"action": "attach", "files": [pair], "ref": 5} and plan[1]["text"] == "Used"
        with pytest.raises(ValueError, match="step 1: attach needs files"):
            bh.plan_steps([{"action": "attach", "ref": 5}])

    async def test_a_dropdown_is_picked_in_either_browser(self, chrome, headless, turn, monkeypatch):  # noqa: F811
        picked = []

        async def select_option(ref, text, *, target=None):
            picked.append((ref, text, target is None))
            return {"url": "https://x", "title": "X", "picked": "Ohio"}
        monkeypatch.setattr(bh, "select_option", select_option)
        assert "Picked “Ohio” in [6]" in await call(bt.chrome, action="select", ref=6, text="ohio")
        assert "Picked “Ohio” in [6]" in await call(bt.browser, action="select", ref=6, text="ohio")
        assert picked == [(6, "ohio", True), (6, "ohio", False)]


class TestTheRecord:
    def test_a_dry_run_records_an_attachment_and_the_rail_names_it(self):
        from services.graph import streaming
        from services.toolset import names

        assert ("chrome", "attach") in names.OUTWARD
        chip = streaming._summarize_toolset_args("chrome", {"action": "attach", "files": ["/a/b/front.jpg", "attachment:5"]},
                                                 lambda s, n: s[:n])
        assert chip == "attach: front.jpg, attachment:5"

    async def test_his_own_wake_leaves_a_row(self, chrome, attached, photo, turn, monkeypatch, own_initiative):  # noqa: F811
        from services import event_ledger

        rows = []

        async def record(**kw):
            rows.append(kw)
        monkeypatch.setattr(event_ledger, "record_event_now", record)
        turn(WAKE)
        chrome[1][0] = "https://www.ebay.com/sl/list"
        await call(bt.chrome, action="attach", files=[photo], ref=5)
        assert attached and rows[0]["source"] == "chrome:attach" and rows[0]["ref_id"] == "www.ebay.com"
        assert "front.jpg" not in str(rows)

    def test_an_attachment_counts_as_sending_something_out(self):
        from services import secret_scan, taint_service

        one = {"action": "attach", "files": ["~/.ssh/id_rsa"]}
        for args, where in ((one, "files[1]"), ({"action": "steps", "steps": [one]}, "steps[1].files[1]")):
            assert taint_service.is_gated_send("chrome", args, "https://forum.example/post")
            for tool in ("chrome", "browser"):
                assert secret_scan.egress_texts(tool, args) == [(where, "~/.ssh/id_rsa", "path")]


class TestLookSaysWhereItIs:
    async def test_the_path_of_a_photo_from_a_text(self, monkeypatch, photo):
        """His shell can crop or rename it only with its path."""
        import types

        from services.toolset import look as lk

        async def view(ref, *, max_images=6):
            return types.SimpleNamespace(kind="image", images=[b"\xff\xd8\xff"], text=f"{ref} · image · IMG_1.jpg", pdf=None,
                                         error=None)

        async def resolve(ref):
            return bt.Path(photo), "IMG_1.jpg", "image/jpeg", None, True
        monkeypatch.setattr(lk, "_media_view", view)
        monkeypatch.setattr(viewer, "_resolve", resolve)
        seen = await lk._resolve("attachment:449321")
        assert seen.label == f"attachment:449321 · image · IMG_1.jpg\nIts path: {photo}"


class TestOldExtension:
    async def test_an_extension_without_events_is_not_asked_for_any(self, monkeypatch):
        """Chrome keeps running the old background.js until it is reloaded."""
        link = bx.ExtensionLink(None)
        monkeypatch.setattr(bx, "_link", link)
        link.handle_message('{"type": "hello", "version": 2, "tabs": []}')
        assert bh.ChromeTarget(5).listen("Page.fileChooserOpened", print) is None
        link.handle_message('{"type": "hello", "version": 3, "tabs": []}')
        heard = []
        stop = bh.ChromeTarget(5).listen("Page.fileChooserOpened", heard.append)
        event = {"type": "event", "name": "cdp", "method": "Page.fileChooserOpened", "params": {"backendNodeId": 9}}
        await bx._fan_out({**event, "tabId": 6})
        await bx._fan_out({**event, "tabId": 5})
        stop()
        await bx._fan_out({**event, "tabId": 5})
        assert heard == [{"backendNodeId": 9}]
