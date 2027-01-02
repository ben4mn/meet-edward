"""``~/CODE.md``: the map of Edward's own code in one read.

His code is several times what one turn can hold, so the map
says where each thing is handled, then names every service and router with its
size and its docstring's first sentence, then the apps by folder. It is written
at each start from the tree that runs (``self_knowledge.write_self_map``):
names and sizes from the disk, sentences from the first 4 KB of a file, nothing
imported or parsed, so it costs about 0.1 s. A folder that is not there is said.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple
from services.owner import owner_name

MAX_CHARS = 29_500  # under what one tool result shows (``shell.OUTPUT_CAP``)
_HEAD_BYTES = 4_000
# Installed, built or written at run time, not his code; and pictures.
_NOT_CODE = frozenset({"node_modules", "__pycache__", "storage", "data"})
_ASSETS = (".png", ".jpg", ".svg", ".riv", ".webp", ".ico", ".json", ".xcassets", ".resolved")
_SAYS_NOTHING = frozenset({"service", "services", "api", "the", "a", "s", "for", "of", "and", "edward", "persistent",
                           "integration", "routes", "endpoints", "router", "helpers", "shared"})

# Where each thing he does is handled. Paths are under backend/ or the repo;
# ``tests/test_code_map.py`` checks that every file and function is there.
HANDLED: Tuple[Tuple[str, str], ...] = (
    ("What a turn is handed", "services/graph/streaming.py::compose_system_prompt, services/graph/turn_window.py"),
    ("Model and tools, round by round", "services/graph/tool_loop.py::run_tool_loop, services/graph/tool_deadlines.py"),
    ("Your tools and their manual",
     "services/toolset/ (a file each), services/toolset/manual.py, services/toolset/policy.py"),
    (f"Chat with {owner_name()}", "routers/chat.py::chat, services/graph/streaming.py::stream_with_memory_events"),
    (f"A text in Messages (@Edward, {owner_name()}'s self-chat, a reply to you)",
     "services/heartbeat/listener_imessage.py, then services/pings/runner.py::run_ping"),
    ("A text to your own number", "routers/webhooks.py::process_inbound_and_respond"),
    ("A text you answer unasked", "services/proactive_reply_service.py::draft_reply"),
    ("A text or email you send", "services/toolset/messaging.py::send_message, services/toolset/mail.py::send_email"),
    ("A call you place", "services/toolset/call.py, services/call_service.py::start_call"),
    ("A call to you", "services/call_answer.py::handle_ring; the readout after it: services/call_answer.py::readout; "
                      f"that {owner_name()} got it: services/loop_close.py::after_wake"),
    ("What your voice on a call asks you meanwhile", "services/call_ask.py::answer"),
    ("Live voice", "routers/voice_ws.py::voice_websocket, services/voice/"),
    ("A wake: its pack, free time, the nightly", "services/mind_service.py::wake, ::render_pack"),
    ("Noticing what comes in, and whether to speak",
     "services/heartbeat/mind_path.py, services/noticing_service.py::notice_pass, services/speak_gate.py::decide"),
    (f"Telling {owner_name()} (note, push)",
     "services/reach_service.py::tell_owner, services/notes_service.py, services/push_service.py"),
    ("Scheduled events and script jobs", "services/scheduler_service.py, services/scheduled_events_service.py"),
    ("Pursuits", "services/toolset/pursue.py, services/pursuit_service.py, services/pursuit_logic.py"),
    ("Memory: stored, recalled, extracted",
     "services/memory_service.py::retrieve_memories, ::extract_and_store_memories"),
    ("\"Edward: state\", promises, what chats see of it", "services/commitment_service.py, services/graph/streaming.py::page_reach"),
    ("Who you are: character, what you know of yourself", "services/character.py, services/self_knowledge.py"),
    ("Which model and effort",
     "services/claude_routing.py::claude_route; the API client: services/claude_chat_model.py"),
    ("Money", "services/llm_spend.py (ledger, credit), services/llm_pricing.py, services/spend_watch.py (warnings)"),
    ("Your shell, home and editor",
     "services/computer/shell.py, services/computer/home.py, services/computer/editor.py"),
    (f"Your browser, and {owner_name()}'s Chrome",
     "services/headless_browser.py; services/browser_hands.py with chrome-extension/"),
    ("Coding sessions, and changing yourself",
     "services/agents/cli.py, services/agents/evolve.py"),
    ("An Echo", "services/alexa_service.py, routers/alexa.py"),
    ("Today, the screen, the widget, the hub",
     "services/today_service.py, services/screen_service.py, services/expression_service.py, routers/hub.py"),
    ("Tables and their migrations", "services/database.py::init_db"),
    ("Startup, in order", "backend/main.py::lifespan"),
    ("Deploy the web app, restart, watch",
     "frontend/deploy-build.sh, frontend/rollback-build.sh, restart.sh, scripts/health_check.sh"),
    ("Tests", "backend/tests/ (test_<module>.py), backend/tests/conftest.py"),
)

# The other halves of him: one line per folder with its biggest files.
APPS: Tuple[Tuple[str, str], ...] = (
    ("Web app (Next.js)", "frontend"), ("iPhone widget (Scriptable)", "scriptable"), ("Mac app (Swift)", "desktop"),
    ("Chrome extension", "chrome-extension"),
    ("Swift helpers the backend runs", "backend/tools"),
    ("Why each part is the way it is", "docs/architecture"),
)


def tree(root: Path) -> List[Tuple[str, int]]:
    """Every file of the code with its size, by path."""
    found, todo = [], [str(root)]
    while todo:
        with os.scandir(todo.pop()) as entries:
            for e in entries:
                if e.name.startswith(".") or e.name in _NOT_CODE:
                    continue
                if e.is_dir(follow_symlinks=False):
                    todo.append(e.path)
                elif e.is_file(follow_symlinks=False):
                    found.append((os.path.relpath(e.path, root), e.stat(follow_symlinks=False).st_size))
    return sorted(found)


_DOCSTRING = re.compile(r"\A(?:#[^\n]*\n|\s)*[rR]?(\"\"\"|''')(.*?)(?:\1|\Z)", re.S)
_DATED = re.compile(r"\s*\([^()]*(?:20\d\d-\d\d|roadmap|AREA \d|Phase \d|\bW\d\.\d)[^()]*\)")
_OPENER = re.compile(r"^(?:(?:REST )?API(?: endpoints)?|Router|Service) for (?:the )?", re.I)


def headline(path: Path) -> str:
    """The first sentence of a module's docstring, without markup, dates,
    plan references and its own name; ``""`` when it has none."""
    with open(path, "rb") as f:
        m = _DOCSTRING.match(f.read(_HEAD_BYTES).decode("utf-8", errors="replace"))
    if not m:
        return ""
    text = " ".join(m.group(2).strip().split("\n\n", 1)[0].split()).replace("`", "").replace("*", "")
    text = re.split(r"(?<=[^.A-Z])\.(?= |$)", _DATED.sub("", text), maxsplit=1)[0]
    text = re.sub(rf"^{re.escape(path.stem)}(?:\.py)? ?(?:—|:) ", "", text)
    return re.sub(r" for Edward$", "", _OPENER.sub("", text).strip(" .;:"))


def _adds(name: str, about: str) -> bool:
    """Whether a headline says more than the module's name does."""
    return bool(set(re.findall(r"[a-z]+", about.lower())) - set(name.split("_")) - _SAYS_NOTHING)


def _cut(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1].rsplit(" ", 1)[0].rstrip(" .,;:(—") + "…"


def _k(size: int) -> str:
    return f"{size / 1000:.0f}K"


def _folders(files: List[Tuple[str, int]]) -> Dict[str, List[Tuple[str, int]]]:
    by: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for path, size in files:
        folder, _, name = path.rpartition("/")
        by[folder].append((name, size))
    return dict(sorted(by.items()))


_TEXT = (".py", ".ts", ".tsx", ".swift", ".js", ".mjs", ".css", ".sh", ".md", ".html")


def how_big(root: Path) -> str:
    """His size, counted: files and lines by part, and his backend against
    what one turn can hold."""
    root, files, lines = Path(root), tree(Path(root)), defaultdict(int)
    for path, _ in files:
        if path.endswith(_TEXT):
            lines[path.split("/", 1)[0]] += (root / path).read_bytes().count(b"\n")

    def part(name: str, top: str) -> str:
        return f"{name} {lines[top] // 1000}K in {sum(p.startswith(top + '/') for p, _ in files):,}"

    own = sum(s for p, s in files if p.startswith("backend/") and "/tests/" not in p and p.endswith(".py"))
    tests = sum(p.startswith("backend/tests/") for p, _ in files)
    return (f"{sum(lines.values()) // 1000}K lines in {len(files):,} files: {part('backend', 'backend')} ({tests} are "
            f"tests), {part('web app', 'frontend')}, {part('docs', 'docs')}, "
            f"{part('Mac app', 'desktop')}. The backend without its tests is {own / 1e6:.1f}M characters")


def _modules(root: Path, files: List[Tuple[str, int]], width: int, said: Dict[str, str]) -> List[str]:
    lines: List[str] = []
    for top in ("backend/services", "backend/routers"):
        folders = _folders([f for f in files if f[0].startswith(top + "/") and f[0].endswith(".py")])
        if not folders:
            lines.append(f"\n### {top}: not in {root}")
        for folder, modules in folders.items():
            about = said.get(f"{folder}/__init__.py", "")
            lines.append(f"\n### {folder} ({len(modules)} files, {_k(sum(s for _, s in modules))})"
                         + (f": {_cut(about, 90)}" if about else ""))
            for name, size in modules:
                about = said[f"{folder}/{name}"]
                if name != "__init__.py":
                    lines.append(f"{name[:-3]} {_k(size)}" + ("" if about and not _adds(name[:-3], about) else
                                                              f" {_cut(about, width) or '(no docstring)'}"))
    return lines


def _apps(root: Path, files: List[Tuple[str, int]]) -> List[str]:
    lines: List[str] = []
    for title, base in APPS:
        mine = [(p[len(base) + 1:], s) for p, s in files if p.startswith(base + "/") and not p.endswith(_ASSETS)]
        if not mine:
            lines.append(f"\n### {title}, {base}: not in {root}")
            continue
        lines.append(f"\n### {title}, {base}/ ({len(mine)} files, {_k(sum(s for _, s in mine))})")
        folders = _folders(mine)
        shown = 3 if len(mine) > 9 else 1  # a small app is shown whole
        for folder, held in folders.items():
            names = [n.split(".", 1)[0] for n, _ in sorted(held, key=lambda h: -h[1])]
            if len(held) >= shown:
                lines.append(f"{folder or '.'} ({len(held)}): "
                             + (", ".join(sorted(names)) if base.startswith("docs") else _cut(", ".join(names), 50)))
        small = sum(len(held) < shown for held in folders.values())
        lines += [f"and {small} folders of one or two files"] if small else []
    return lines


def render(root: Path) -> str:
    """All of CODE.md for the tree at ``root``, its sentences cut to the
    width that keeps it one read."""
    root = Path(root)
    files = tree(root)
    said = {p: headline(root / p) for p, _ in files
            if p.startswith(("backend/services/", "backend/routers/")) and p.endswith(".py")}
    scripts = _folders([f for f in files if f[0].startswith(("scripts/", "backend/scripts/"))])
    head = [
        "# CODE.md: where things are in your own code",
        "",
        f"Written at every start from the tree you run, {root}; the source to change is the git repo (SELF.md). "
        "A size is in thousands of characters, and one read shows 30K: search first (SELF.md has the command), "
        "then open a long file by line range. Each line is the first sentence of the module's own docstring; the "
        "docstring says the rest.",
        "",
        "## Where each thing is handled (under backend/ unless it says otherwise)",
        *(f"- {what}: {where}" for what, where in HANDLED),
        "",
        "## Every service and router",
    ]
    tail = ["", "## Scripts"] + [f"{folder}: " + ", ".join(n for n, _ in held) for folder, held in scripts.items()] + [
        "", "## The apps and the docs, by folder (files, biggest first)"] + _apps(root, files) + [
        "", "Not listed: backend/tests, the website, pictures, data files."]
    for width in range(100, 20, -2):
        text = "\n".join(head + _modules(root, files, width, said) + tail) + "\n"
        if len(text) < MAX_CHARS:
            break
    return text
