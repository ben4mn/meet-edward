"""Edward finishes any website: the pages of ``fixtures/sites`` filled in by both of his browsers."""

import asyncio
import contextlib
import json
import os
import re
import time

import pytest
import pytest_asyncio

from services import browser_ext_service as bx
from services import browser_hands as bh
from services import headless_browser as hb
from services.graph import tools as legacy
from services.toolset import browsers, policy
from tests.fixtures import sites

pytestmark = pytest.mark.skipif(os.environ.get("EDWARD_TEST_BROWSER") != "1",
                                reason="drives a real headless shell; on the host Mac: EDWARD_TEST_BROWSER=1")

CONV = "sell-the-bike"


class Hands:
    """One of the two browsers, on a page of the fixture sites."""

    def __init__(self, which, port, other):
        self.which, self.base, self.other = which, f"http://127.0.0.1:{port}", other
        self.target = None

    async def open(self, page):
        url = f"{self.base}/{page}"
        if self.which == "browser":
            await hb.open_url(CONV, url)
            self.target = await hb.target_for(CONV)
        else:
            await bh.open_page(url)
        return await self.read()

    async def read(self):
        return await bh.read_page(target=self.target)

    def __getattr__(self, name):
        action = getattr(bh, name)
        return lambda *a, **kw: action(*a, target=self.target, **kw)


@pytest_asyncio.fixture(params=["browser", "chrome"])
async def hands(request, tmp_path, monkeypatch):
    monkeypatch.setenv("EDWARD_GUARDRAILS", "off")     # As he runs; "on" keeps his browser off 127.0.0.1
    monkeypatch.setenv("EDWARD_HOME", str(tmp_path / "edward-home"))
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    monkeypatch.setattr(bx, "_schedule_recovery", lambda: None)
    with sites.served() as (port, other):
        if request.param == "browser":
            try:
                yield Hands("browser", port, other)
            finally:
                await hb.shutdown()
        else:
            if not sites.node():
                pytest.skip("the extension's background.js needs node to run in")
            async with sites.StubChrome(hb.find_headless_shell(), "--site-per-process"):
                yield Hands("chrome", port, other)


@pytest.fixture
def photos(tmp_path):
    out = []
    for name, data in (("front.jpg", b"\xff\xd8\xff-front"), ("side.jpg", b"\xff\xd8\xff-the-side")):
        path = tmp_path / name
        path.write_bytes(data)
        out.append((str(path), name))
    return out


@contextlib.contextmanager
def turn(conversation):
    token = legacy._current_conversation_id.set(conversation)
    try:
        yield
    finally:
        legacy._current_conversation_id.reset(token)


def ref(page, what):
    """The number of the line that says ``what``."""
    m = re.search(rf"^\[(\d+)\] {re.escape(what)}", page, re.MULTILINE)
    assert m, f"no {what!r} in:\n{page}"
    return int(m.group(1))


class TestBoxesThatActLikeButtons:
    async def test_a_plain_box_with_a_hand_cursor_is_listed_and_pressed(self, hands):
        """Plain divs that act as buttons are numbered too."""
        page = await hands.open("boxes.html")
        await hands.click(ref=ref(page, "button Eye Exam glasses prescription"))
        page = await hands.read()
        assert "picked exam" in page
        await hands.click(ref=ref(page, "button 4"))
        assert "picked d4" in await hands.read()

    async def test_nothing_is_listed_twice_or_for_no_reason(self, hands):
        page = await hands.open("boxes.html")
        listed = re.findall(r"^\[\d+\] (.*)$", page, re.MULTILINE)
        assert sorted(listed) == ["button 4", "button Back", "button Contact Lenses",
                                  "button Eye Exam glasses prescription", "checkbox Remind me (value: on)"]


class TestFiles:
    async def test_a_hidden_input_behind_a_button_takes_the_photos(self, hands, photos):
        page = await hands.open("sell.html")
        assert re.search(r"^\[\d+\] file Add photos \(takes image/\*, several\)", page, re.MULTILINE)
        out = await hands.attach_files(photos, ref=ref(page, "button Add photos"))
        assert out["attached"] == ["front.jpg", "side.jpg"]
        page = await hands.read()
        assert "photos: front.jpg (9 bytes), side.jpg (12 bytes)" in page
        assert "holds front.jpg, side.jpg" in page

    async def test_the_input_itself_by_its_number(self, hands, photos):
        page = await hands.open("sell.html")
        await hands.attach_files(photos[:1], ref=ref(page, "file Add photos"))
        assert "photos: front.jpg" in await hands.read()

    async def test_a_drop_zone_that_owns_a_hidden_input(self, hands, photos):
        page = await hands.open("sell.html")
        await hands.attach_files(photos[:1], ref=ref(page, "button Drop the receipt here"))
        assert "receipt: front.jpg" in await hands.read()

    async def test_an_input_the_page_makes_only_when_the_button_is_pressed(self, hands, photos):
        page = await hands.open("sell.html")
        out = await hands.attach_files(photos[1:], ref=ref(page, "button Choose a cover"))
        assert out["attached"] == ["side.jpg"]
        assert "cover: side.jpg" in await hands.read()

    async def test_a_button_that_asks_for_no_file_does_not_send_the_photo_elsewhere(self, hands, photos):
        """It opens a menu, and the only file input on the page is the profile picture's."""
        page = await hands.open("listing.html")
        for button in ("Add photos", "Post listing"):
            with pytest.raises(RuntimeError, match=r"pressed \[\d+\] and no file input came of it — read again"):
                await hands.attach_files(photos[:1], ref=ref(page, f"button {button}"))
            page = await hands.read()
            assert "picture:" not in page
        out = await hands.attach_files(photos, ref=ref(page, "button Upload from computer"))
        assert "photos: front.jpg, side.jpg" in await hands.read() and out["into"] == "what [3] opens"

    async def test_he_is_told_which_input_the_file_went_into(self, hands, photos):
        page = await hands.open("sell.html")
        for name in ("Add photos", "Drop the receipt here"):
            out = await hands.attach_files(photos[:1], ref=ref(page, f"button {name}"))
            assert out["into"] == f"[{ref(page, f'file {name}')}] {name}"

    async def test_two_files_do_not_fit_an_input_for_one(self, hands, photos):
        page = await hands.open("sell.html")
        with pytest.raises(RuntimeError, match="takes one file"):
            await hands.attach_files(photos, ref=ref(page, "button Drop the receipt here"))
        assert "nothing yet" in await hands.read()

    async def test_several_inputs_and_no_number_asks_which(self, hands, photos):
        await hands.open("sell.html")
        with pytest.raises(RuntimeError, match=r"(?s)2 places for files.*\[\d+\] file Add photos.*\[\d+\] file Drop"):
            await hands.attach_files(photos)

    async def test_the_numbers_he_knows_outlive_an_attach_without_one(self, hands, photos):
        """The numbers are of the last count."""
        page = await hands.open("claim.html")
        await hands.click(ref(page, "button Decline"))
        out = await hands.attach_files(photos[:1])
        assert out["into"] == f"[{ref(page, 'file Upload proof')}] Upload proof of purchase"
        await hands.click(ref(page, "button Save draft"))
        page = await hands.read()
        assert "receipt: front.jpg" in page and "claim: saved" in page

    async def test_which_of_several_is_asked_with_the_numbers_he_knows(self, hands, photos):
        page = await hands.open("sell.html")
        await bh._evaluate(bh._target(hands.target), "void document.querySelector('main').insertAdjacentHTML("
                           "'afterbegin', '<p>Logo <input type=file></p>')")
        with pytest.raises(RuntimeError, match="3 places for files.*read") as said:
            await hands.attach_files(photos)
        assert f"[{ref(page, 'file Add photos')}] file Add photos" in str(said.value)
        assert "\nfile Logo" in str(said.value)

    async def test_the_only_input_may_be_in_a_frame(self, hands, photos):
        await hands.open("outer.html")
        await hands.attach_files(photos[:1])
        assert "holds front.jpg" in frame(await hands.read(), "deep")

    async def test_a_page_without_a_file_input_says_so(self, hands, photos):
        await hands.open("signin.html")
        with pytest.raises(RuntimeError, match="no file input"):
            await hands.attach_files(photos)

    async def test_the_number_of_a_hidden_input_presses_nothing(self, hands):
        """It has no place on the page: the press landed in the corner, on the link home."""
        page = await hands.open("claim.html")
        n = ref(page, "file Upload proof of purchase")
        with pytest.raises(RuntimeError, match=rf"attach\(files, ref={n}\)"):
            await hands.click(n)
        assert "Warranty claim" in await hands.read()

    async def test_nor_does_the_number_of_a_button_that_has_since_gone_from_view(self, hands):
        await hands.open("claim.html")
        n = ref(await hands.read(), "button Decline")
        await bh._evaluate(bh._target(hands.target), "document.getElementById('cookies').hidden = true")
        with pytest.raises(RuntimeError, match="read again"):
            await hands.click(n)
        assert "Warranty claim" in await hands.read()

    async def test_a_click_on_the_button_never_opens_the_macs_own_dialog(self, hands):
        """On the host Mac that dialog would sit on the screen until a hand closed it."""
        page = await hands.open("sell.html")
        info = await hands.click(ref(page, "button Add photos"))
        assert "file picker" in info["note"] and "attach" in info["note"]


class TestDropdowns:
    async def test_the_reader_shows_the_choice_and_the_choices(self, hands):
        page = await hands.open("sell.html")
        assert re.search(r"^\[\d+\] select Condition \(value: Pick one; options: Pick one \| New \| Used, good\)", page,
                         re.MULTILINE)

    async def test_an_option_is_picked_by_what_it_says(self, hands):
        page = await hands.open("sell.html")
        out = await hands.select_option(ref(page, "select Condition"), "used, good")
        assert out["picked"] == "Used, good"
        page = await hands.read()
        assert "condition: u" in page and "(value: Used, good;" in page

    async def test_the_payment_rule_does_not_take_its_choices_for_its_name(self, hands):
        """A choice that names a refund is not a payment."""
        page = await hands.open("claim.html")
        label = await browsers._ref_label(ref(page, "select Type of claim"), target=hands.target)
        assert "payment" not in label and not policy.is_payment_label(label)

    async def test_an_option_that_is_not_there_names_the_ones_that_are(self, hands):
        page = await hands.open("sell.html")
        with pytest.raises(RuntimeError, match=r"Pick one \| New \| Used, good"):
            await hands.select_option(ref(page, "select Condition"), "Broken")


class TestDates:
    """A date field takes no typing: "Typed '12/01/2026'" left it empty."""

    async def test_a_date_goes_in_and_he_is_told_what_the_field_holds(self, hands):
        page = await hands.open("claim.html")
        out = await hands.type_text("12/01/2026", ref=ref(page, "date Date it happened"), submit=False)
        assert out["notes"] == [f"[{ref(page, 'date Date it happened')}] holds 2026-12-01"]
        await hands.type_text("2:30 PM", ref=ref(page, "input Time"), submit=False)
        page = await hands.read()
        assert "day: 2026-12-01" in page and "hour: 14:30" in page          # The page heard of both
        assert "date Date it happened (value: 2026-12-01)" in page

    async def test_what_is_no_date_is_refused_with_the_form_one_takes(self, hands):
        page = await hands.open("claim.html")
        await hands.type_text("2026-12-01", ref=ref(page, "date Date it happened"), submit=False)
        with pytest.raises(RuntimeError, match="like 2026-12-31"):
            await hands.type_text("last Tuesday", ref=ref(page, "date Date it happened"), submit=False)
        assert "(value: 2026-12-01)" in await hands.read()


# A field, and what the reader says of it.
FIELDS = [
    ("<input aria-label=One name=user_pass value=never>", "input One (filled)"),
    ("<input aria-label=Two id=loginPass1 value=never>", "input Two (filled)"),
    ("<label>Your password <input name=f3 value=never></label>", "input Your password (filled)"),
    ("<input placeholder=Passcode value=never>", "input (placeholder: Passcode) (filled)"),
    ("<input aria-label=Five autocomplete='billing cc-number' value=never>", "input Five (filled)"),
    ("<input aria-label='Credit card number' value=never>", "input Credit card number (filled)"),
    ("<input aria-label=CVV value=never>", "input CVV (filled)"),
    ("<input aria-label='Security code' value=''>", "input Security code (empty)"),
    ("<input aria-label=Nine name=passport value=X12345>", "input Nine (value: X12345)"),
    ("<input aria-label='Passenger 1' name=passenger1 value=Ada>", "input Passenger 1 (value: Ada)"),
    ("<input aria-label='Gift card' name=giftcard value=G-77>", "input Gift card (value: G-77)"),
    ("<input type=submit id=loginPasswordSubmit value='Log in'>", "submit (value: Log in)"),
    ("<input type=button name=btnForgotPwd value='Reset my password'>", "input (value: Reset my password)"),
    ("<input type=checkbox id=showPassword aria-label='Show password'>", "checkbox Show password (value: on)"),
]


class TestSigningIn:
    """Chrome's own saved passwords."""

    async def chrome_filled(self, hands):
        page = bh._target(hands.target)
        await page.send("DOM.enable")
        await page.send("CSS.enable")
        root = (await page.send("DOM.getDocument", {"depth": 0}))["root"]["nodeId"]
        for field in (await page.send("DOM.querySelectorAll", {"nodeId": root, "selector": "input"}))["nodeIds"]:
            await page.send("CSS.forcePseudoState", {"nodeId": field, "forcedPseudoClasses": ["autofill"]})

    async def test_he_sees_that_chrome_filled_it_in_and_signs_in(self, hands):
        await hands.open("signin.html?saved")
        await self.chrome_filled(hands)
        page = await hands.read()
        assert re.search(r"^\[\d+\] email Email \(filled by Chrome\)$", page, re.MULTILINE)
        assert re.search(r"^\[\d+\] password Password \(filled by Chrome\)$", page, re.MULTILINE)
        await hands.click(ref(page, "button Sign in"))
        assert "Signed in as owner@example.com" in await hands.read()

    async def test_a_password_is_never_read_also_when_the_page_shows_it(self, hands):
        page = await hands.open("signin.html?filled")
        assert re.search(r"^\[\d+\] password Password \(filled\)$", page, re.MULTILINE)
        await hands.click(ref(page, "button Show password"))
        page = await hands.read()
        assert re.search(r"^\[\d+\] input Password \(filled\)$", page, re.MULTILINE)
        assert "fixture-pass-1" not in page + await hands.find_on_page("password")

    async def test_what_is_never_read_and_what_only_sounds_like_it(self, hands):
        """A card's number and code neither: Ellis types them into the page Edward prepared for him."""
        await hands.open("signin.html")
        fields = json.dumps("".join(f"<p>{field}</p>" for field, _ in FIELDS))
        await bh._evaluate(bh._target(hands.target), f"void (document.querySelector('main').innerHTML = {fields})")
        page = await hands.read()
        assert re.findall(r"^\[\d+\] (.*)$", page, re.MULTILINE) == [line for _, line in FIELDS]
        assert "never" not in page + await hands.find_on_page("input")

    async def test_a_field_that_was_a_password_stays_one(self, hands):
        """Whatever it is called: somebody pressed the eye beside it."""
        await hands.open("signin.html?filled")
        await bh._evaluate(bh._target(hands.target), "(() => { const f = document.getElementById('form').password;"
                           " f.name = 'f2'; f.autocomplete = 'off'; f.closest('label').firstChild.data = 'Kennwort ';"
                           " document.getElementById('show').onclick = () => { f.type = 'text'; }; })()")
        assert "password Kennwort (filled)" in await hands.read()
        await hands.click(ref(await hands.read(), "button Show password"))
        page = await hands.read()
        assert "input Kennwort (filled)" in page and "fixture-pass-1" not in page

    async def test_what_a_field_holds_is_no_name_for_it(self, hands):
        """The rails and the ledger take an element's name from ``_ref_label``: a password stood in
        a row of it."""
        page = await hands.open("signin.html?filled")
        assert await browsers._ref_label(ref(page, "password"), target=hands.target) == ""
        await bh._evaluate(bh._target(hands.target), "document.getElementById('form').insertAdjacentHTML("
                           "'beforeend', '<input type=submit value=\"Pay now\">')")
        page = await hands.read()
        assert await browsers._ref_label(ref(page, "submit"), target=hands.target) == "Pay now"
        await hands.open("sell.html")
        await bh._evaluate(bh._target(hands.target), "document.querySelector('main').insertAdjacentHTML('beforeend',"
                           " '<div contenteditable=true>The payment is late</div><textarea>I will pay you</textarea>')")
        page = await hands.read()
        for field in ("textbox The payment", "textarea"):
            assert await browsers._ref_label(ref(page, field), target=hands.target) == ""


def frame(page, name):
    """What the reader printed for the embedded form called ``name``."""
    (part,) = [p for p in page.split("Embedded frame: ")[1:] if f"The {name} form" in p]
    return part


class TestFrames:
    """``frames.html`` embeds the same small form from its own site, from another port and from another
    site (another process in Chrome); far down is a page of the other site with one more form inside it."""

    async def open(self, hands):
        return await hands.open(f"frames.html?other={hands.other}")

    async def test_the_reader_reads_what_a_person_sees_in_frames(self, hands):
        page = await self.open(hands)
        for name in ("same", "port", "site"):
            assert re.search(r"^\[\d+\] button Send claim$", frame(page, name), re.MULTILINE), page
        assert "Embedded frame: Claim form — http://localhost:" in page
        for unseen in ("pixel", "unseen", "deep"):         # A tracker, a hidden one, one below two screens
            assert f"The {unseen} form" not in page
        numbers = [int(n) for n in re.findall(r"^\[(\d+)\]", page, re.MULTILINE)]
        assert numbers == list(range(1, len(numbers) + 1))

    @pytest.mark.parametrize("name", ["same", "port", "site"])
    async def test_a_form_in_a_frame_is_filled_in_and_sent(self, hands, photos, name):
        form = frame(await self.open(hands), name)
        await hands.type_text("Ada Lane", ref=ref(form, "input"), submit=False)
        await hands.select_option(ref(form, "select"), "late")
        out = await hands.attach_files(photos, ref=ref(form, "button Attach proof"))
        assert out["attached"] == ["front.jpg", "side.jpg"] and out["title"] == "File a claim"
        await hands.click(ref(form, "button Send claim"))
        page = await hands.read()
        assert "Claim sent: Ada Lane, late, front.jpg and side.jpg" in frame(page, name)
        assert page.count("Claim sent") == 1

    async def test_a_frame_in_a_frame_further_down(self, hands, photos):
        await self.open(hands)
        await hands.scroll("down", 2)
        form = frame(await hands.read(), "deep")
        await hands.type_text("Ada Lane", ref=ref(form, "input"), submit=False)
        await hands.attach_files(photos[:1], ref=ref(form, "file"))
        await hands.click(ref(form, "button Send claim"))
        assert "Claim sent: Ada Lane, front.jpg" in frame(await hands.read(), "deep")

    async def test_a_button_below_the_fold_of_its_frame(self, hands):
        """Two scrollers to bring it into view, both smooth ones (Bootstrap's default)."""
        await self.open(hands)
        await hands.scroll("down", 2)
        await hands.click(await self._low(hands))
        assert "low button pressed" in await hands.read()

    async def _low(self, hands):
        return ref(await hands.find_on_page("low button"), "button Low button")

    async def test_a_text_editor_is_a_page_of_its_own_in_a_frame(self, hands):
        """How forums and listing sites take a description: a sandboxed, script-less document one
        can write in."""
        editor = (await hands.open("sell.html")).split("Embedded frame: Description")[1]
        await hands.type_text("Two wheels, one owner.", ref=ref(editor, "textbox"), submit=False)
        assert "Two wheels, one owner." in (await hands.read()).split("Embedded frame: Description")[1]

    async def test_finding_and_waiting_look_into_frames(self, hands):
        await self.open(hands)
        assert (await hands.find_on_page("send claim")).count("button Send claim") == 3
        assert (await hands.wait_for(text="the site form", timeout=2))["matched"]
        assert not (await hands.wait_for(text="the pixel form", timeout=1))["matched"]

    async def test_numbers_of_an_earlier_read_do_not_reach_a_frame_left_out_of_this_one(self, hands):
        page = await self.open(hands)
        last = ref(frame(page, "site"), "button Send claim")
        await hands.scroll("down", 5)
        page = await hands.read()
        assert "The site form" not in page and f"[{last}]" not in page
        with pytest.raises(RuntimeError, match="read again"):
            await hands.click(last)

    async def test_the_payment_rule_reads_labels_in_frames_too(self, hands):
        form = frame(await self.open(hands), "site")
        assert await browsers._ref_label(ref(form, "button Send claim"), target=hands.target) == "Send claim"


async def test_an_extension_that_was_not_reloaded_still_reads_and_attaches(tmp_path, monkeypatch, request):
    """Chrome runs the old background.js until the extension is reloaded: it has no way into another
    site's frame, and the reader says so."""
    if not sites.node():
        pytest.skip("the extension's background.js needs node to run in")
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    monkeypatch.setattr(bx, "_schedule_recovery", lambda: None)
    old = tmp_path / "background.js"
    code = sites.EXTENSION.read_text()
    old.write_text(code.replace("version: 3", "version: 2").replace('case "frames"', 'case "no"'))
    with sites.served() as (port, other):
        async with sites.StubChrome(hb.find_headless_shell(), "--site-per-process", script=old):
            await bh.open_page(f"http://127.0.0.1:{port}/frames.html?other={other}")
            page = await bh.read_page()
            assert frame(page, "same") and frame(page, "port") and "The site form" not in page
            assert re.search(r"localhost:\d+.*reload", page)
            # Nor does it say which input a button opens: he takes the one beside it, and presses nothing.
            photo = tmp_path / "front.jpg"
            photo.write_bytes(b"\xff\xd8\xff-front")
            await bh.open_page(f"http://127.0.0.1:{port}/sell.html")
            await bh.attach_files([str(photo)], ref=ref(await bh.read_page(), "button Add photos"))
            assert "photos: front.jpg" in await bh.read_page()
            await bh.open_page(f"http://127.0.0.1:{port}/listing.html")
            with pytest.raises(RuntimeError, match="no file input beside it.*reload"):
                await bh.attach_files([str(photo)], ref=ref(await bh.read_page(), "button Post listing"))
            assert "nothing yet" in await bh.read_page()


@pytest_asyncio.fixture
async def shop(monkeypatch, tmp_path):
    """Ellis's Chrome, and the address of the fixture sites."""
    if not sites.node():
        pytest.skip("the extension's background.js needs node to run in")
    monkeypatch.setenv("EDWARD_COMPUTER_DIR", str(tmp_path / "computer"))
    monkeypatch.setattr(bx, "_schedule_recovery", lambda: None)
    with sites.served() as (port, _other):
        async with sites.StubChrome(hb.find_headless_shell(), "--site-per-process"):
            yield f"http://127.0.0.1:{port}"


class TestAFrameThatHangs:
    """An ad with a script that never ends, or that goes from site to site, held him for 25 seconds at
    every question and could cost him the page."""

    async def takes(self, act):
        start = time.monotonic()
        return await act, time.monotonic() - start

    async def test_it_costs_him_a_moment(self, shop):
        await bh.open_page(f"{shop}/stuck.html")
        await asyncio.sleep(0.5)
        page, took = await self.takes(browsers.chrome.ainvoke({"action": "read"}))
        assert took < 8 and "not readable from here: localhost" in page
        seen, took = await self.takes(bh.wait_for(text="not there", timeout=1))
        assert took < 8 and not seen["matched"]
        assert (await bh.click(ref(page, "button Continue")))["title"] == "Pressed"

    async def test_one_that_goes_to_another_site_never_answers(self, shop):
        """What was asked of it in the old one stayed open."""
        await bh.open_page(f"{shop}/frames.html")
        form = await bh._place(bh._target(), ref(frame(await bh.read_page(), "site"), "button Send claim"))
        assert form.session_id
        asked = asyncio.create_task(form.send(
            "Runtime.evaluate", {"expression": "new Promise(() => {})", "awaitPromise": True}, timeout=20))
        await asyncio.sleep(0.3)
        await bh._evaluate(bh._target(), "void (document.getElementById('site').src = '/frame.html?name=moved')")
        with pytest.raises(RuntimeError, match="the frame did not answer"):
            await asyncio.wait_for(asked, 5)

    async def test_the_frames_inside_another_sites_frame_are_waited_for(self, shop):
        """Chrome names them only once that frame has been asked for them."""
        owners = (await bx.call("tabs.open", {"url": f"{shop}/frames.html"}))["tabId"]
        await asyncio.sleep(1.5)
        await bx.call("attach", {"tabId": owners})
        assert len(await bx.frame_sessions(owners)) == 4           # Site, pixel, far down, and the form inside that


class TestTabs:
    """A tab for each task in Ellis's Chrome (``test_chrome_tabs.py`` has the rules; here they meet
    Chrome's own tab list and events)."""

    async def test_two_tasks_fill_in_two_forms_at_the_same_time(self, shop):
        async def sell(thread, title):
            with turn(thread):
                await bh.open_page(f"{shop}/sell.html")
                for word in title.split():
                    await bh.type_text(word + " ", ref=ref(await bh.read_page(), "input"), submit=False)
                return await bh.read_page()
        pages = await asyncio.gather(sell("chat", "a red bike"), sell("edward-mind", "one blue boat"))
        assert "value: a red bike" in pages[0] and "value: one blue boat" in pages[1]
        assert len(await bx.tabs()) == 3

    async def test_a_page_that_opens_a_tab_takes_him_along_and_done_closes_both(self, shop):
        await bh.open_page(f"{shop}/opener.html")
        first = bh.working_tab()
        info = await bh.click(ref(await bh.read_page(), "button Sign in with a new tab"))
        assert info["title"] == "Sign in" and info["tab_id"] == bh.working_tab() != first
        await bh.click(ref(await bh.read_page(), "button Sign in"))
        assert "Signed in as owner@example.com" in await bh.read_page()
        assert sorted((await bh.release())["closed"]) == sorted([first, info["tab_id"]])
        assert len(await bx.tabs()) == 1

    async def test_a_sign_in_window_that_closes_itself_puts_him_back(self, shop):
        await bh.open_page(f"{shop}/opener.html")
        first = bh.working_tab()
        await bh.click(ref(await bh.read_page(), "button Continue with Mail"))
        info = await bh.click(ref(await bh.read_page(), "button Allow"))
        assert info["tab_id"] == first == bh.working_tab() and "closed" in info["note"]
        assert "signed in with Mail" in await bh.read_page()

    async def test_a_window_opened_from_inside_another_sites_frame(self, shop):
        await bh.open_page(f"{shop}/signin.html")
        first, other = bh._target(), shop.replace("127.0.0.1", "localhost")
        await bh._evaluate(first, "new Promise((ok) => { const f = document.createElement('iframe'); f.onload = () => "
                           f"ok(1); f.src = '{other}/opener.html'; document.body.prepend(f); }})")
        info = await bh.click(ref(await bh.read_page(), "button Continue with Mail"))
        assert info["url"].endswith("/allow.html") and info["tab_id"] == bh.working_tab() != first.tab_id

    async def test_a_link_for_a_new_tab_leaves_owners_page_where_it_is(self, shop):
        owners = (await bx.call("tabs.open", {"url": f"{shop}/opener.html"}))["tabId"]
        await bh.use_tab(owners)
        info = await bh.click(ref(await bh.read_page(), "link Sell with us"))
        assert info["title"] == "Sell something" and info["tab_id"] != owners
        out = await bh.release()
        assert out["closed"] == [info["tab_id"]] and out["left"] == [owners]
        assert [t["url"] for t in await bx.tabs() if t["id"] == owners] == [f"{shop}/opener.html"]

    async def owners_click(self, tab, what, **keys):
        """Ellis's own hands on a page they share: no action of Edward's, so straight to Chrome."""
        at = await bh._evaluate(tab, "(() => { const r = [...document.querySelectorAll('a, button')].find((x) => "
                                f"x.innerText === {json.dumps(what)}).getBoundingClientRect();"
                                " return {x: r.x + 5, y: r.y + 5}; })()")
        for kind in ("mousePressed", "mouseReleased"):
            await tab.send("Input.dispatchMouseEvent", {"type": kind, "button": "left", "clickCount": 1, **at, **keys})

    async def test_what_owner_opens_beside_him_is_owners(self, shop):
        async def opens(what, **keys):
            before = len(await bx.tabs())
            await self.owners_click(tab, what, **keys)
            for _ in range(100):
                if len(await bx.tabs()) > before:
                    return (await bx.tabs())[-1]["id"]
                await asyncio.sleep(0.05)

        await bh.open_page(f"{shop}/opener.html")
        tab = bh._target()
        window = await opens("Continue with Mail")
        await bh.press_key("Tab")
        story = await opens("Sell with us", modifiers=4)             # Cmd
        assert len({tab.tab_id, window, story}) == 3 and bh.working_tab() == tab.tab_id
        assert (await bh.release())["closed"] == [tab.tab_id]
        assert {window, story} <= {t["id"] for t in await bx.tabs()}

    async def test_a_file_dialog_is_held_back_for_his_press_and_not_for_owners(self, shop):
        """Held back for good, "Add photos" would do nothing for Ellis in a tab they share."""
        owners = (await bx.call("tabs.open", {"url": f"{shop}/sell.html"}))["tabId"]
        await bh.use_tab(owners)
        tab, held = bh._target(), []
        stop = tab.listen("Page.fileChooserOpened", held.append)
        info = await bh.click(ref(await bh.read_page(), "button Add photos"))
        assert "attach" in info["note"] and len(held) == 1
        await self.owners_click(tab, "Add photos")
        await asyncio.sleep(0.5)
        stop()
        assert len(held) == 1

    async def test_a_page_he_leaves_halfway_does_not_hold_him_with_a_question(self, shop, monkeypatch):
        await bh.open_page(f"{shop}/signin.html")
        tab = bh._target()
        asks = ("(() => { const e = document.createEvent('BeforeUnloadEvent'); e.initEvent('beforeunload', false, true)"
                "; dispatchEvent(e); return e.defaultPrevented || !!e.returnValue; })()")
        await bh._evaluate(tab, "void (addEventListener('beforeunload', (e) => e.preventDefault()),"
                           " onbeforeunload = () => 'unsaved')")
        assert await bh._evaluate(tab, asks) is True
        monkeypatch.setattr(bh, "LEAVING_MS", 300)
        for _ in range(2):
            await bh._leave(tab)
            assert await bh._evaluate(tab, asks) is False
        await asyncio.sleep(0.6)
        assert await bh._evaluate(tab, asks) is True         # He stayed, and Ellis may go on in it
        assert (await bh.open_page(f"{shop}/opener.html"))["title"] == "Shop" and len(await bx.tabs()) == 2

    async def test_a_link_on_a_page_he_typed_in_takes_him_there(self, shop):
        await bh.open_page(f"{shop}/signin.html")
        await bh._evaluate(bh._target(), "void (addEventListener('beforeunload', (e) => e.preventDefault()),"
                           " document.querySelector('main').insertAdjacentHTML('beforeend',"
                           " '<a href=\"/sell.html\">Sell with us</a>'))")
        await bh.type_text("ada", ref=ref(await bh.read_page(), "email"), submit=False)
        info = await asyncio.wait_for(bh.click(ref(await bh.read_page(), "link Sell with us")), 10)
        assert info["title"] == "Sell something"

    @pytest.mark.parametrize("name", ["same", "site"])
    async def test_nor_does_a_form_inside_the_page(self, shop, name):
        """A frame asks for itself, whichever way he goes."""
        for goes in (lambda page: bh.click(ref(page, "link Back to the shop")),
                     lambda page: bh.open_page(f"{shop}/opener.html"), lambda page: bh.release()):
            await bh.open_page(f"{shop}/frames.html", new_tab=True)
            page = await bh.read_page()
            await bh.type_text("ada", ref=ref(frame(page, name), "input (placeholder: Full name)"), submit=False)
            info = await asyncio.wait_for(goes(page), 10)
            assert info.get("title") == "Shop" or info["closed"]

    async def test_a_page_that_hangs_does_not_hold_him_either(self, shop):
        """It takes no other address, so the next page opens beside it."""
        stuck = (await bh.open_page(f"{shop}/sell.html"))["tab_id"]
        await bh._evaluate(bh._target(), "setTimeout(() => { for (;;); }, 50)")
        await asyncio.sleep(0.3)
        info = await asyncio.wait_for(bh.open_page(f"{shop}/opener.html"), 8)
        assert info["title"] == "Shop" and info["new"]
        assert sorted((await asyncio.wait_for(bh.release(), 8))["closed"]) == [stuck, info["tab_id"]]

    async def test_a_page_that_does_not_load_says_so(self, shop):
        await bh.open_page(f"{shop}/signin.html")
        info = await bh.open_page("http://127.0.0.1:9/")
        assert "did not load" in info["note"] and "ERR_" in info["note"]

    async def test_the_debugger_is_let_off_owners_tab_and_the_tab_stays(self, shop):
        owners = (await bx.call("tabs.open", {"url": f"{shop}/sell.html"}))["tabId"]
        await bh.use_tab(owners)
        await bh.open_page(f"{shop}/signin.html")
        assert (await bh.release())["left"] == [owners]
        assert [t["url"] for t in await bx.tabs() if t["id"] == owners] == [f"{shop}/sell.html"]


class TestInsideComponents:
    """Shadow roots: no page script finds their insides by asking the document."""

    async def test_fields_dropdowns_and_buttons_inside_them_are_read_and_worked(self, hands):
        page = await hands.open("shadow.html")
        assert "Which program?" in page and "Nothing is saved yet." in page and "Add your traveler number" in page
        await hands.type_text("TT123456", ref=ref(page, "input Known traveler number"), submit=False)
        assert "number is TT123456" in await hands.read()
        page = await hands.read()
        assert (await hands.select_option(ref=ref(page, "select Program"), text="TSA PreCheck"))["picked"] == "TSA PreCheck"
        page = await hands.read()
        assert "program is TSA PreCheck" in page
        await hands.click(ref=ref(page, "button Save traveler"))
        page = await hands.read()
        assert "Saved." in page and "Nothing is saved yet." not in page

    async def test_each_is_listed_once(self, hands):
        listed = re.findall(r"^\[\d+\] (\S+ .*?)(?: \(.*)?$", await hands.open("shadow.html"), re.MULTILINE)
        assert sorted(listed) == sorted(set(listed)) and len(listed) == 4

    async def test_a_payment_in_there_is_owners_all_the_same(self, hands):
        """What he can see now he could press: the money rails see it too."""
        if hands.which != "chrome":
            pytest.skip("in Ellis's Chrome every payment is Ellis's")
        page = await hands.open("shadow.html")
        with pytest.raises(Exception, match="payment step"):
            await hands.click(ref=ref(page, "button Pay $25.00 now"))
        assert "PAID" not in await hands.read()
