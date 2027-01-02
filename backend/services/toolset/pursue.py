"""``pursue`` — a goal he works at over days.

This is the only tool whose point is to outlive its turn. Everything else he
has acts now; ``pursue`` writes down a goal, a cadence and a budget, and the
sweep brings him back to it with his own log in hand. Logic lives in
``services/pursuit_logic.py`` (pure), I/O in ``services/pursuit_service.py``.

Bound last in ``TOOL_ORDER`` so the prompt-cache prefix of the tools before
it never moves.
"""

from __future__ import annotations

import inspect
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from langchain_core.tools import tool

from services.toolset.result import ToolFailure
from services.owner import owner_doc, owner_name


def _hours(value: Any) -> Optional[int]:
    """Hours as seconds, or None. Tolerant: the model writes 0.5 as often
    as 30 minutes."""
    if value is None:
        return None
    try:
        return max(1, int(float(value) * 3600))
    except (TypeError, ValueError):
        return None


def _now() -> datetime:
    from services import timezone_utils  # the one clock

    return timezone_utils.now_utc()


def _deadline(days: Any) -> Optional[datetime]:
    if days is None:
        return None
    try:
        return _now() + timedelta(days=max(0.0, float(days)))
    except (TypeError, ValueError):
        return None


def _span(seconds: float) -> str:
    """"30 min", "1.5h", "59h", "10 days"."""
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{max(1, minutes)} min"
    hours = seconds / 3600
    return f"{round(hours, 1):g}h" if hours <= 72 else f"{round(hours / 24, 1):g} days"


def _next_look(p) -> str:
    """The look that is booked (``next_check_at``), in the owner's zone, never one
    worked out from the cadence: a loop that only watches has none, and was
    told "1h from now" whatever he had asked for."""
    from services import pursuit_logic as pl
    from services.errands import _clock

    if p.status == "paused" and p.resume_at:
        return f"It is paused until {pl.day_label(p.resume_at)}, and due then."
    if p.status != "active":
        return f"It is {p.status.replace('_', ' ')}, so no look is coming."
    now = _now()
    if pl.stop_reason(p, now):  # active, so its deadline
        return (f"Its deadline passed ({_clock(p.deadline)}): the next sweep closes it "
                "unless you extend it (within_days).")
    if p.next_check_at is None and p.cadence_seconds == pl.NO_CADENCE:
        return "No next look booked: it waits for what it watches."
    if pl.is_due(p, now):
        return "It is due now: the next sweep brings you back to it."
    return f"Next look {_clock(p.next_check_at)} (about {_span((p.next_check_at - now).total_seconds())} from now)."


def _one(p, now: Optional[datetime] = None) -> str:
    from services import pursuit_logic as pl

    now = now or _now()
    card = pl.today_card(p, now)
    from services.watch_logic import describe

    bits = [f"[{p.id}] {p.title}{' (yours)' if pl.is_own(p) else ''} — {p.status}"]
    if p.cadence_seconds == pl.NO_CADENCE and p.next_check_at is None:
        bits.append("looks when what it watches arrives")
    elif card["next_check_in"]:
        bits.append(f"next look {card['next_check_in']}")
    if p.watch:
        bits.append(f"watching {describe(p.watch)}")
    if p.waiting_on_owner:
        bits.append(f"waiting on {owner_name()}: {p.waiting_on_owner.get('question')}")
    bits.append(f"checked {p.checks}x")
    bits.append(f"${p.spent_usd:.2f}/${p.budget_usd:.2f}")
    head = ", ".join(bits)
    tail = f"\n    last: {card['last_note']}" if card["last_note"] else ""
    return head + tail


# What he does on a task in a turn: what he starts next is likely for it.
WORKS_ON = ("show", "note", "watch", "update_counterparty", "attach_job", "find", "ask")


async def pursue_impl(action: str, id: Optional[str] = None, title: Optional[str] = None,
                      goal: Optional[str] = None, note: Optional[str] = None,
                      result: Optional[str] = None, every_hours: Any = None,
                      next_check_in_hours: Any = None, budget_usd: Any = None,
                      within_days: Any = None, watch: Any = None, sources: Any = None,
                      ceiling_usd: Any = None, terms: Any = None, counterparty: Any = None,
                      job: Any = None, find: Any = None, until: Any = None, add_sources: Any = None,
                      question: Any = None, updates: Any = None, next_step: Any = None,
                      choices: Any = None, pick: Any = None, why: Any = None) -> str:
    from services import errands
    from services import pursuit_logic as pl
    from services import pursuit_service as ps
    from services.pursuit_logic import PursuitRefused

    a = str(action or "").strip().lower()
    try:
        if a in WORKS_ON and id and (on := await ps.get(str(id))) is not None:
            errands.touch(on)
        if a in ("list", "", None):
            open_now = await ps.list_pursuits()
            if not open_now:
                return ("You are not working on anything long-running. `pursue(action=\"start\", title=…, "
                        "goal=…, every_hours=…)` opens one.")
            lines = [_one(p) for p in open_now]
            return f"Working on {len(open_now)}:\n" + "\n".join(f"  {ln}" for ln in lines)

        if a in ("start", "start_own"):
            # start_own: a goal of his own, not work for the owner. Whose
            # goal it is follows who asked: in a turn the owner asked for, it is
            # The owner's A fact, not a refusal.
            own = a == "start_own"
            owners_ask = own and _owner_asked()
            own = own and not owners_ask
            # What the owner stopped, opened again as a new task two hours later: told first, id="none" goes on.
            asked_at = await errands.before_task(title, goal, note,
                                                 sure=str(id or "").strip().lower() in errands.KEEP_OFF)
            if not own and (sources is None or ceiling_usd is None) and not watch:
                # What the start's own words name, when it passed neither
                #: the owner's page shows the fields, not the prose.
                said_sources, said_ceiling = pl.infer_terms(title, goal)
                sources = sources if sources is not None else (said_sources or None)
                ceiling_usd = ceiling_usd if ceiling_usd is not None else said_ceiling
            p = await ps.start(
                title=title or "", goal=goal or title or "",
                cadence_seconds=_hours(every_hours),
                budget_usd=budget_usd,
                deadline=_deadline(within_days),
                created_by="edward",
                conversation_id=_conversation_id(),
                watch=watch, sources=sources, ceiling_usd=ceiling_usd, terms=terms,
                owner="edward" if own else "owner", updates=updates, next_step=next_step, asked_at=asked_at,
            )
            if note:
                # His plan as the first log line: the log is all he
                # has when he comes back; the first look stays on the next sweep.
                p = await ps.append_line(p.id, str(note))
            errands.touch(p)
            from services.pursuit_logic import NO_CADENCE
            from services.watch_logic import describe

            when = ("You look when something it watches arrives" if p.cadence_seconds == NO_CADENCE
                    else f"Looking every {_span(p.cadence_seconds)}, first look on the next sweep")
            watching = f" Watching {describe(p.watch)}: a match goes on its log and wakes you." if p.watch else ""
            if not p.watch and a == "start" and _owner_asked():
                # Without a watch, the person answering wakes nothing until the
                # next look.
                watching = (" Only its cadence wakes it: a reply you're waiting on wakes you sooner with "
                            "watch={\"who\": [..], \"chats\": [..]} (`pursue(action=\"watch\", id=…)`).")
            errand = " ".join(pl.goal_lines(p))
            mine = (f" A goal of your own: ${p.budget_usd:.2f} budget (a fact, not a stop)."
                    if own else "")
            if owners_ask:
                mine = (f" {owner_name()} asked for this in this turn, so it is their errand (their page, their side of the money), "
                        "not a goal of your own; start_own is for what you want for yourself.")
            hand_over = ""
            if a == "start" and _owner_asked():
                hand_over = HAND_OVER + (" Your plan is its first log line." if note else HAND_OVER_EMPTY_LOG)
            # a call or a message for it lands on it only with loop=;
            # what went out earlier in this turn is his to put on it.
            linking = f" A call or message for it: loop=\"{p.id}\" puts it on its log, counterparties and watch."
            earlier = _reached_this_turn()
            if earlier:
                linking += (f" You already reached {earlier} {'person' if earlier == 1 else 'people'} in this turn "
                            "before it existed: `pursue(action=\"update_counterparty\", id=\"" + p.id
                            + "\", counterparty={name, channel})` puts each on it.")
            # The hand-over leads; the loop= fact goes last (before it, his
            # reply stops saying when the owner will hear).
            return (f"Started [{p.id}] {p.title}.{hand_over} {when}.{watching}{mine} Done when: {p.goal}"
                    + (f" {errand}" if errand else "") + _page_line(p, own) + linking)

        if a == "watch":
            _need(a, id=id)
            p = await ps.set_watch(str(id), watch)
            from services.watch_logic import describe

            return (f"[{p.id}] {p.title} now watches {describe(p.watch)}." if p.watch
                    else f"[{p.id}] {p.title} watches nothing now; it looks every {_span(p.cadence_seconds)}.")

        if a == "show":
            _need(a, id=id)
            p = await ps.get(str(id))
            if p is None:
                raise ToolFailure(f"no pursuit with id {id}")
            log = "\n".join(f"    {n}" for n in p.notes) or "    (nothing yet)"
            errand = "".join(f"\n  {ln}" for ln in pl.goal_lines(p))
            return f"{_one(p)}\n  Done when: {p.goal}{errand}\n  Your log:\n{log}"

        if a == "update_counterparty":
            _need(a, id=id, counterparty=counterparty)
            p, c, line = await ps.update_counterparty(str(id), counterparty)
            states = {}
            for one in p.counterparties:
                states[one.get("state")] = states.get(one.get("state"), 0) + 1
            tally = ", ".join(f"{n} {s}" for s, n in states.items())
            return f"[{p.id}] {p.title}: {line}. {len(p.counterparties)} counterparties: {tally}."

        if a == "find":
            _need(a, id=id, find=find)
            p, f, line, fresh = await ps.record_find(str(id), find)
            new = sum(1 for x in p.finds if x.get("state") == "new")
            if not fresh:
                return (f"[{p.id}] {p.title}: {line}. Nothing new for {owner_name()} unless the price or the listing changed.")
            return (f"[{p.id}] {p.title}: {line}. It is on {owner_name()}'s page for this pursuit ({PAGE}{p.id}) and "
                    f"Today ({new} new). Worth their attention now? tell_owner with link=<the listing>; a passing "
                    "look can wait for the page.")

        if a == "attach_job":
            _need(a, id=id, job=job)
            p = await ps.attach_job(str(id), str(job))
            return (f"[{p.id}] {p.title} owns script job {job} ({len(p.jobs)} in all): "
                    "every run is counted; when what it prints changes, it lands on this log and wakes you.")

        if a == "note":
            _need(a, id=id, note=note)
            terms_set = None
            if (sources is not None or ceiling_usd is not None or terms is not None or add_sources is not None
                    or updates is not None):
                terms_set = await ps.set_terms(str(id), sources=sources, ceiling_usd=ceiling_usd, terms=terms,
                                               add_sources=add_sources, updates=updates)
            # Extending is his call: a budget to the cap, a deadline.
            changes = []
            if budget_usd is not None or within_days is not None:
                _p, changes = await ps.extend(str(id), budget_usd=budget_usd, deadline=_deadline(within_days))
            p = await ps.add_note(str(id), str(note),
                                  next_check_in_seconds=_hours(next_check_in_hours), next_step=next_step)
            out = f"Noted on [{p.id}] {p.title}. {_next_look(p)}"
            if next_step is not None:
                # The owner's page and Today show it.
                out += f" Next step: {p.next_step}." if p.next_step else " Next step cleared."
            if changes:
                out += f" Extended: {'; '.join(changes)}; tell {owner_name()} when you next write."
            if terms_set is not None:
                # Every terms change echoes the whole of it.
                now_terms = [x for x in pl.goal_lines(terms_set) if x.startswith(("Sources", f"{owner_name()}'s"))]
                out += " Now: " + ("; ".join(now_terms) or "no sources, ceiling or terms") + "."
            return out

        if a in ("done", "give_up"):
            _need(a, id=id)
            status = "done" if a == "done" else "given_up"
            flag = str(job or "").strip().lower()
            prior = await ps.get(str(id))
            before = await ps.live_jobs(prior) if prior is not None else []
            if prior is not None and errands.owners_turn():
                # The owner's word in their own turn ends it and all that hangs off it, its jobs unless job="keep".
                ended = await errands.stop([errands.Target("task", prior.id, prior)], by="owner", status=status,
                                           words=await errands.owners_words(result), result=result,
                                           keep_jobs=flag == "keep")
                p = ended.closed[0]
                still = await ps.live_jobs(p)
                return "\n".join([
                    f"{f'Done, as {owner_name()} said:' if a == 'done' else f'Stopped, as {owner_name()} asked:'} [{p.id}] {p.title} after "
                    f"{p.checks} looks and ${p.spent_usd:.2f}." + (f" {p.result}" if p.result else ""),
                    *ended.lines(),
                    *([f"Kept running: {ps.jobs_phrase(still)}; a change in what they print still wakes you."]
                      if still else []),
                    *([errands.TELL_HIM] if ended.stopped or ended.still else [])])
            p = await ps.close(str(id), status=status, result=result, by="edward", jobs=flag)
            errands.untouch(p.id)
            out = (f"{'Done' if a == 'done' else 'Gave up on'} [{p.id}] {p.title} after {p.checks} looks and "
                   f"${p.spent_usd:.2f}." + (f" {p.result}" if p.result else ""))
            # Its script jobs are his call: never a silent cancel,
            # never a silent orphan.
            still = await ps.live_jobs(p)
            stopped = [j for j in before if j["id"] not in {x["id"] for x in still}]
            if stopped:
                out += f" Stopped its script jobs: {ps.jobs_phrase(stopped)}."
            if prior is not None and not pl.is_own(prior) and not _owner_asked() and not _told_owner_this_turn():
                # A wake's close the owner has not heard about. A fact.
                out += f" {errands.NOT_HEARD}"
            if still and flag == "keep":
                out += f" Kept running: {ps.jobs_phrase(still)}; a change in what they print still wakes you."
            elif still:
                out += (f" Its script jobs are still running: {ps.jobs_phrase(still)}. A change in what they "
                        f"print still wakes you; `pursue(action=\"{a}\", id=\"{p.id}\", job=\"stop\")` or "
                        "`schedule(action=\"cancel\")` stops them.")
            rest = await errands.hanging(p.id)
            if rest:
                out += (f"\nStill on it — `pursue(action=\"stop\", id=\"{p.id}\")` ends them:\n"
                        + "\n".join(map(errands.item_line, rest)))
            return out

        if a == "stop":
            # One stop for a task, or for what never became one.
            named = id or title
            _need(a, id=named)
            return await errands.stop_named(named, result=result, heard=_owner_asked() or _told_owner_this_turn(),
                                            keep_jobs=str(job or "").strip().lower() == "keep")

        if a == "ask":
            # the one question that blocks a step, as state.
            _need(a, id=id, question=question)
            return await _ask(str(id), question, choices, pick, why)

        if a == "pause":
            _need(a, id=id)
            from services.timezone_utils import get_user_tz

            # A pause with an end: the sweep resumes it then.
            at = pl.parse_until(until, _now(), get_user_tz())
            p = await ps.pause(str(id), until=at, by="owner" if _owner_asked() else "edward")
            if at is None:
                return f"[{p.id}] {p.title} is paused until you resume it (`pursue(action=\"resume\")`)."
            return (f"[{p.id}] {p.title} is paused until {pl.day_label(p.resume_at)}; the sweep resumes it then "
                    "and it is due at once.")

        if a == "resume":
            _need(a, id=id)
            p = await ps.close(str(id), status="active", result=result,
                               by="owner" if errands.owners_turn() else "edward")
            errands.touch(p)
            return f"[{p.id}] {p.title} is {p.status}. {_next_look(p)}"

        raise ToolFailure(
            f"pursue: unknown action {action!r}. One of list, start, start_own, show, note, watch, "
            "update_counterparty, attach_job, find, ask, done, give_up, stop, pause, resume.")
    except PursuitRefused as exc:
        raise ToolFailure(str(exc)) from exc


# The owner's page for one pursuit (the Work room's "Working on").
PAGE = "/settings/pursuits?p="

# The hand-over a person gives: on the start of the owner's pursuit in their
# own turn only — never on start_own, never in a wake. The replies used to say
# when Edward would look next, never when the owner would hear.
HAND_OVER = (" Your reply is the hand-over: how you'll go at it, the first step (done now if it can be), and "
             "when they'll next hear from you, in those words (\"you'll hear from me Friday\", \"the moment a quote "
             "lands\" — your next look is not their update). Ask only what blocks a step; start the rest. Your "
             "plan goes on the log as a note.")
# A plan put in the reply leaves the log empty. A fact, where it is read first.
HAND_OVER_EMPTY_LOG = (" Its log is empty — `pursue(action=\"note\")` (or note= on start) — and the log is all "
                       "you'll have when you come back to it.")


def _page_line(p: Any, own: bool) -> str:
    """Where the owner sees a new pursuit, and — for a hunt — the skill and what
    the page will lack. Facts at the moment they matter (the manual has no
    room for them), never a refusal."""
    out = f" {owner_name()} sees it at {PAGE}{p.id}: its goal, your log and the finds you add with action=\"find\"."
    if own or (p.watch and not p.sources):
        return out  # a goal of his own, or a reply-watch: no hunt facts
    missing = []
    if not p.sources:
        missing.append("no sources")
    if p.ceiling_usd is None:
        missing.append("no ceiling")
    out += (" A hunt or a deal watch: market rate is what it sells for used (eBay's sold listings), not retail;"
            " the plan and a dated baseline go in a note; each listing worth showing is a find (link, photo). "
            "Method: ~/skills/deals/SKILL.md (buying: ~/skills/errands/SKILL.md).")
    if missing:
        out += (f" It has {' and '.join(missing)} yet — `pursue(action=\"note\", id=\"{p.id}\", note=…, "
                "sources=[…], ceiling_usd=…)` puts them on the page.")
    return out


async def _ask(pursuit_id: str, question: Any, choices: Any = None, pick: Any = None, why: Any = None) -> str:
    """Waiting on the owner: the question reaches them as a needs-you note
    titled by the task (``tell_owner(pursuit=)``), then the pursuit carries it,
    with its choices, until they answer. A dry run records the note instead
    (the judgement check). The cadence is left alone: the rest of the task
    keeps moving."""
    from services import pursuit_logic as pl
    from services import pursuit_service as ps
    from services.graph import tool_loop
    from services.toolset import policy as policy_mod
    from services.toolset.tell_owner import question_for, tell_owner_impl

    q = pl.clean_question(question)
    card = question_for(choices, pick, why)
    p = await ps.get(pursuit_id)
    if p is None:
        raise ToolFailure(f"no pursuit with id {pursuit_id} — `pursue(action=\"list\")` names each one's id")
    if p.status in pl.CLOSED_STATUSES:
        raise ToolFailure(f"[{p.id}] {p.title} is {p.status}: nothing waits on {owner_name()}")
    if tool_loop.dry_run(policy_mod.current_policy()):
        tool_loop.record_dry_run(_conversation_id() or "", "tell_owner",
                                 {"message": q, "title": p.title, "pursuit": p.id, "needs_you": True,
                                  **{k: v for k, v in card.items() if k != "id"}})
        told, sent = True, tool_loop.DRY_RUN_DONE
    else:
        sent = await tell_owner_impl(message=q, title=p.title, pursuit=p.id, needs_you=True, stamp=False, ask=card)
        told = not sent.startswith(("Already told", "NOT_DELIVERED"))
    p = await ps.ask(p.id, q, told=told, card=card)
    card = pl.today_card(p, _now())
    nxt = f"next look {card['next_check_in']}" if card.get("next_check_in") else "it looks when what it watches arrives"
    return (f"Waiting on {owner_name()}: [{p.id}] {p.title} — “{q}” ({sent}) It is a needs-you card on Today, titled by the "
            f"task. The rest of the task keeps its cadence ({nxt}); their answer starts their own turn and lands on "
            f"the log as \"{owner_name()}: …\". The pack shows how long it has waited.")


def _need(action: str, **kwargs: Any) -> None:
    missing = [k for k, v in kwargs.items() if v in (None, "")]
    if missing:
        raise ToolFailure(f"pursue({action}) needs {', '.join(missing)}")


def _owner_asked() -> bool:
    """The owner is the one asking in this turn (its policy). Never raises."""
    try:
        from services.toolset import policy as policy_mod

        return bool(policy_mod.current_policy().owner_asked)
    except Exception:  # noqa: BLE001
        return False


def _reached_this_turn() -> int:
    """Messages and calls that went out earlier in this turn. Never
    raises."""
    try:
        from services.turn_ledger import current_turn

        rec = current_turn()
        return 0 if rec is None else sum(1 for t in rec.tools if t.get("n") in ("send_message", "call") and t.get("ok"))
    except Exception:  # noqa: BLE001
        return 0


def _told_owner_this_turn() -> bool:
    """A ``tell_owner`` that worked earlier in this turn. Never raises."""
    try:
        from services.turn_ledger import current_turn

        rec = current_turn()
        return bool(rec is not None and any(t.get("n") == "tell_owner" and t.get("ok") for t in rec.tools))
    except Exception:  # noqa: BLE001
        return False


def _conversation_id() -> Optional[str]:
    try:
        from services.graph.tools import get_current_conversation_id

        return get_current_conversation_id()
    except Exception:  # noqa: BLE001 — a pursuit with no thread reports via Today
        return None


@tool
@owner_doc
async def pursue(action: str, id: Optional[str] = None, title: Optional[str] = None,
                 goal: Optional[str] = None, note: Optional[str] = None,
                 result: Optional[str] = None, every_hours: Any = None,
                 next_check_in_hours: Any = None, budget_usd: Any = None,
                 within_days: Any = None, watch: Optional[dict] = None, sources: Any = None,
                 ceiling_usd: Any = None, terms: Any = None,
                 counterparty: Any = None, job: Any = None, find: Any = None, until: Any = None,
                 add_sources: Any = None, question: Any = None, updates: Any = None,
                 next_step: Any = None, choices: Any = None, pick: Any = None, why: Any = None) -> str:
    """Keep something over days — a promise of {OWNER}'s, a thread, a price, an errand; start_own (same args): your goal, not {OWNER}'s.

    start(title, watch) is enough (note= your plan, its first log line): watch={"who": ["Dana"], "chats": ["<chat_id>"]}; matching texts or mail
    (theirs, and {OWNER}'s naming them) land on the log and wake you. Optional: goal (else the title),
    every_hours (none with a watch = arrivals only), within_days, budget_usd (model spend); an errand's
    sources (sites, chats, inboxes), ceiling_usd (the most {OWNER} pays), terms (theirs), updates (how often they want to hear, their words). watch = {who, chats,
    email_from, subject, keywords: [..], match: any|all}. note(id, note, next_check_in_hours?,
    sources|add_sources/ceiling_usd/terms/updates/next_step?, budget_usd/within_days? extend) — the log is all you'll have next time. update_counterparty(id,
    counterparty={name, channel, state: contacted|replied|negotiating|holding|dropped, offer, note}).
    attach_job(id, job=<script job id>): its output lands on the log. find(id, find={title, price, url, image,
    why}): on {OWNER}'s page. watch(id, watch). list. show(id).
    ask(id, question, choices/pick/why? as tell_owner): what blocks a step, to {OWNER}; the rest keeps going.
    done/give_up(id, result, job=stop|keep its jobs). stop(id, result={OWNER}'s words): it and all that hangs off it —
    calls, wakes, reminders, jobs, sessions, promises; words for id list what matches.
    pause(id, until=date|days)/resume(id). Ends at its deadline; tell_owner what happened."""
    return await pursue_impl(action=action, id=id, title=title, goal=goal, note=note, result=result,
                             every_hours=every_hours, next_check_in_hours=next_check_in_hours,
                             budget_usd=budget_usd, within_days=within_days, watch=watch,
                             sources=sources, ceiling_usd=ceiling_usd, terms=terms,
                             counterparty=counterparty, job=job, find=find, until=until,
                             add_sources=add_sources, question=question, updates=updates, next_step=next_step,
                             choices=choices, pick=pick, why=why)


# The docstring's indentation would otherwise ride in the schema (the
# manual's budget had 12 characters to spare, and these are pure whitespace).
# One line: a newline costs two characters in the JSON.
pursue.description = re.sub(r"\s*\n\s*", " ", inspect.cleandoc(pursue.description))
