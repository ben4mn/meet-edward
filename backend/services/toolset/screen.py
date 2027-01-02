"""``screen`` — Edward's stage on this Mac's screen, the house screen and the
owner's widget.

Each action dispatches to today's tool body in ``services.graph.tools``:
``compose`` / ``say`` / ``show`` / ``clear`` / ``reset`` / ``bring_up`` →
``compose_screen`` … ``bring_up_screen``; ``widget`` → ``update_widget``;
``widget_picture`` → ``services.widget_picture``; ``state`` →
the widget's and the stage's state (also in the pulse's pack).

``screen="desktop"`` (or ``target="desktop"`` from code) drives Edward for Mac, his
body on the owner's desktop
(``services/desktop_link.py``): ``say`` a line beside him, ``walk_to`` /
``point_at`` a place given in ``line`` (``dock:<app>``, ``window``,
``left``, ``center``, ``right``, ``menubar``, ``home``), ``act`` out moves he picks
(2026-12-29; ``line``: "wave, joyhop", the app knows them and names them when
one is wrong) — no new parameter, so the schemas stay inside their budget —
and ``notify`` a native
notification. It is
still the one ``screen`` tool. ``notify`` reaches
the owner, so the reach rails apply: never from a turn that may not push, never in
quiet hours (22:00–07:00) unless the owner asked, never a secret on his screen. An
app that is closed or does not answer is a ``Tool error``.

``screen="phone"`` is the card a long turn puts on the owner's lock
screen (``services/live_activity.py``): ``say`` writes the line it closes on,
in his words instead of "Done. I left you a note.". A line that reads as
private is a ``Tool error`` that says so, and he may word it again.

``screen="body"`` is what he looks like, on every screen at once
(``services/shapes_service.py``): ``guide`` how to write a shape, ``try`` a
picture only he sees, ``wear`` it, ``keep`` it, ``list``, ``reset``. What to be,
and when, is his. So is how he moves (2026-12-31; ``services/moves_service.py``):
``move`` a list of moves, ``roam`` for a while, ``stay``, and ``face`` for how he
feels (``services/faces_service.py``); left alone he stands
and does small gentle things.

A widget card is remembered (2026-11-09; ``services/widget_cards.py``):
``widget_picture`` and ``widget`` take his own word for the card in ``kind``,
a few words to remember it by in ``title`` (a picture's; a rows card shows
its title) and a riddle's answer in ``line`` — existing parameters, so the
schemas stay inside their budget — and keep a row in ``widget_cards`` that
the pulse reads back. A riddle whose kept answer is on its own card is a
``Tool error`` before anything is drawn.

Carried over unchanged: the owner's hold on the screen (a refusal is now a
``Tool error``), quiet-hours and free-time silence on ``say aloud``, no
``web`` kind. Widget actions are refused while the ``ios_widget`` skill is
off.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from langchain_core.tools import tool

from services.toolset import names, policy as policy_mod
from services.toolset.result import ToolFailure
from services.owner import owner_doc, owner_name

SHOW_KIND_ALIASES = {"heads_up": "alert", "heads-up": "alert"}
SCREEN_ACTIONS = ("compose", "say", "show", "clear", "reset", "bring_up", "widget", "widget_picture",
                  "state", "note", "groceries")
WIDGET_ACTIONS = ("widget", "widget_picture")
#: the owner's widget is the native app, which never ran a
# script, so the Scriptable writer is gone — a script was invisible.
RETIRED_WIDGET_ACTIONS = ("widget_code", "widget_clear")
# What changes something the owner (or the household) sees: a dry run records it.
CHANGING_ACTIONS = frozenset(SCREEN_ACTIONS) - {"state"}

_FAILURE_HEADS = ("Tool error:", "Not changed:", "Could not", "Not said:", "Failed to", "Websites are not drawn")


def _legacy():
    from services.graph import tools as legacy

    return legacy


def _checked(reply: Any) -> str:
    text = str(reply if reply is not None else "")
    if text.strip().startswith(_FAILURE_HEADS):
        raise ToolFailure(text.strip().removeprefix("Tool error:").strip())
    return text


def _drop_none(args: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in args.items() if v is not None}


async def _state() -> str:
    parts: Dict[str, Any] = {}
    try:
        from services.widget_service import get_widget_state

        parts["widget"] = await get_widget_state()
    except Exception as exc:  # noqa: BLE001
        parts["widget"] = f"unreadable ({type(exc).__name__})"
    try:
        from services import screen_service

        for name in ("get_state", "current_state", "state"):
            fn = getattr(screen_service, name, None)
            if callable(fn):
                value = fn()
                if hasattr(value, "__await__"):
                    value = await value
                parts["mac"] = value
                break
    except Exception as exc:  # noqa: BLE001
        parts["mac"] = f"unreadable ({type(exc).__name__})"
    try:
        parts["house"] = await _house_state()
    except Exception as exc:  # noqa: BLE001
        parts["house"] = f"unreadable ({type(exc).__name__})"
    try:
        card: Any = await _last_card()
    except Exception as exc:  # noqa: BLE001
        card = f"unreadable ({type(exc).__name__})"
    from services import moves_service, shapes_service

    parts = {"body": f"{shapes_service.line()} {moves_service.line()}", "widget_card": card, **parts}  # first: the dump is cut at 12K
    return json.dumps(parts, default=str, ensure_ascii=False)[:12000]


async def _last_card() -> Optional[Dict[str, Any]]:
    """The card he drew last and where it came from: how he answers
    "why is that on my widget"."""
    from services import widget_card_store as store
    from services import widget_cards as wc

    cards = await store.recent_cards(limit=1)
    if not cards:
        return None
    c = cards[-1]
    return {"kind": c["kind"], "title": c["title"], "at": c["at"], "why": wc.provenance_phrase(c.get("provenance")),
            "note": c.get("note") or ""}


async def _house_state() -> Dict[str, Any]:
    """The household screen: what is over it, the notes on its home, the lists."""
    from services import hub_canvas_service, hub_messages_service, hub_service

    showing = await hub_canvas_service.current()
    lists = (await hub_service.get_lists())["lists"]
    return {
        "showing": ({"kind": showing.kind, "title": showing.title} if showing else None),
        "notes": [{"to": m["to"], "body": m["body"], "seen_by": m.get("seen_by") or []}
                  for m in await hub_messages_service.current()],
        "lists": {name: [i["text"] for i in items if not i["done"]] for name, items in lists.items()},
    }


async def house_note_impl(body: Optional[str], title: Optional[str], kind: Optional[str], to: Optional[str],
                          seconds: Optional[int]) -> str:
    """A card on the household screen's home, for one person there or everyone."""
    from services import hub_messages_service

    text = (body or "").strip()
    if not text:
        raise ToolFailure("note needs body (one or two sentences)")
    _no_secrets(text, title)
    try:
        note = await hub_messages_service.post(body=text, title=title, kind=(kind or "note").strip().lower(),
                                               to=to, sender="edward", seconds=int(seconds or 0))
    except ValueError as exc:
        raise ToolFailure(str(exc)) from exc
    to_whom = str(note["to"])
    whom = {"both": "everyone", "everyone": "everyone", "owner": owner_name()}.get(to_whom.lower(), to_whom)
    if note.get("duplicate"):
        return f"That note is already on the household screen for {whom}."
    return f"Left on the household screen for {whom}; it stays until they tap it or {note['expires_at'][:16]}Z."


async def house_show_impl(kind: str, screen: Optional[str], body: Optional[str], source: Optional[str],
                          title: Optional[str], seconds: Optional[int]) -> Optional[str]:
    """What only the household screen can be shown or told : one of its own pages, a
    kitchen timer, a website. None for every other kind — the old body
    handles those."""
    if kind not in ("page", "timer", "web") or (screen or "house").strip().lower() != "house":
        return None
    from services import hub_canvas_service, hub_command_service

    try:
        if kind == "page":
            command = await hub_command_service.push("go", page=body or title or source)
            return f"The household screen is turning to {(body or title or source or 'home').strip().lower()} (within a few seconds, if it is on)."
        if kind == "timer":
            command = await hub_command_service.push("timer", label=title or body, seconds=seconds)
            mins = command["seconds"] / 60
            length = f"{mins:g} min" if command["seconds"] >= 60 else f"{command['seconds']} s"
            return f"Started a {length} timer on the household screen: {command['label']}."
        _no_secrets(source, title)
        shown = await hub_canvas_service.show(kind="web", title=title, source=source, seconds=int(seconds or 0))
    except ValueError as exc:
        raise ToolFailure(str(exc)) from exc
    return f"Showing {shown['source']} on the household screen until " + (shown["expires_at"] or "someone closes it") + "."


async def groceries_impl(line: Optional[str], title: Optional[str], kind: Optional[str], dry_run: bool) -> str:
    """Read the household screen's list, add to it, or tick what was bought."""
    from services import hub_list_service, hub_service

    name = hub_list_service.canonical_list(title or "Groceries")
    text = (line or "").strip()
    if not text:
        items = (await hub_service.get_lists())["lists"].get(name, [])
        still = [i["text"] for i in items if not i["done"]]
        return f"{name}: " + (", ".join(still) if still else "nothing on it.")
    if dry_run:
        return f"[dry run] Would have changed the {name} list."
    if (kind or "").strip().lower() in ("done", "bought", "remove", "tick"):
        ticked = await hub_service.close_list_items(name, text, "edward")
        if not ticked:
            raise ToolFailure(f"nothing on {name} matches that; read the list first (groceries with no line)")
        return f"Ticked on {name}: {', '.join(ticked)}."
    result = await hub_service.add_list_item(name, text, "edward")
    if result.get("error"):
        raise ToolFailure("groceries needs line (the items, comma-separated)")
    added = [a["text"] for a in result["added"]]
    bits = []
    if added:
        bits.append(f"Added to {name}: {', '.join(added)}.")
    if result["already"]:
        bits.append(f"Already on it: {', '.join(result['already'])}.")
    return " ".join(bits)


DESKTOP_PLACES = ("window", "left", "center", "right", "menubar", "home", "wander")


def _place(value: Optional[str], what: str) -> str:
    v = (value or "").strip()
    low = v.lower()
    if low in DESKTOP_PLACES:
        return low
    if low.startswith("dock:") and v[5:].strip():
        return "dock:" + v[5:].strip()[:60]
    raise ToolFailure(f"{what} must be dock:<app name> or one of {', '.join(DESKTOP_PLACES)}")


def _no_secrets(*texts: Optional[str]) -> None:
    from services import secret_scan

    if not policy_mod._guarded():
        return  # His call
    for t in texts:
        if t and secret_scan.find_secrets(t):
            raise ToolFailure(f"that would put a secret on {owner_name()}'s screen; leave it out")


async def desktop_impl(action: str, line: Optional[str] = None, to: Optional[str] = None,
                       at: Optional[str] = None, title: Optional[str] = None, body: Optional[str] = None,
                       seconds: Optional[int] = None) -> str:
    """Edward for Mac: say, walk_to, point_at, act, notify (see the module docstring)."""
    from services import desktop_link

    act = (action or "").strip().lower()
    if act not in desktop_link.DESKTOP_ACTIONS:
        raise ToolFailure(f"on the desktop, action must be one of {', '.join(desktop_link.DESKTOP_ACTIONS)}")
    policy = policy_mod.current_policy()
    payload: Dict[str, Any]
    if act == "say":
        text = (line or "").strip()
        if not text:
            raise ToolFailure("say needs line")
        _no_secrets(text)
        payload = {"line": text[:280]}
    elif act == "walk_to":
        payload = {"to": _place(to or line, "the place")}
        if seconds:
            payload["seconds"] = int(seconds)  # how long he stays out; the app takes him home after
    elif act == "point_at":
        payload = {"at": _place(at or to or line, "the place")}
    elif act == "act":
        moves = (line or "").strip()
        if not moves:
            raise ToolFailure('act needs line: your moves in order, e.g. "wave, joyhop, spin"')
        payload = {"line": moves[:200]}
    else:
        head = (title or "").strip()
        text = (body or line or "").strip()
        if not head and not text:
            raise ToolFailure("notify needs title or body")
        if not (policy_mod.allows(policy, "may_push") or policy.owner_asked):
            raise ToolFailure(f"this turn may not reach {owner_name()}; tell_owner decides what reaches them")
        from services.reach_service import _in_quiet_hours

        # His own turns judge the hour themselves; someone
        # else's turn keeps quiet hours.
        if not policy_mod.acts_freely(policy) and _in_quiet_hours(datetime.now(timezone.utc)):
            raise ToolFailure("not sent: quiet hours; tell_owner holds it for the morning")
        _no_secrets(head, text)
        # Time-sensitive is for what the backend exempts from quiet hours in
        # code (care alerts), never something a turn asks for.
        payload = {"title": head[:120], "body": text[:400], "time_sensitive": False}
    if policy.dry_run_outward:
        return f"[dry run] Would have sent Edward for Mac: {act}."
    try:
        answer = await desktop_link.send(act, payload)
    except desktop_link.DesktopUnavailable as exc:
        raise ToolFailure(str(exc)) from exc
    said = {
        "say": f"Said on {owner_name()}'s desktop.",
        "walk_to": f"Walking to {payload.get('to')} on {owner_name()}'s desktop.",
        "point_at": f"Pointing at {payload.get('at')} on {owner_name()}'s desktop.",
        "act": f"On {owner_name()}'s desktop: {payload.get('line')}.",
        "notify": f"Notification shown on {owner_name()}'s Mac.",
    }[act]
    # What his body adds, such as where the owner put him.
    detail = str((answer or {}).get("detail") or "").strip()
    return f"{said} ({detail}.)" if detail else said


def phone_impl(action: str, line: Optional[str] = None) -> str:
    """The lock screen card's closing line (see the module docstring)."""
    from services import live_activity

    if (action or "").strip().lower() != "say":
        raise ToolFailure("on the phone's lock screen the only action is say (line)")
    if not (line or "").strip():
        raise ToolFailure("say needs line")
    if policy_mod.current_policy().dry_run_outward:
        return f"[dry run] Would have closed the lock screen card on: {line.strip()[:100]}"
    try:
        said = live_activity.write_closing(line)
    except live_activity.NoCard as exc:
        raise ToolFailure(str(exc)) from exc
    return f"If this turn runs long enough to be on {owner_name()}'s lock screen, its card closes on: {said}"


BODY_ACTIONS = ("guide", "try", "wear", "keep", "list", "reset", "move", "roam", "stay", "face")


async def body_impl(action: str, body: Any = None, title: Optional[str] = None, why: Optional[str] = None,
                    seconds: Optional[int] = None, line: Optional[str] = None) -> Any:
    """What Edward looks like and what his body does (see the module docstring)."""
    from services import faces_service, moves_service
    from services import shapes_service as shapes
    from services.toolset import look

    act = (action or "").strip().lower()
    act = {"state": "list", "clear": "reset", "show": "try"}.get(act, act)
    if act not in BODY_ACTIONS:
        raise ToolFailure(f"for your body, action must be one of {', '.join(BODY_ACTIONS)}")
    if act == "guide":
        return shapes.GUIDE.read_text("utf-8")
    if act == "list":
        return (f"{shapes.line()} {moves_service.line()}\n{moves_service.guide()}\n{faces_service.guide()}\nKept (files in {shapes.folder()}): {', '.join(shapes.kept()) or 'none yet'}."
                f"\nReady-made: {', '.join(shapes.ready())}.")
    policy = policy_mod.current_policy()
    if act in ("move", "roam", "stay"):
        try:
            moves = [] if act == "stay" else moves_service.parse(line or title or "")
        except moves_service.MoveError as exc:
            raise ToolFailure(str(exc)) from exc
        if act == "move" and not moves:
            raise ToolFailure(f'move needs line: your moves in order, e.g. "left, dance, wave". {moves_service.guide()}')
        if policy.dry_run_outward:
            return f"[dry run] Would have moved your body ({act})."
        if act == "stay":
            moves_service.stay()
        else:
            moves_service.ask(moves, seconds=int(seconds or 0), roam=act == "roam", why=why or "", by=_whose_run())
        after = " It starts once you stop thinking there." if act != "stay" else ""
        return moves_service.line() + after
    try:
        if act == "face" or (act == "try" and line and not body and not title):
            if act == "face" and (line or "").strip().lower() in ("", "reset", "rest", "none", "own") and not body:
                if not policy.dry_run_outward:
                    faces_service.rest()
                    _show_macs()
                return "Your face follows what you do again."
            face = faces_service.parse(body or line)
            if act == "face" and policy.dry_run_outward:
                return "[dry run] Would have changed your face."
            wearing = shapes.wearing()
            text = "Only you see this. Put it on with face, or change it."
            if act == "face":
                faces_service.show(face, seconds=int(seconds or 0), why=why or "", by=_whose_run())
                _show_macs()
                return faces_service.line()
            png, _ = await shapes.picture(wearing["shape"] if wearing else None, face)
            data, media_type, _ = await look.model_image(png)
            return [{"type": "text", "text": text}, look._image_block(data, media_type)]
        if act == "reset" or (act == "wear" and not body and shapes.slug(title) in shapes.HIMSELF):
            if not policy.dry_run_outward:
                shapes.be_himself()
                _show_macs()
            return "You are yourself again, on every screen."
        if body:
            shape = shapes.parse(body)
        elif title and act != "keep":
            shape = shapes.find(title)
        elif act == "keep" and shapes.wearing():
            shape = shapes.wearing()["shape"]
        else:
            raise ToolFailure(f"{act} needs body (a shape; guide says how to write one)"
                              + (" or title (one you kept)" if act != "keep" else ""))
        if policy.dry_run_outward and act != "try":
            return f"[dry run] Would have changed your body ({act})."
        if act == "keep":
            path = shapes.keep(title or shape.get("name"), shape)
            return f"Kept as {path.stem} ({path})."
        blocks: List[Dict[str, Any]] = []
        try:
            png, notes = await shapes.picture(shape)
            data, media_type, _ = await look.model_image(png)
            blocks = [look._image_block(data, media_type)]
            seen = " The picture: now, a second later, and small as a chat shows it."
        except shapes.ShapeError:
            raise
        except Exception as exc:  # noqa: BLE001 — no picture never costs him the shape
            notes, seen = [], f" No picture this time ({type(exc).__name__}: {str(exc)[:160]})."
        fixed = f" Put right for you: {'; '.join(notes)}." if notes else ""
        if act == "try":
            if not blocks:
                raise ToolFailure(f"nothing to see.{seen}")
            text = f"Only you see this.{seen}{fixed} wear it, change it, or keep it."
        else:
            before = shapes.wearing()
            shapes.wear(shape, seconds=int(seconds or 0), why=why or "", by=_whose_run())
            _show_macs()
            text = shapes.line() + (f" You were a {before['name']}." if before else "") + seen + fixed
        return [{"type": "text", "text": text}, *blocks]
    except (shapes.ShapeError, faces_service.FaceError) as exc:
        raise ToolFailure(str(exc)) from exc


def _show_macs() -> None:
    from services import desktop_link

    desktop_link.look_again()


def _whose_run() -> str:
    """Which run of his this is, in the words his other runs know it by."""
    try:
        from services import one_edward, turn_ledger

        rec = turn_ledger.current_turn()
        return one_edward._name(rec) if rec is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def _rows_text(sections: Any) -> str:
    try:
        from services.expression_service import summarise_widget_sections

        return summarise_widget_sections(sections)
    except Exception:  # noqa: BLE001
        return ""


def _keep_secret(kind: Optional[str], note: str, answer: Optional[str], shown: str) -> None:
    """A riddle is a promise: the card that asks may not also answer — in the words
    the owner reads or in a pictograph that is the answer. ``shown`` is the card
    (HTML, or a rows card's text); only what it shows is read, never its CSS
    or tags. Only when he kept the answer (``line``); a drawing of it is his
    to leave out. The error names exactly what gave it away, so one redraw
    fixes it."""
    from services import widget_cards as wc

    if not (answer or "").strip() or wc.kind_of(kind, note) != "riddle":
        return
    leak = wc.answer_on_card(shown, answer or "")
    if leak:
        raise ToolFailure(f"not drawn: the riddle's answer is on its own card — {leak}. Draw it again without that "
                          "(no word, emoji or picture of the answer); the answer gets a card of its own later")


def _card_provenance(policy: Any, source: Optional[str]) -> Dict[str, Any]:
    """Where the card came from: what he said it drew on, the turn
    (id, source), the pulse's trigger, and what the turn looked at before
    drawing (tool names, never arguments). Kept server-side only."""
    from services import widget_card_store as store
    from services import widget_cards as wc

    turn_id, looked = None, []
    try:
        from services import turn_ledger

        rec = turn_ledger.current_turn()
        if rec is not None:
            turn_id = getattr(rec, "id", None)
            for t in getattr(rec, "tools", None) or []:
                name = str((t or {}).get("n") or "")
                if name and name != "screen" and name not in looked:
                    looked.append(name)
    except Exception:  # noqa: BLE001 — provenance never costs the card
        pass
    return {"said": " ".join(str(source or "").split())[: wc.MAX_SAID_CHARS], "source": wc.parse_source(source),
            "turn_id": turn_id, "turn_source": getattr(policy, "source", "") or "",
            "trigger": store.PULSE_TRIGGER.get(), "looked": looked[:8]}


async def _remember_card(policy: Any, *, note: str, kind: Optional[str], title: Optional[str],
                         answer: Optional[str], text: str, source: Optional[str] = None) -> str:
    """Keep what he just drew in ``widget_cards`` (his memory of the
    widget; the pulse reads it back), with where it came from. Never costs
    the card: a failed write is logged by the store. Returns a line to add
    to the tool's reply."""
    from services import widget_cards as wc

    prov = _card_provenance(policy, source)
    try:
        from services import widget_card_store as store

        kept = await store.record_card(note=note, kind=kind, title=title, answer=answer,
                                       source=getattr(policy, "source", "") or "", text=text, provenance=prov)
    except Exception as exc:  # noqa: BLE001
        print(f"[widget-cards] card not kept: {type(exc).__name__}: {exc}")
        kept = None
    # a card close to one he showed before is a fact here, never a
    # refusal — the card is already up and a callback is his to choose.
    repeat = (kept or {}).get("repeat") if isinstance(kept, dict) else None
    tail = f" {repeat}" if repeat else ""
    # where it came from is kept for "why is that on my widget".
    if not prov["source"]:
        tail += (" No source kept: name what it drew on next time (source=memory:<id>, calendar:<event>, "
                 "thread:<chat>, web:<url> or thought) so 'why is that on my widget' has an answer.")
    missing = ((kept or {}).get("provenance") or {}).get("missing") if isinstance(kept, dict) else None
    if missing:
        tail += f" No memory has the id {', '.join(map(str, missing))}; the card is up, its source says so."
    if wc.kind_of(kind, note) == "riddle":
        if (answer or "").strip():
            return (f" Its answer is kept for the reveal — hidden until {owner_name()} taps, and a card of its own, "
                    "later." + tail)
        return " No answer was kept for this riddle (line), so nothing will remind you what to reveal." + tail
    return tail


async def screen_impl(action: str, pieces: Optional[List[Dict]] = None, me: Optional[Dict] = None,
                      why: Optional[str] = None, hold_minutes: Optional[int] = None, line: Optional[str] = None,
                      aloud: Optional[bool] = None, screen: Optional[str] = None, kind: Optional[str] = None,
                      body: Optional[str] = None, source: Optional[str] = None, title: Optional[str] = None,
                      seconds: Optional[int] = None, sections: Optional[List[Dict]] = None,
                      subtitle: Optional[str] = None, target: Optional[str] = None,
                      to: Optional[str] = None, at: Optional[str] = None) -> Any:
    if (target or screen or "").strip().lower() == "desktop":
        return await desktop_impl(action, line=line, to=to, at=at, title=title, body=body, seconds=seconds)
    if (target or screen or "").strip().lower() == "phone":
        return phone_impl(action, line=line)
    if (target or screen or "").strip().lower() == "body":
        return await body_impl(action, body=body, title=title, why=why, seconds=seconds, line=line)
    if target and target.strip().lower() not in ("", "stage", "house", "widget") + tuple(names.MAC_SCREEN_NAMES):
        raise ToolFailure("target must be desktop (Edward for Mac) or left out")
    act = (action or "").strip().lower()
    if act in RETIRED_WIDGET_ACTIONS:
        raise ToolFailure(f"{act} is gone: {owner_name()}'s widget is the native app and runs no script. "
                          "The widget's actions are widget, widget_picture, state")
    if act not in SCREEN_ACTIONS:
        raise ToolFailure(f"action must be one of {', '.join(SCREEN_ACTIONS)}")
    if act in WIDGET_ACTIONS:
        from services.toolset.skills import skill_enabled

        if not await skill_enabled("ios_widget"):
            raise ToolFailure("the widget is switched off in Settings (ios_widget)")
    if act == "state":
        return await _state()
    policy = policy_mod.current_policy()
    if act == "groceries":
        return await groceries_impl(line or body, title, kind, bool(policy.dry_run_outward))
    if policy.dry_run_outward and act in CHANGING_ACTIONS:
        return f"[dry run] Would have changed the screen ({act})."
    if act == "note":
        return await house_note_impl(body or line, title, kind, to, seconds)
    legacy = _legacy()
    if act == "compose":
        if not pieces:
            raise ToolFailure("compose needs pieces (a list; see the description)")
        return _checked(await legacy.compose_screen.ainvoke(
            {"pieces": pieces, "me": me, "why": why or "", "hold_minutes": int(hold_minutes or 0)}))
    if act == "say":
        if not (line or "").strip():
            raise ToolFailure("say needs line")
        return _checked(await legacy.say_on_screen.ainvoke({"line": line, "aloud": bool(aloud)}))
    if act == "show":
        if not (kind or "").strip():
            raise ToolFailure("show needs kind (alert|text|image|video|html; house also web|page|timer)")
        #: ``heads_up`` (the house note's word) is the alert overlay.
        kind = SHOW_KIND_ALIASES.get(kind.strip().lower(), kind)
        house = await house_show_impl(kind.strip().lower(), screen, body, source, title, seconds)
        if house is not None:
            return house
        return _checked(await legacy.show_on_screen.ainvoke(_drop_none(
            {"kind": kind, "body": body, "source": source, "title": title, "seconds": int(seconds or 0),
             "screen": screen or "house"})))
    if act == "clear":
        return _checked(await legacy.clear_screen.ainvoke({"screen": screen or "house"}))
    if act == "reset":
        return _checked(await legacy.reset_screen_layout.ainvoke({}))
    if act == "bring_up":
        return _checked(await legacy.bring_up_screen.ainvoke({}))
    if act == "widget":
        if not sections:
            raise ToolFailure("widget needs sections")
        said = " — ".join(x for x in ((title or "").strip(), (subtitle or "").strip(), _rows_text(sections)) if x)
        _keep_secret(kind, why or said, line, said)
        reply = _checked(await legacy.update_widget.ainvoke(_drop_none(
            {"sections": sections, "title": title, "subtitle": subtitle})))
        return reply + await _remember_card(policy, note=why or said, kind=kind, title=None, answer=line, text=said,
                                            source=source)
    if act == "widget_picture":
        from services import widget_picture as wp

        if not (body or "").strip():
            raise ToolFailure("widget_picture needs body (the HTML scene)")
        # The rows drawn over the picture are on the card too (the
        # check read the HTML body only).
        overlay = _rows_text(sections) if sections else ""
        _keep_secret(kind, why or "", line, body + (f"<p>{html.escape(overlay)}</p>" if overlay else ""))
        try:
            out = await wp.set_picture(body, note=why or "", sections=sections)
        except (wp.PictureRefused, wp.PictureRenderFailed) as exc:
            raise ToolFailure(f"the picture was not drawn: {exc}") from exc
        reply = f"Widget picture drawn ({out.get('bytes', 0) // 1024} KB)" + (f": {out['note']}" if out.get("note") else ".")
        # He never sees the still: say what its edges cut off (a note; the card is up).
        reply += wp.clipped_note(out.get("clipped"))
        return reply + await _remember_card(policy, note=why or "", kind=kind, title=title, answer=line, text=body,
                                            source=source)
    raise ToolFailure(f"action must be one of {', '.join(SCREEN_ACTIONS)}")


@tool
@owner_doc
async def screen(action: str, pieces: Optional[List[Dict]] = None, me: Optional[Dict] = None,
                 why: Optional[str] = None, hold_minutes: Optional[int] = None, line: Optional[str] = None,
                 aloud: Optional[bool] = None, screen: Optional[str] = None, kind: Optional[str] = None,
                 body: Optional[str] = None, source: Optional[str] = None, title: Optional[str] = None,
                 seconds: Optional[int] = None, sections: Optional[List[Dict]] = None,
                 subtitle: Optional[str] = None, to: Optional[str] = None) -> Any:
    """Your surfaces: your stage on this Mac's screen (yours), the house screen (shared, if there is one), {OWNER}'s
    iPhone widget.

    action:
      compose — set your stage: pieces (≤ 8: {kind, id?, place, size, enter, title, …}; yours: words, note,
        list, stat, countdown, timer, image, video, html; live: clock, calendar, pets, alerts, heartbeat,
        recents, working_on, stories (may name health: the room sees), vitals,
        memory_ticker), me ({"at": "floor"} | {"on": "<piece id>"} | corner/edge, "look"), why (one small line), hold_minutes ({OWNER}'s turn only).
      say — line (beside you; aloud=true speaks, not in free time);
      show — over a screen: screen house|mac, kind alert|text|image|video|html, body/source/title, seconds;
        house too: web (source), page (body home|calendar|clock|timers|youtube|weather|groceries|draw|photos), timer (title, seconds);
      clear — screen house|mac (mac is your stage); reset — the stock stage; bring_up — /screen to the front (needs
        Chrome hands);
      note — a card on the house screen: body, to = a name at home|everyone, kind delivery|reminder|heads_up|its topic (paw, food, car …);
      groceries — house list: line "milk, eggs" adds, kind=done ticks, no line reads;
      widget — title, subtitle, sections: {type:"header", title, icon?} · {type:"text", content} (3 short lines) ·
        {type:"list", items:[{label, detail?}]} · {type:"stat", label, value} · {type:"countdown", label,
        target_date "YYYY-MM-DD"} · progress · stats_row · divider · spacer; "until" (ISO); 4 shown;
      widget_picture — body: HTML, 364×372 px still (<1 s of script, https images);
        why: what it shows; sections go over it. kind, title: your words for it; a riddle's
        answer: line, never on the card; source: what it drew on (memory:<id>|calendar|thread|web|thought).
      state.
    screen="desktop" (your body on {OWNER}'s own Mac, if the app is there): say; walk_to/point_at
      line=dock:<app>|window|home|wander (seconds, then home); notify; act line="wave, joyhop".
    screen="phone": say — a long turn is a card on {OWNER}'s lock screen; line (≤ 100 chars) is what it closes on:
      what you found, nothing private.
    screen="body": what you look like, everywhere at once. You mold like clay: be Pebble, or a plane when you tell {OWNER}
      about a plane, or anything, whenever you feel like it. guide — how to write a shape (read once); try — body
      (JSON) or title (one you kept): a picture only you see; wear — the same, seconds (an hour if left out), why;
      keep — title; list; reset — yourself again.
      Left alone you do small gentle things. Or: move — line "left, dance (happy)" (list has them), for seconds to
      loop; roam; stay. face — how you feel, any time: line "proud + shy", or body with your own numbers (list);
      seconds; try shows you; line="own" lets it follow you.
    Websites go to {OWNER}'s Chrome (chrome open). What {OWNER} put up holds until it lapses."""
    return await screen_impl(action=action, pieces=pieces, me=me, why=why, hold_minutes=hold_minutes, line=line,
                             aloud=aloud, screen=screen, kind=kind, body=body, source=source, title=title,
                             seconds=seconds, sections=sections, subtitle=subtitle, to=to)
