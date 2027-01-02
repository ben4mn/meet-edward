"""``~/CODE.md``: the map of his own code in one read — where each thing is handled, every module in a line,
the apps by folder."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from services import code_map

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def text():
    return code_map.render(ROOT)


def _modules(*tops):
    for top in tops:
        for path in sorted((ROOT / "backend" / top).rglob("*.py")):
            if "__pycache__" not in path.parts:
                yield path


def test_one_read_shows_all_of_it(text):
    from services.computer import shell

    assert len(text) < shell.OUTPUT_CAP, len(text)


def test_it_opens_with_where_things_are_handled_and_each_place_is_real(text):
    assert text.index("Where") < text.index("services")
    assert len(code_map.HANDLED) >= 20
    for what, where in code_map.HANDLED:
        assert what in text and where in text
        places = re.findall(r"[\w./()-]+\.(?:py|sh|tsx?|swift)(?:::\w+)?|[\w./()-]+/(?=[\s,;:)]|$)", where)
        assert places, (what, where)
        for place in places:
            path, _, symbol = place.partition("::")
            found = next((b / path for b in (ROOT / "backend", ROOT) if (b / path).exists()), None)
            assert found, (what, place)
            assert not symbol or re.search(rf"^\s*(?:async )?(?:def|class) {symbol}\b", found.read_text(), re.M), place


def test_the_readout_of_a_call_is_where_its_words_are_written():
    """It pointed at loop_close, which only checks that Ellis was told."""
    from services import call_answer, loop_close

    where = dict(code_map.HANDLED)["A call to you"]
    assert "the readout after it: services/call_answer.py::readout" in where and callable(call_answer.readout)
    assert "that Ellis got it: services/loop_close.py::after_wake" in where and callable(loop_close.after_wake)


def test_every_module_has_a_line_with_its_size(text):
    for path in _modules("services", "routers"):
        if path.name == "__init__.py":
            continue
        assert re.search(rf"^{re.escape(path.stem)} \d+K\b", text, re.M), path


def test_every_module_says_what_it_is():
    """The line is the first sentence of the module's own docstring."""
    bare = [str(p.relative_to(ROOT)) for p in _modules("services", "routers", "scripts", "middleware", "models",
                                                       "utils") if not code_map.headline(p)]
    assert bare == []


def test_the_scripts_and_the_apps_are_there_by_folder(text):
    for place in ("health_check.sh", "restore_memories.sh", "frontend/ (", "components/chat (", "app/(display)/hub/lib (",
                  "desktop/ (", "Sources/EdwardForMac (",
                  "docs/architecture/ ("):
        assert place in text, place
    assert ": not in " not in text


def test_it_is_quick_and_says_what_is_missing(tmp_path):
    t0 = time.perf_counter()
    code_map.render(ROOT)
    assert time.perf_counter() - t0 < 5
    (tmp_path / "backend" / "services").mkdir(parents=True)
    (tmp_path / "backend" / "services" / "one.py").write_text("x = 1\n")
    said = code_map.render(tmp_path)
    assert "one 0K (no docstring)" in said and "frontend: not in " in said


def test_a_headline_is_one_plain_sentence(tmp_path):
    def of(source):
        p = tmp_path / "m.py"
        p.write_text(source)
        return code_map.headline(p)

    assert of('"""``GET /x`` — the one call (2026-12-20).\n\nMore."""\n') == "GET /x — the one call"
    assert of('"""Contacts service for Edward.\n"""') == "Contacts service"
    assert of("# a comment\n\n'''Two\nlines. And more.'''\n") == "Two lines"
    assert of("import os\n") == ""
