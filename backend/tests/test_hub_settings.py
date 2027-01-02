"""Screensaver settings for the hub.

Stored as a single JSON row so shape changes never need a migration
(reusing DisplayConfigModel with id="hub"). Everything reaching this
module comes off a touchscreen or an HTTP body, so it is all treated as
untrusted: clamp, coerce, fall back — never trust a number to be in range
and never let a bad value blank the screensaver.
"""

import pytest

from services import hub_settings_service as svc


def test_defaults_are_returned_for_an_empty_store():
    s = svc.normalize({})
    assert s["slide_seconds"] == svc.DEFAULT_SLIDE_SECONDS
    assert s["transition"] in svc.TRANSITIONS
    assert isinstance(s["edward_presents"], bool)


def test_defaults_survive_a_none():
    assert svc.normalize(None)["slide_seconds"] == svc.DEFAULT_SLIDE_SECONDS


def test_known_values_pass_through():
    s = svc.normalize({"slide_seconds": 45, "transition": "slide", "edward_presents": False})
    assert s["slide_seconds"] == 45
    assert s["transition"] == "slide"
    assert s["edward_presents"] is False


# ---------------------------------------------------------------------------
# Clamping — a slider on a touchscreen, and an HTTP body, can send anything
# ---------------------------------------------------------------------------

def test_slide_seconds_is_clamped_to_the_allowed_band():
    assert svc.normalize({"slide_seconds": 1})["slide_seconds"] == svc.MIN_SLIDE_SECONDS
    assert svc.normalize({"slide_seconds": 99999})["slide_seconds"] == svc.MAX_SLIDE_SECONDS


def test_a_zero_interval_cannot_be_set():
    """A 0s slide would spin the album as fast as the event loop allows."""
    assert svc.normalize({"slide_seconds": 0})["slide_seconds"] == svc.MIN_SLIDE_SECONDS


def test_negative_interval_cannot_be_set():
    assert svc.normalize({"slide_seconds": -30})["slide_seconds"] == svc.MIN_SLIDE_SECONDS


@pytest.mark.parametrize("bad", ["abc", None, [], {}, float("nan")])
def test_unparseable_interval_falls_back_to_the_default(bad):
    assert svc.normalize({"slide_seconds": bad})["slide_seconds"] == svc.DEFAULT_SLIDE_SECONDS


def test_numeric_strings_are_accepted_since_forms_send_them():
    assert svc.normalize({"slide_seconds": "45"})["slide_seconds"] == 45


def test_unknown_transition_falls_back_rather_than_blanking_the_screen():
    assert svc.normalize({"transition": "explode"})["transition"] == svc.DEFAULT_TRANSITION


@pytest.mark.parametrize("name", ["crossfade", "kenburns", "slide"])
def test_every_advertised_transition_is_accepted(name):
    assert svc.normalize({"transition": name})["transition"] == name


def test_edward_presents_coerces_truthy_values():
    assert svc.normalize({"edward_presents": "true"})["edward_presents"] is True
    assert svc.normalize({"edward_presents": 0})["edward_presents"] is False


def test_unknown_keys_are_dropped_not_stored():
    s = svc.normalize({"slide_seconds": 30, "rm": "-rf"})
    assert "rm" not in s


def test_normalize_is_idempotent():
    once = svc.normalize({"slide_seconds": 45, "transition": "slide"})
    assert svc.normalize(once) == once


# ---------------------------------------------------------------------------
# The album's screensaver settings
# ---------------------------------------------------------------------------

def test_the_new_settings_have_their_defaults():
    s = svc.normalize({})
    assert s["order"] == "shuffle"
    assert s["only"] == "all"
    assert s["show_clock"] is True
    assert s["show_captions"] is False
    assert s["memories"] is True
    assert s["screensaver_minutes"] == 2
    assert s["night_mode"] == "off"
    assert s["night_start"] == 22
    assert s["night_end"] == 7


def test_mix_is_a_transition_now():
    assert svc.normalize({"transition": "mix"})["transition"] == "mix"


@pytest.mark.parametrize("order", ["shuffle", "album", "newest"])
def test_every_order_is_accepted(order):
    assert svc.normalize({"order": order})["order"] == order


def test_an_unknown_order_falls_back():
    assert svc.normalize({"order": "backwards"})["order"] == "shuffle"
    assert svc.normalize({"order": 7})["order"] == "shuffle"


def test_only_takes_all_favorites_or_a_cleaned_tag():
    assert svc.normalize({"only": "favorites"})["only"] == "favorites"
    assert svc.normalize({"only": "  Pets "})["only"] == "pets"
    assert svc.normalize({"only": "<script>"})["only"] == "script"
    assert svc.normalize({"only": "x" * 80})["only"] == "x" * 24
    assert svc.normalize({"only": "!!!"})["only"] == "all"
    assert svc.normalize({"only": None})["only"] == "all"
    assert svc.normalize({"only": ["pets"]})["only"] == "all"


def test_the_booleans_coerce():
    s = svc.normalize({"show_clock": "false", "show_captions": 1, "memories": 0})
    assert (s["show_clock"], s["show_captions"], s["memories"]) == (False, True, False)


def test_screensaver_minutes_is_clamped_and_zero_means_never():
    """The photos come back after a stretch nobody touches the screen, or never (0)."""
    assert svc.normalize({"screensaver_minutes": 0})["screensaver_minutes"] == 0
    assert svc.normalize({"screensaver_minutes": -4})["screensaver_minutes"] == 0
    assert svc.normalize({"screensaver_minutes": 999})["screensaver_minutes"] == 120
    assert svc.normalize({"screensaver_minutes": "30"})["screensaver_minutes"] == 30
    assert svc.normalize({"screensaver_minutes": "soon"})["screensaver_minutes"] == 2


def test_the_old_idle_minutes_does_not_carry_over():
    s = svc.normalize({"idle_minutes": 9})
    assert "idle_minutes" not in s
    assert s["screensaver_minutes"] == svc.DEFAULT_SCREENSAVER_MINUTES == 2


def test_night_mode_and_its_hours():
    s = svc.normalize({"night_mode": "dim", "night_start": 21, "night_end": 6})
    assert (s["night_mode"], s["night_start"], s["night_end"]) == ("dim", 21, 6)
    assert svc.normalize({"night_mode": "black"})["night_mode"] == "black"
    assert svc.normalize({"night_mode": "strobe"})["night_mode"] == "off"
    assert svc.normalize({"night_start": 24})["night_start"] == 23
    assert svc.normalize({"night_end": -3})["night_end"] == 0
    assert svc.normalize({"night_start": "late"})["night_start"] == 22


def test_the_full_shape_is_idempotent():
    once = svc.normalize({"only": "Pets", "night_mode": "dim", "screensaver_minutes": 9, "order": "album"})
    assert svc.normalize(once) == once


def test_the_weathers_town_is_kept_as_typed_and_bounded():
    assert svc.normalize({})["weather_place"] == ""
    assert svc.normalize({"weather_place": "  springfield,   illinois "})["weather_place"] == "springfield, illinois"
    assert svc.normalize({"weather_place": 7})["weather_place"] == ""
    assert len(svc.normalize({"weather_place": "x" * 500})["weather_place"]) == svc.MAX_PLACE_LENGTH
