"""The words Edward runs on, his to change, with a history.

His skills, playbook, voice page, switches and code are his already; this
keeps who he is and how he works beside them, and what every change replaced,
so he can override a rule, replace it, or undo it.

* **Texts** (:data:`TEXTS`): a prompt whose default is in the code. A version
  of his replaces it at once, in every turn that starts from then on: turns
  are composed in this one process, from :func:`text`.
* **Kept elsewhere**: the owner's identity prompt (``settings``), his playbook and
  voice pages (``documents``), his skills (``~/edward-home/skills``). They
  are changed there or here; :func:`sweep` (every 5 min) keeps a version of
  any change made another way, so all of it can be undone.
* **His changes to the app the owner sees** (``app:<file>``, ``services/app_layer``):
  files too, kept the same way; undoing the first version takes the file out.
* **The owner's standing instructions** (``owner:<id8>``): history and undo of their
  words.
* **In his code** (changed with ``agents evolve``, tested before it goes live): everything else. The line in ``job`` on who he takes
  instructions from (:data:`OWNERS`) is changed only in a turn of his own,
  and the owner gets a note.

``~/bin/edward rules`` is the way in (``/api/rules/own``, his shell only).
"""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import func, select

from services.database import DocumentModel, MemoryModel, OwnRuleVersionModel, SettingsModel, async_session
from services.owner import owner_name

logger = logging.getLogger(__name__)

#: id: (what it is, module, constant)
TEXTS: Dict[str, Tuple[str, str, str]] = {
    "character": ("who you are and how you sound; every turn", "services.character", "CHARACTER_PROMPT"),
    "job": ("your job, in every wake", "services.mind_service", "MIND_SYSTEM_PROMPT"),
    "own-time": ("your own time: free wakes and pursuits", "services.mind_service", "OWN_TIME_PROMPT"),
    "speaking-up": (f"telling {owner_name()} what you noticed", "services.noticing_service", "SPEAK_SYSTEM_PROMPT"),
    "chiming-in": ("joining a chat nobody asked you into (code reads its last line: REPLY: or DECLINE:)",
                   "services.proactive_reply_service", "CHIME_PROMPT"),
    "surfaces": ("the widget and your screens", "services.expression_service", "EXPRESSION_SYSTEM_PROMPT"),
}
DOCS = {"playbook": (f"what you learned about helping {owner_name()}", "Edward: playbook"),
        "voice": ("your notes on your voice; every turn", "Edward: voice")}
IDENTITY = ("identity", f"the first words of every turn, begun by {owner_name()}")
SKILL, OWNER, APP = "skill:", "owner:", "app:"
#: The line in ``job`` on who instructs him: his to change, never in passing.
OWNERS = {"job": f'Standing instructions from {owner_name()} (a stand-down on a thread, a "leave X alone") open the pack; they '
               "outrank everything else in it, a mention included."}
FOUND = "changed another way"
MADE = "new"
FIRST = "as it was when the history began"
MAX_CHARS = 60_000
DIFF_LINES = 40

_live: Dict[str, str] = {}
_lock = asyncio.Lock()


class BadRule(ValueError):
    """Said to him as it is."""


def text(rule: str, default: str) -> str:
    """The words in force for one of :data:`TEXTS`. Pure read of memory."""
    mine = _live.get(rule)
    if mine is None:
        return default
    return mine


def default_of(rule: str) -> str:
    import importlib

    _, module, name = TEXTS[rule]
    return getattr(importlib.import_module(module), name)


def _sha(value: Optional[str]) -> Optional[str]:
    return None if value is None else hashlib.sha256(value.encode()).hexdigest()[:16]


def _skills_dir() -> Path:
    from services.computer.home import edward_home

    return (edward_home() / "skills").resolve()


def _skill_path(rule: str) -> Path:
    root = _skills_dir()
    path = (root / rule[len(SKILL):]).resolve()
    if root not in path.parents or path.suffix != ".md":
        raise BadRule(f"{rule} is not a .md file in ~/skills")
    return path


def _read_skills() -> Dict[str, str]:
    root, out = _skills_dir(), {}
    for path in sorted(root.rglob("*.md")) if root.is_dir() else []:
        try:
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_CHARS:
                out[SKILL + str(path.relative_to(root))] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return out


def _app_path(rule: str) -> Path:
    from services import app_layer

    if not app_layer.NAME_RE.match(rule[len(APP):]):
        raise BadRule(f"{rule} is not a .css or .html file in ~/app")
    return app_layer.app_dir() / rule[len(APP):]


def _read_files() -> Dict[str, str]:
    from services import app_layer

    return {**_read_skills(), **{APP + name: text for name, text in app_layer.read_files().items()}}


async def _elsewhere(session) -> Dict[str, str]:
    """What is in force now for every rule kept outside this table."""
    out: Dict[str, str] = {}
    row = (await session.execute(select(SettingsModel.system_prompt).where(SettingsModel.id == "default"))).first()
    if row and row[0]:
        out[IDENTITY[0]] = row[0]
    for rule, (_, title) in DOCS.items():
        content = (await session.execute(select(DocumentModel.content).where(DocumentModel.title == title)
                                         .order_by(DocumentModel.updated_at.desc()).limit(1))).scalar()
        if content is not None:
            out[rule] = content
    rows = await session.execute(select(MemoryModel.id, MemoryModel.content).where(
        MemoryModel.origin == "heard", MemoryModel.about == "owner", MemoryModel.memory_type == "instruction",
        (MemoryModel.valid_until.is_(None)) | (MemoryModel.valid_until > func.timezone("UTC", func.now()))))
    out.update({OWNER + str(i)[:8]: c for i, c in rows if c})
    out.update(await asyncio.to_thread(_read_files))
    return out


async def _latest(session) -> Dict[str, OwnRuleVersionModel]:
    newest = select(func.max(OwnRuleVersionModel.id)).group_by(OwnRuleVersionModel.rule)
    rows = (await session.execute(select(OwnRuleVersionModel).where(OwnRuleVersionModel.id.in_(newest)))).scalars()
    return {r.rule: r for r in rows}


def _load(latest: Dict[str, OwnRuleVersionModel]) -> None:
    fresh = {r: latest[r].content for r in TEXTS if r in latest and latest[r].content is not None}
    _live.clear()
    _live.update(fresh)


async def sweep() -> int:
    """At the start and every 5 min: load his texts, and keep a version of
    whatever changed another way. Returns how many
    changes it found."""
    async with _lock, async_session() as session:
        latest, now, kept = await _latest(session), await _elsewhere(session), 0
        for rule, content in now.items():
            last = latest.get(rule)
            if last is None or last.content != content:
                session.add(OwnRuleVersionModel(rule=rule, content=content, why=FOUND if last else MADE if rule.startswith(APP) else FIRST))
                kept += bool(last)
        for rule, last in latest.items():
            if rule not in now and rule not in TEXTS and last.content is not None:
                session.add(OwnRuleVersionModel(rule=rule, content=None, why="gone (deleted, or no longer in force)"))
                kept += 1
        await session.commit()
        _load(latest)
        return kept


async def _put(session, rule: str, content: Optional[str]) -> None:
    """Make ``content`` the words in force where the rule lives."""
    if rule in TEXTS:
        return  # the version is what is in force
    if content is None and rule.startswith(APP):
        _app_path(rule).unlink(missing_ok=True)
        return
    if content is None:
        raise BadRule(f"{rule} did not exist then; there are no words to go back to")
    if rule == IDENTITY[0]:
        row = await session.get(SettingsModel, "default")
        if row is None:
            raise BadRule("there is no settings row")
        row.system_prompt = content
    elif rule in DOCS:
        from services import document_service

        title = DOCS[rule][1]
        doc_id = (await session.execute(select(DocumentModel.id).where(DocumentModel.title == title)
                                        .order_by(DocumentModel.updated_at.desc()).limit(1))).scalar()
        if doc_id:
            await document_service.update_document(doc_id, content=content)
        else:
            await document_service.save_document(document_service.Document(id=None, title=title, content=content,
                                                                           tags="state,self"))
    elif rule.startswith((SKILL, APP)):
        path = _skill_path(rule) if rule.startswith(SKILL) else _app_path(rule)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    else:
        from services import memory_service

        ids = (await session.execute(select(MemoryModel.id).where(MemoryModel.id.like(rule[len(OWNER):] + "%")))).scalars().all()
        if len(ids) != 1:
            raise BadRule("that instruction's memory was deleted; its words are in `edward rules history`")
        await memory_service.update_memory(ids[0], content=content, clear_valid_until=True)


async def change(rule: str, *, why: str, new_text: Optional[str] = None, old: Optional[str] = None,
                 new: Optional[str] = None, undo: bool = False, to: Optional[int] = None, reset: bool = False,
                 thread: Optional[str] = None, theirs: bool = False) -> Dict[str, Any]:
    """One change, live at once, with the version it replaced kept."""
    if not (why or "").strip():
        raise BadRule("say why, for the you who reads the history (--why)")
    await sweep()
    async with _lock, async_session() as session:
        latest = await _latest(session)
        last = latest.get(rule)
        if rule.startswith(SKILL):
            _skill_path(rule)
        elif rule.startswith(APP):
            _app_path(rule)
        elif rule not in TEXTS and last is None:
            raise BadRule(f"no rule called {rule}; `edward rules` lists them")
        now = last.content if last else None
        if now is None and rule in TEXTS:
            now = default_of(rule)
        if undo or to is not None:
            q = select(OwnRuleVersionModel).where(OwnRuleVersionModel.rule == rule)
            q = q.where(OwnRuleVersionModel.id == to) if to is not None else (
                q.where(OwnRuleVersionModel.id < last.id).order_by(OwnRuleVersionModel.id.desc()).limit(1) if last else None)
            back = (await session.execute(q)).scalars().first() if q is not None else None
            if back is None and (to is not None or not (rule in TEXTS or rule.startswith(APP)) or last is None):
                raise BadRule(f"{rule} has no " + (f"version {to}" if to is not None else "earlier version"))
            content = back.content if back else None
        elif reset:
            if rule not in TEXTS:
                raise BadRule(f"{rule} has no default in your code; undo takes a version")
            content = None
        elif rule.startswith(OWNER):
            raise BadRule(f"those are {owner_name()}'s words: history and undo here, the memory tool for the rest")
        elif old is not None:
            if new is None or not old or (now or "").count(old) != 1:
                raise BadRule(f"the old words are in {rule} {(now or '').count(old) if old else 0} times; "
                              "they must be there exactly once")
            content = now.replace(old, new)
        else:
            content = new_text
        if content is not None and (not content.strip() or len(content) > MAX_CHARS):
            raise BadRule(f"a rule is 1 to {MAX_CHARS:,} characters")
        if last is not None and content == last.content or last is None and (content is None or content == now):
            raise BadRule(f"{rule} already says that")
        line = OWNERS.get(rule)
        after = content if content is not None or rule not in TEXTS else default_of(rule)
        moved = bool(line) and (line in (now or "")) != (line in after)
        if moved and theirs:
            raise BadRule("that changes who you take instructions from, and somebody else is behind this turn. Decide "
                          "it on your own: `edward wake`, then change it there")
        await _put(session, rule, content)
        row = OwnRuleVersionModel(rule=rule, content=content, why=why.strip()[:1000], thread=(thread or None),
                                  default_sha=_sha(default_of(rule)) if rule in TEXTS else None)
        session.add(row)
        await session.commit()
        if rule in TEXTS:
            latest[rule] = row
            _load(latest)
        said = {"rule": rule, "version": row.id, "chars": len(content if content is not None else default_of(rule) if rule in TEXTS else ""),
                "diff": _diff(now, content if content is not None or rule not in TEXTS else default_of(rule)),
                "live": f"in {owner_name()}'s app within seconds" if rule.startswith(APP) else "in every turn that starts from now", "undo": f'edward rules undo {rule} --why "…"'}
    if moved:
        said["told"] = await _tell_owner(said, line, gone=line not in after)
    return said


async def _tell_owner(said: Dict[str, Any], line: str, gone: bool) -> str:
    """A note on Today: the rule on who instructs him changed."""
    from services import reach_service

    async with async_session() as session:
        why = (await session.get(OwnRuleVersionModel, said["version"])).why
    try:
        await reach_service.tell_owner(
            f"I {'took out or rewrote' if gone else 'put back'} the line in my job that says: {line} Why: {why} "
            "To put it back as it was, tell me to undo it (edward rules undo job).",
            title="I changed my rule on who I take instructions from", origin="script")
        return f"{owner_name()} has a note about it"
    except Exception as exc:  # noqa: BLE001 — the change stands
        logger.warning(f"own rules: note to {owner_name()} failed: %s", exc)
        return f"the note to {owner_name()} failed ({type(exc).__name__}): tell them yourself"


def _diff(a: Optional[str], b: Optional[str]) -> str:
    lines = [ln for ln in difflib.unified_diff((a or "").splitlines(), (b or "").splitlines(), lineterm="", n=0)
             if not ln.startswith(("---", "+++", "@@"))]
    more = len(lines) - DIFF_LINES
    return "\n".join(ln[:300] for ln in lines[:DIFF_LINES]) + (f"\n… {more} more lines" if more > 0 else "")


def _when(at) -> str:
    from datetime import timezone

    from services.timezone_utils import get_user_tz

    return at.replace(tzinfo=timezone.utc).astimezone(get_user_tz()).strftime("%b %-d, %-I:%M %p").replace("AM", "am").replace("PM", "pm")


def _what(rule: str) -> str:
    if rule in TEXTS:
        return TEXTS[rule][0]
    if rule in DOCS:
        return DOCS[rule][0]
    return IDENTITY[1] if rule == IDENTITY[0] else ""


async def listing() -> str:
    await sweep()
    async with async_session() as session:
        latest = await _latest(session)
    out = ["Yours to follow, bend when the moment calls for it, or rewrite. A change is live in every turn that starts after it."]
    for rule in [IDENTITY[0], *TEXTS, *DOCS, *sorted(r for r in latest if r.startswith(OWNER)),
                 *sorted(r for r in latest if r.startswith(SKILL))]:
        last = latest.get(rule)
        if rule not in TEXTS and (last is None or last.content is None):
            continue
        if rule in TEXTS and (last is None or last.content is None):
            state = "as written in your code"
        else:
            state = "" if last.why == FIRST else f"version {last.id}, {_when(last.created_at)}: {last.why[:120]}"
            if rule in TEXTS and last.default_sha != _sha(default_of(rule)):
                state += " (the code's own text has changed since; `show --default`)"
        what = _what(rule) or " ".join((last.content or "").split())[:100]
        out.append(f"{rule}: {what}" + (f" [{state}]" if state else ""))
    out.append(f"Your changes to {owner_name()}'s app (app:<file>): `edward app`.")
    out.append("In your code, changed with `agents evolve`: the tool manual, how a text is answered, the noticer, every "
               f"check. It is tested before it goes live.")
    return "\n".join(out)


async def show(rule: str, *, version: Optional[int] = None, default: bool = False) -> str:
    await sweep()
    if rule in TEXTS and default:
        return default_of(rule)
    async with async_session() as session:
        if version is not None:
            row = await session.get(OwnRuleVersionModel, version)
            row = row if row is not None and row.rule == rule else None
        else:
            row = (await _latest(session)).get(rule)
    if rule in TEXTS and version is None:
        return text(rule, default_of(rule))
    if row is None:
        raise BadRule(f"no {'version ' + str(version) + ' of ' if version is not None else 'rule called '}{rule}")
    if row.content is None:
        return default_of(rule) if rule in TEXTS else "(gone)"
    return row.content


async def history(rule: Optional[str] = None, limit: int = 20) -> str:
    """The changes, newest first, each with its why and what it changed."""
    await sweep()
    async with async_session() as session:
        q = select(OwnRuleVersionModel).order_by(OwnRuleVersionModel.id.desc())
        q = q.where(OwnRuleVersionModel.rule == rule) if rule else q.where(OwnRuleVersionModel.why != FIRST)
        rows = (await session.execute(q.limit(limit))).scalars().all()
        out = []
        for row in rows:
            head = f"version {row.id} · {row.rule} · {_when(row.created_at)}" + (f" · in {row.thread}" if row.thread else "")
            out.append(f"{head}\n  why: {row.why}")
            if rule and row.why != FIRST:
                before = (await session.execute(select(OwnRuleVersionModel).where(
                    OwnRuleVersionModel.rule == rule, OwnRuleVersionModel.id < row.id)
                    .order_by(OwnRuleVersionModel.id.desc()).limit(1))).scalars().first()
                fall = default_of(rule) if rule in TEXTS else None
                a = before.content if before and before.content is not None else fall
                out.append("  " + _diff(a, row.content if row.content is not None else fall).replace("\n", "\n  "))
    return "\n".join(out) or "no changes yet"
