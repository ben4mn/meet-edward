"""The phone reads the widget's own field names."""

from __future__ import annotations

import json

import pytest

from services import widget_service as ws
from services.toolset import screen as screen_tool

pytestmark = pytest.mark.unit


def test_text_alias_becomes_content():
    out = ws.normalize_sections([{"type": "text", "text": "I have cities but no houses."}])
    assert out == [{"type": "text", "content": "I have cities but no houses."}]


def test_header_and_list_aliases():
    out = ws.normalize_sections([
        {"type": "header", "text": "Riddle", "icon": "brain"},
        {"type": "list", "items": ["one", {"text": "two", "detail": "2"}]},
        {"type": "stat", "label": "Doses", "value": 2},
    ])
    assert out[0] == {"type": "header", "title": "Riddle", "icon": "brain"}
    assert out[1]["items"] == [{"label": "one"}, {"label": "two", "detail": "2"}]
    assert out[2]["value"] == "2"


def test_canonical_sections_and_until_are_kept():
    sec = {"type": "text", "content": "hi", "until": "2026-10-24T23:59:00-05:00", "role": "edward"}
    assert ws.normalize_sections([sec]) == [sec]


def test_unknown_or_malformed_sections_are_dropped():
    assert ws.normalize_sections([{"type": "poem", "content": "x"}, "nope", {"content": "no type"}]) == []


def test_served_sections_are_normalised_for_old_rows():
    raw = json.dumps([{"type": "text", "text": "old row"}])
    assert ws.serve_sections(raw) == [{"type": "text", "content": "old row"}]


def test_screen_tool_documents_fields_and_limits():
    doc = screen_tool.screen.description
    assert "content" in doc and "target_date" in doc and "label" in doc
    assert "3 short lines" in doc and "4 shown" in doc
