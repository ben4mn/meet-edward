"""Haiku is named only for the route it actually serves."""

from __future__ import annotations

import pathlib
import re


# The checkout this test runs in (it was the live checkout's path, so a
# worktree's run checked production's files, not its own).
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

# Files exempt from the prose scrub — they name "Haiku"/"ChatAnthropic"
# explicitly as anti-pattern warnings in policy-enforcer code. Keeping those
# warnings is what enforces the policy.
PROSE_EXEMPT = {
    "backend/services/llm_utils.py",
    "backend/services/recall_cache/context.py",
    # Pricing-table model-id matchers ("haiku-4-5" etc.) for costing
    # historical Anthropic usage rows — data, not prose claiming Haiku use.
    "backend/services/display_service.py",
}

# The route table names the Claude models it routes to — its table is data, and these two files are the only
# place a claude-haiku id may live.
CLAUDE_PROVIDER_FILES = {
    "backend/services/claude_chat_model.py",
    "backend/services/claude_routing.py",
    # The Claude price table: list prices
    # per model id, Haiku's included.
    "backend/services/llm_pricing.py",
}


def _py_files_under(*subdirs: str) -> list[pathlib.Path]:
    out: list[pathlib.Path] = []
    for sd in subdirs:
        base = REPO_ROOT / sd
        if not base.exists():
            continue
        out.extend(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)
    return out


def _rel(path: pathlib.Path) -> str:
    return str(path.relative_to(REPO_ROOT))


def test_no_claude_haiku_model_literal_in_services():
    bad: list[str] = []
    for path in _py_files_under("backend/services"):
        if _rel(path) in CLAUDE_PROVIDER_FILES:
            continue
        text = path.read_text()
        if re.search(r"""[\"']claude-haiku""", text):
            bad.append(_rel(path))
    assert not bad, (
        "Stale claude-haiku model-string literal found in services/:\n  "
        + "\n  ".join(bad)
    )


# The purposes that are NOT Haiku's (claude_routing.DEFAULT_ROUTES): naming one of these next to Haiku is a
# claim about the routing, and a false one.
OFF_ROUTE_PURPOSES = ("chat", "mind", "voice", "judge")
HAIKU_ROUTES = ("pulse", "background")


def _haiku_prose_misclaims(text: str) -> list[str]:
    """Each line that names Haiku and a purpose Haiku does not serve."""
    bad = []
    haiku = re.compile(r"\b[Hh]aiku\b")
    purpose = re.compile(r"\b(" + "|".join(OFF_ROUTE_PURPOSES) + r")\b", re.I)
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if haiku.search(stripped) and purpose.search(stripped):
            bad.append(f"{lineno}: {stripped[:100]}")
    return bad


def test_no_service_claims_haiku_serves_another_route():
    bad: list[str] = []
    for path in _py_files_under("backend/services"):
        if _rel(path) in PROSE_EXEMPT or _rel(path) in CLAUDE_PROVIDER_FILES:
            continue
        bad.extend(f"{_rel(path)}:{hit}" for hit in _haiku_prose_misclaims(path.read_text()))
    assert not bad, (
        "A service says Haiku serves a route it does not serve. Haiku 5.5 is "
        "the `background` and `pulse` routes' model and nothing else "
        "(claude_routing.DEFAULT_ROUTES):\n  " + "\n  ".join(bad[:40])
    )


def test_the_misclaim_check_catches_drift_and_spares_the_truth():
    """The check has to earn its place: it must flag the drift the old word-ban was really aimed at, and
    leave the honest history alone."""
    assert _haiku_prose_misclaims("# the mind runs on Haiku to save money")
    assert _haiku_prose_misclaims('"""Claude Haiku answers Ellis\'s chat turns."""')
    assert _haiku_prose_misclaims("# voice is Haiku at low effort")
    # The two real lines this guard was failing on, verbatim.
    assert not _haiku_prose_misclaims(
        "chars and Haiku calls ran 520K-870K tokens (~32 % of five days' spend). Every")
    assert not _haiku_prose_misclaims(
        '    (a 915,691-char ping, Haiku calls of 520K-870K tokens; message_text.py)."""')
    # Still fine to name the route it does serve.
    assert not _haiku_prose_misclaims("# background extraction runs on Haiku 5.5")


def test_no_haiku_classify_function_in_services():
    bad: list[str] = []
    for path in _py_files_under("backend/services"):
        text = path.read_text()
        if "_haiku_classify" in text:
            bad.append(_rel(path))
    assert not bad, (
        "Function ``_haiku_classify`` should be renamed (e.g. "
        "``_classify_events``). Found in:\n  " + "\n  ".join(bad)
    )


def _haiku_claims_off_route(text: str) -> list[str]:
    """Each place ``text`` names Haiku that is not the background route:
    the 200 characters before it must name the ``background`` route."""
    bad = []
    for m in re.finditer(r"\bClaude Haiku\b|\bHaiku\b", text):
        before = text[max(0, m.start() - 200):m.start()]
        if not any(route in before for route in HAIKU_ROUTES):
            line = text.count("\n", 0, m.start()) + 1
            bad.append(f"CLAUDE.md:{line}: …{text[max(0, m.start() - 60):m.end() + 20]}…")
    return bad


def test_claude_md_names_haiku_only_as_the_background_route():
    """The Claude provider is production's now,
    and the route table puts Haiku 5.5 on the background route alone (the
    benchmark's set R): CLAUDE.md may name it there and nowhere else, and
    the table must agree."""
    from services.claude_routing import DEFAULT_ROUTES

    assert DEFAULT_ROUTES["background"].model.startswith("claude-haiku")
    assert tuple(p for p, r in DEFAULT_ROUTES.items() if r.model.startswith("claude-haiku")) == HAIKU_ROUTES
    path = REPO_ROOT / "CLAUDE.md"
    if not path.exists():
        return
    bad = _haiku_claims_off_route(path.read_text())
    assert not bad, "CLAUDE.md names Haiku off the background route:\n  " + "\n  ".join(bad[:30])


def test_the_check_catches_a_haiku_claim_off_the_background_route():
    assert _haiku_claims_off_route("`mind` on Haiku 5.5 at medium")
    assert not _haiku_claims_off_route("`pulse` on Haiku 5.5 at high")
    assert _haiku_claims_off_route("uses Claude Haiku for triage")
    assert not _haiku_claims_off_route("`background` (extraction, entities) on Haiku 5.5 at high")
