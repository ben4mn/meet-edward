"""Edward's hands must come back on their own when Chrome dies quietly."""

from __future__ import annotations

import pytest

from services import screen_window_service as sws
from services import browser_ext_service as ext


class TestChromeDecision:
    def test_a_running_chrome_with_no_renderers_and_a_dead_link_is_a_zombie(self):
        assert sws.chrome_needs_relaunch(process_running=True, renderers=0, link_connected=False, link_down_s=120) is True

    def test_a_fresh_disconnect_is_given_time_to_reconnect(self):
        assert sws.chrome_needs_relaunch(process_running=True, renderers=0, link_connected=False, link_down_s=20) is False

    def test_a_chrome_with_windows_is_left_alone_even_if_the_link_is_down(self):
        # Ellis may be using it; the extension may just need its reload arrow.
        assert sws.chrome_needs_relaunch(process_running=True, renderers=3, link_connected=False, link_down_s=600) is False

    def test_no_process_means_launch_not_relaunch(self):
        assert sws.chrome_needs_relaunch(process_running=False, renderers=0, link_connected=False, link_down_s=0) is False

    def test_connected_link_never_relaunches(self):
        assert sws.chrome_needs_relaunch(process_running=True, renderers=0, link_connected=True, link_down_s=0) is False


class TestExtensionStatus:
    def test_status_reports_how_long_the_link_has_been_down(self, monkeypatch):
        monkeypatch.setenv("EDWARD_CHROME_HANDS", "on")
        monkeypatch.setattr(ext, "_link", None)
        monkeypatch.setattr(ext, "_disconnected_at", 1000.0)
        monkeypatch.setattr(ext.time, "time", lambda: 1130.0)
        s = ext.status()
        assert s["connected"] is False and s["down_for_s"] == 130 and s["disconnected_at"] == 1000.0

    def test_status_before_any_connection(self, monkeypatch):
        monkeypatch.setenv("EDWARD_CHROME_HANDS", "on")
        monkeypatch.setattr(ext, "_link", None)
        monkeypatch.setattr(ext, "_disconnected_at", None)
        assert ext.status()["down_for_s"] is None

    def test_hands_switched_off_is_not_a_link_that_is_down(self, monkeypatch):
        # Off by default: no "connected" key, so no surface claims his hands fell.
        monkeypatch.delenv("EDWARD_CHROME_HANDS", raising=False)
        monkeypatch.setattr(ext, "_link", None)
        monkeypatch.setattr(ext, "_disconnected_at", 1000.0)
        s = ext.status()
        assert s["enabled"] is False and "connected" not in s and "down_for_s" not in s
