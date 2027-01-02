"""``memory`` — memories and documents in one tool (docs/architecture/memory.md).

Each action wraps today's implementation in ``services.graph.tools``:

| action | wraps |
|---|---|
| search | ``remember_search`` + ``search_documents`` (``list_documents`` for an empty documents query); \
``kind=promises`` lists his own open commitments with their ids, ``about=owner`` the owner's |
| history | ``look_back``: what he did and what came of it, searched; ``id`` is one wake whole |
| runs / tell_run | ``one_edward``: what his other runs are doing now, and word to one still going |
| remember | ``remember`` |
| update | ``remember_update`` (text, horizon; ``until="now"`` retires) + ``update_memory_confidence``, type and about; \
several ids at once for anything but the text |
| undo | ``change_history.undo``: the last change of a memory or a page put back; a closed commitment opens again |
| close | ``close_intention``; a commitment id (or several, comma-separated) closes the commitment(s) |
| why | ``how_do_i_know`` |
| forget | ``forget_about`` — the owner's own conversation only |
| log | ``services.listening_log``: just listen in live voice, each line to a file, no turn |
| doc_read / doc_write / doc_edit | ``read_document``, ``save_document`` / ``edit_document``, an exact edit |

With ``EDWARD_GUARDRAILS=on`` (the default) what the owner said changes only
in their own turn (``_owners_row_refusal``, also on a confidence change), and
nothing of theirs is hard-deleted from Edward's own turns. His own rows and
pages he changes freely; what stood there before is kept, and ``undo`` puts
it back.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional

from langchain_core.tools import tool

from services.owner import owner_doc, owner_name
from services.toolset import policy as policy_mod
from services.toolset.result import ToolFailure

MEMORY_ACTIONS = ("search", "history", "runs", "tell_run", "remember", "update", "close", "why", "forget", "doc_read", "doc_write", "doc_edit",
                  "undo", "log")
KINDS = ("memories", "documents", "all", "promises")

# Replies of the wrapped tools that are failures without saying "Tool error:".
_FAILURE_HEADS = ("Tool error:", "Failed to", "Could not", "Memory with ID", "Error:")
_NOT_FOUND_TAIL = " not found."


def _legacy():
    from services.graph import tools as legacy

    return legacy


def _checked(reply: Any) -> str:
    text = str(reply if reply is not None else "")
    stripped = text.strip()
    if stripped.startswith(_FAILURE_HEADS) or (stripped.startswith("Document ") and stripped.endswith(_NOT_FOUND_TAIL)):
        raise ToolFailure(stripped.removeprefix("Tool error:").strip())
    return text


def _need(value: Any, name: str, action: str) -> Any:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ToolFailure(f"{action} needs {name}")
    return value


def _now_iso() -> str:
    from services import timezone_utils  # the one clock

    return timezone_utils.utcnow_naive().replace(microsecond=0).isoformat() + "Z"


async def _promises(query: str, owners: bool = False) -> str:
    """What he has said he will do and not closed, oldest first;
    ``owners``: what the owner has."""
    from services import commitment_service as cms

    words = [w for w in query.lower().split() if len(w) > 2]
    rows = [c for c in reversed(await cms.list_commitments(status="open", owner="owner" if owners else "edward", limit=500))
            if not words or any(w in str(c.get("what") or "").lower() for w in words)]
    if not rows:
        return f"No open promise of {f'{owner_name()}’s' if owners else 'yours'}" + (f" matches “{query}”." if words else ".")
    events, pursuits, conversations = await cms._load_sources(rows)
    now = cms._utcnow_naive()
    lines = [cms.janitor_line(c, cms.source_facts(c, events=events, pursuits=pursuits, conversations=conversations,
                                                  now=now), now) for c in rows]
    return (f"{f'{owner_name()}’s' if owners else 'Your'} promises, {len(rows)} open, oldest first. close takes several ids at once (\"done: …\" or "
            "\"dropped: …\"); each stays on record.\n" + "\n".join(lines))


async def _history(query: Optional[str], kind: Optional[str], days: Any, until: Optional[str],
                   id_: Optional[str]) -> str:
    from services import look_back
    from services.timezone_utils import local_naive_to_utc

    if id_:
        whole = await look_back.whole_wake(id_)
        if whole is None:
            raise ToolFailure(f"no wake {id_[:40]!r}: give the id a history line shows (at least 8 characters); a "
                              "call opens with messages(action=\"calls\", id=…)")
        return whole
    kind = (kind or "all").strip().lower()
    if kind not in ("all", look_back.SAID, *look_back.KINDS):
        raise ToolFailure(f"kind must be one of {', '.join((*look_back.KINDS, look_back.SAID))}")
    end = None
    if until:
        try:
            end = datetime.fromisoformat(until.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ToolFailure(f"until must be an ISO time, not {until!r}") from exc
        if end.tzinfo is None:      # he writes the owner's clock
            end = local_naive_to_utc(end)
    try:
        return await look_back.look(query=query, kind=None if kind == "all" else kind, days=days, until=end)
    except (TypeError, ValueError) as exc:
        raise ToolFailure(f"days must be a number, not {days!r}") from exc


async def _search(query: Optional[str], kind: Optional[str], type_: Optional[str], tags: Optional[str],
                  about: Optional[str] = None) -> str:
    legacy = _legacy()
    kind = (kind or "all").strip().lower()
    if kind not in KINDS:
        raise ToolFailure(f"kind must be one of {', '.join(KINDS)}")
    q = (query or "").strip()
    if kind == "promises":
        return await _promises(q, owners=(about or "").strip().lower() in ("owner", owner_name().lower()))
    parts: List[str] = []
    if kind in ("memories", "all"):
        if not q:
            raise ToolFailure("search needs query (what to look for)")
        parts.append(_checked(await legacy.remember_search.ainvoke({"query": q, "memory_type": type_})))
    if kind in ("documents", "all"):
        if q:
            parts.append(_checked(await legacy.search_documents.ainvoke({"query": q, "tags": tags})))
        else:
            parts.append(_checked(await legacy.list_documents.ainvoke({"tags": tags})))
    return "\n\n".join(p for p in parts if p)


async def _update(id_: str, content: Optional[str], until: Optional[str], confidence: Optional[float],
                  type_: Optional[str] = None, about: Optional[str] = None) -> str:
    legacy = _legacy()
    if content is None and until in (None, "") and confidence is None and not type_ and not about:
        raise ToolFailure("update needs content, until, confidence, type or about")
    replies: List[str] = []
    if type_ or about:
        from services.memory_service import VALID_ABOUTS, VALID_MEMORY_TYPES, get_memory_by_id, update_memory

        if type_ and type_ not in VALID_MEMORY_TYPES:
            raise ToolFailure(f"type must be one of {', '.join(sorted(VALID_MEMORY_TYPES))}")
        if about and about not in VALID_ABOUTS:
            raise ToolFailure(f"about must be one of {', '.join(sorted(VALID_ABOUTS))}")
        existing = await get_memory_by_id(id_)
        if existing is None:
            raise ToolFailure(f"no memory with id {id_}")
        refused = legacy._owners_row_refusal(existing, "change")
        if refused:
            raise ToolFailure(refused)
        await update_memory(id_, memory_type=type_, about=about)
        replies.append("ok")
    if confidence is not None:
        from services.memory_service import get_memory_by_id

        existing = await get_memory_by_id(id_)
        if existing is None:
            raise ToolFailure(f"no memory with id {id_}")
        refused = legacy._owners_row_refusal(existing, "change")
        if refused:
            raise ToolFailure(refused)
        try:
            value = float(confidence)
        except (TypeError, ValueError) as exc:
            raise ToolFailure("confidence must be a number from 0 to 1") from exc
        replies.append(_checked(await legacy.update_memory_confidence.ainvoke(
            {"memory_id": id_, "new_confidence": value})))
    if content is not None or until not in (None, ""):
        horizon = until
        if isinstance(horizon, str) and horizon.strip().lower() == "now":
            horizon = _now_iso()
        replies.append(_checked(await legacy.remember_update.ainvoke(
            {"memory_id": id_, "new_content": content, "valid_until": horizon})))
    return "; ".join(r for r in replies if r) or "ok"


async def _update_each(ids: List[str], until: Optional[str], confidence: Optional[float], type_: Optional[str],
                       about: Optional[str]) -> str:
    """The same change to several memories; each that failed is named."""
    done, failed = [], []
    for mid in ids:
        try:
            await _update(mid, None, until, confidence, type_, about)
            done.append(mid)
        except ToolFailure as exc:
            failed.append(f"{mid}: {exc}")
    if not done:
        raise ToolFailure("; ".join(failed))
    return f"ok ({len(done)} changed)" + (f". Not changed — {'; '.join(failed)}" if failed else "")


async def _undo(raw: str) -> str:
    from services import change_history, commitment_service

    said = []
    for one in dict.fromkeys(_ids(raw)):
        if await commitment_service.get_commitments([one]):
            said.append(f"ok (commitment {one} is open again)" if await commitment_service.reopen_commitment(one)
                        else f"commitment {one} is open already")
            continue
        said.append(await change_history.undo(one) or f"no change on record for {one}")
    if not any(s.startswith("ok") for s in said):
        raise ToolFailure("; ".join(said) or "no id given")
    return "; ".join(said)


async def _seen_in_chats(document_id: str) -> str:
    """What a chat sees of the page just written, or "" (a page no turn carries)."""
    from services.document_service import get_state_documents
    from services.graph.streaming import page_reach

    try:
        reach = page_reach(await get_state_documents(), document_id)
    except Exception as exc:  # noqa: BLE001 — the edit is done either way
        print(f"[memory] page reach unavailable: {type(exc).__name__}: {exc}")
        return ""
    return f"\n{reach}" if reach else ""


def _match_lines(content: str, old: str, limit: int = 10) -> str:
    """Each place ``old`` starts, as "occurrence k, line n: <that line>"."""
    lines = content.split("\n")
    out, start = [], 0
    while len(out) < limit:
        at = content.find(old, start)
        if at < 0:
            break
        n = content.count("\n", 0, at) + 1
        out.append(f"occurrence {len(out) + 1}, line {n}: {lines[n - 1][:160]}")
        start = at + max(len(old), 1)
    return "\n".join(out)


async def _doc_edit(id_: str, old: Optional[str], new: Optional[str], append: Optional[str],
                    occurrence: Optional[int] = None) -> str:
    from services.document_service import get_document_by_id, update_document

    if old is None and append is None:
        raise ToolFailure("doc_edit needs old + new (an exact replacement) or append")
    doc = await get_document_by_id(id_)
    if doc is None:
        raise ToolFailure(f"no document with id {id_}")
    content = doc.content or ""
    if old is not None:
        # The failure shows each match, and ``occurrence`` (1-based) picks one.
        count = content.count(old)
        if count == 0:
            raise ToolFailure(f"the text to replace appears 0 times in \"{doc.title}\"; read it and quote it exactly")
        if occurrence in (None, "") and count > 1:
            raise ToolFailure(f"the text to replace appears {count} times in \"{doc.title}\"; quote more of it, "
                              f"or pass occurrence (1–{count}):\n{_match_lines(content, old)}")
        try:
            k = int(occurrence) if occurrence not in (None, "") else 1
        except (TypeError, ValueError) as exc:
            raise ToolFailure(f"occurrence must be a number from 1 to {count}") from exc
        if not 1 <= k <= count:
            raise ToolFailure(f"occurrence must be from 1 to {count} (the text appears {count} times):\n"
                              f"{_match_lines(content, old)}")
        at = content.find(old)
        for _ in range(k - 1):
            at = content.find(old, at + len(old))
        content = content[:at] + (new or "") + content[at + len(old):]
    if append:
        content = content.rstrip("\n") + "\n" + append
    updated = await update_document(document_id=id_, content=content)
    if not updated:
        raise ToolFailure(f"no document with id {id_}")
    return f'Document updated: "{updated.title}" (ID: {updated.id})' + await _seen_in_chats(id_)


async def _log(title: Optional[str], content: Optional[str], outcome: Optional[str]) -> str:
    from services import listening_log
    from services.graph.tools import get_current_conversation_id

    cid = get_current_conversation_id()
    if not cid:
        raise ToolFailure("log needs a chat, and this turn has none")
    if (outcome or "").strip():
        row = listening_log.stop(cid)
        if row is None:
            raise ToolFailure("no log is open in this chat")
        text = row["text"]
        cut = "" if len(text) <= listening_log.READBACK_CHARS else "\n[more in the file]"
        return (f"Log ended: {row['lines']} lines, kept in {row['path']}. A misheard word is in it as it was heard.\n"
                f"{text[:listening_log.READBACK_CHARS]}{cut}")
    row = listening_log.start(cid, title or "Log", (content or "").splitlines())
    return (f"Listening. From now on what is said in live voice in this chat goes line by line to {row['path']} "
            f"({row['lines']} in it so far), with no reply from you, until you end it with log + outcome. A sentence "
            "with your name in it still comes to you, so they need to know to say \"Edward\" to get you back. "
            "Half an hour of quiet ends it too. Typed messages are answered as always.")


def _ids(raw: str) -> List[str]:
    return [p for p in (x.strip() for x in str(raw or "").replace(";", ",").replace(" ", ",").split(",")) if p]


async def _commitments_named(raw: str) -> List[dict]:
    """The commitments ``raw`` names (one id or several), or [] when it names
    none — then the id is a memory's."""
    from services import commitment_service

    return await commitment_service.get_commitments(_ids(raw))


def _outcome_status(outcome: str) -> tuple[str, str]:
    """("done" | "dropped", the reason kept on the row) from "done: …" or
    "dropped: …". Anything else is done, with the whole outcome as why."""
    text = (outcome or "").strip()
    head, _, rest = text.partition(":")
    word = head.strip().lower()
    if word in ("dropped", "drop", "dead", "stale", "abandoned"):
        return "dropped", (rest.strip() or text)
    if word in ("done", "finished", "kept"):
        return "done", (rest.strip() or text)
    return "done", text


async def _close_commitments(found: List[dict], raw: str, outcome: str) -> str:
    from services import commitment_service

    status, why = _outcome_status(outcome)
    named = _ids(raw)
    known = {c["id"]: c for c in found}
    unknown = [i for i in named if i not in known]
    closed, already = [], []
    for cid in named:
        c = known.get(cid)
        if c is None:
            continue
        if c.get("status") != "open":
            already.append(f"{cid} ({c.get('status')})")
            continue
        if await commitment_service.close_commitment(cid, status, reason=why):
            closed.append(cid)
    parts = [f"ok ({len(closed)} commitment(s) closed as {status}; the reason is kept on each row)"]
    if already:
        parts.append(f"already closed: {', '.join(already)}")
    if unknown:
        parts.append(f"no commitment with id {', '.join(unknown)}")
    if not closed:
        raise ToolFailure("; ".join(parts[1:]) or "nothing was closed")
    return "; ".join(parts)


async def _close(raw: str, outcome: str) -> str:
    """Close every id named, commitments and intentions alike. What closed
    is said first, then each that did not, with why."""
    from services.graph import tools as legacy

    commitments = await _commitments_named(raw)
    owed = {c["id"] for c in commitments}
    others = [i for i in dict.fromkeys(_ids(raw)) if i not in owed]
    said, failed = [], []

    async def one(ids: str, closing) -> None:
        try:
            said.append(_checked(await closing))
        except ToolFailure as exc:
            failed.append(f"{ids}: {exc}")

    if commitments:
        named = ", ".join(c["id"] for c in commitments)
        await one(named, _close_commitments(commitments, named, outcome))
    for mid in others:
        await one(mid, legacy.close_intention.ainvoke({"memory_id": mid, "outcome": outcome}))
    if not said:
        raise ToolFailure("; ".join(failed) if len(failed) > 1 else failed[0].partition(": ")[2] if failed else "no id given")
    return "; ".join(said) + (f". Not closed — {'; '.join(failed)}" if failed else "")


async def _redate_commitment(c: dict, until: Optional[str], content: Optional[str]) -> str:
    from services import commitment_service

    words, horizon = (content or "").strip(), (until or "").strip()
    if not words and not horizon:
        raise ToolFailure("update on a commitment needs until (its new due time, ISO) or content (its new words)")
    if words:
        if not await commitment_service.reword_commitment(c["id"], words):
            raise ToolFailure(f"commitment {c['id']} could not be reworded")
        if not horizon:
            return f"ok (commitment {c['id']} reworded; the old words are kept on the row)"
    try:
        due = datetime.fromisoformat(horizon.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolFailure(f"until must be an ISO time, not {horizon!r}") from exc
    if c.get("status") != "open":
        raise ToolFailure(f"commitment {c['id']} is already {c.get('status')}")
    if not await commitment_service.redate_commitment(c["id"], due):
        raise ToolFailure(f"commitment {c['id']} could not be re-dated")
    return f"ok (commitment {c['id']} is now due {due.isoformat()}; the old date is kept on the row)"


async def memory_impl(action: str, query: Optional[str] = None, kind: Optional[str] = None,
                      content: Optional[str] = None, type: Optional[str] = None, about: Optional[str] = None,
                      origin: Optional[str] = None, until: Optional[str] = None,
                      confidence: Optional[float] = None, id: Optional[str] = None,
                      outcome: Optional[str] = None, claim: Optional[str] = None, title: Optional[str] = None,
                      tags: Optional[str] = None, old: Optional[str] = None, new: Optional[str] = None,
                      append: Optional[str] = None, confirm: Optional[bool] = None,
                      importance: Optional[float] = None, occurrence: Optional[int] = None,
                      days: Optional[float] = None) -> str:
    legacy = _legacy()
    act = (action or "").strip().lower()
    if act not in MEMORY_ACTIONS:
        raise ToolFailure(f"action must be one of {', '.join(MEMORY_ACTIONS)}")
    if act == "search":
        return await _search(query, kind, type, tags, about)
    if act == "history":
        return await _history(query, kind, days, until, id)
    if act in ("runs", "tell_run"):
        from services import one_edward

        try:
            return one_edward.runs_text(id) if act == "runs" else one_edward.tell(
                _need(id, "id (a run's, or all)", act), _need(content, "content", act))
        except LookupError as exc:
            raise ToolFailure(str(exc)) from exc
    if act == "remember":
        args: dict = {"content": _need(content, "content", act), "memory_type": type or "context",
                      "about": about or "self", "origin": origin or "thought", "valid_until": until,
                      "confidence": confidence}
        if importance is not None:
            args["importance"] = importance
        return _checked(await legacy.remember.ainvoke(args))
    if act == "update":
        commitments = await _commitments_named(_need(id, "id", act))
        if len(commitments) == 1 and confidence is None:
            return await _redate_commitment(commitments[0], until, content)
        ids = _ids(id)
        if len(ids) > 1:
            if content is not None:
                raise ToolFailure("new words go to one memory at a time; several ids share until, type, about or confidence")
            return await _update_each(ids, until, confidence, type, about)
        return await _update(ids[0], content, until, confidence, type, about)
    if act == "undo":
        return await _undo(_need(id, "id (a memory's, a page's or a commitment's)", act))
    if act == "close":
        return await _close(_need(id, "id", act), _need(outcome, "outcome", act))
    if act == "why":
        if not (id or claim or query):
            raise ToolFailure("why needs id (a memory id) or claim")
        return _checked(await legacy.how_do_i_know.ainvoke({"memory_id": id, "claim": claim or (query if not id else None)}))
    if act == "forget":
        policy = policy_mod.current_policy()
        if not policy.may_forget():
            raise ToolFailure(f"forget runs only in {owner_name()}'s own conversation with you, when they ask; "
                              "to retire a memory of yours, update it with until=\"now\"")
        subject = _need(query or claim or content, "query (who or what to forget)", act)
        return _checked(await legacy.forget_about.ainvoke(
            {"subject": subject, "confirm": bool(confirm), "include_documents": (kind or "").lower() in ("documents", "all")}))
    if act == "doc_read":
        return _checked(await legacy.read_document.ainvoke({"document_id": _need(id, "id", act)}))
    if act == "doc_write":
        if id:
            if content is None and title is None and tags is None:
                raise ToolFailure("doc_write to an existing document needs content, title or tags")
            return _checked(await legacy.edit_document.ainvoke(
                {"document_id": id, "title": title, "content": content, "tags": tags})) + await _seen_in_chats(id)
        return _checked(await legacy.save_document.ainvoke(
            {"title": _need(title, "title", act), "content": _need(content, "content", act), "tags": tags}))
    if act == "log":
        return await _log(title, content, outcome)
    # doc_edit
    return await _doc_edit(_need(id, "id", act), old, new, append, occurrence)


@tool
@owner_doc
async def memory(action: str, query: Optional[str] = None, kind: Optional[str] = None,
                 content: Optional[str] = None, type: Optional[str] = None, about: Optional[str] = None,
                 origin: Optional[str] = None, until: Optional[str] = None, confidence: Optional[float] = None,
                 id: Optional[str] = None, outcome: Optional[str] = None, claim: Optional[str] = None,
                 title: Optional[str] = None, tags: Optional[str] = None, old: Optional[str] = None,
                 new: Optional[str] = None, append: Optional[str] = None, confirm: Optional[bool] = None,
                 occurrence: Optional[int] = None, days: Optional[float] = None) -> str:
    """What you know and what you did. Search before you assume; remember what will matter later.

    action:
      search — query (+ kind memories|documents|all|promises, type, tags); an empty documents or promises query
        lists them (promises: yours, about=owner {OWNER}'s);
      history — what you did and what came of it: query = any words, kind calls|texts|notes|talks|jobs|made|wakes|
        reactions (emoji {OWNER} put on what you said),
        days back (7, up to 30), until; id = one wake whole; kind said = your own words whole, in a row,
        with what they answered (how you sound);
      runs — your other runs, now and in the last hour: what each is for and its steps; id = one whole;
      tell_run — id (or all) + content: word to a run still going, read before its next step;
      remember — content, type (fact|preference|context|instruction|intention), about (self|owner|contact|world),
        origin (thought|read|did), until (ISO time it stops applying), confidence;
      update — a memory (what {OWNER} said changes only when they ask): id + content, until ("now" retires it; a commitment's new due), type, about,
        confidence (several ids at once, but for content);
      undo — id of a memory, page or commitment: puts its last change back (every change is kept);
      close — id + outcome: closes an intention or commitments, history kept (ids comma-separated; "done: …"/"dropped: …");
      why — id or claim: where a memory came from (answer "how do you know" only from this);
      forget — query: only when {OWNER} asks, in their own conversation; first call previews, confirm=true deletes;
      doc_read — id; doc_write — title + content (new) or id + fields; doc_edit — id + old/new (exact; occurrence
        n of a repeat) or append. "Edward: state" is yours to keep current; the tag archive keeps an old page
        out of the way, still found by search;
      log — just listen: live voice here is written down with no reply until you end it. title, content = lines
        already said; outcome ends it and reads it back."""
    return await memory_impl(action=action, query=query, kind=kind, content=content, type=type, about=about,
                             origin=origin, until=until, confidence=confidence, id=id, outcome=outcome,
                             claim=claim, title=title, tags=tags, old=old, new=new, append=append, confirm=confirm,
                             occurrence=occurrence, days=days)
