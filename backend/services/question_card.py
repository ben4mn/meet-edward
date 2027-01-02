"""A question for the owner as a card: the choices, their pick, one tap.

Why: a note that asked something offered only Open and Done, and a
task's question had nowhere to type on the iPhone. Now ``tell_owner`` and ``pursue(action="ask")`` take up to four
choices (a short label, a line of fact each), Edward's pick and one line why, and everything made from them is made here,
from that one shape: what the apps draw, the numbered lines where only text can be shown (a push, Messages, Edward's
copy of the thread), what "2" means when the owner answers one, and the words that turn carries so Edward knows what "2" was.

A card never asks permission and there is no limit on them; the pack only counts them (``tally_line``). Pure; finding
a question and answering it is ``question_service``.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence

MAX_CHOICES = 4
LABEL_CHARS = 60
FACT_CHARS = 100
WHY_CHARS = 160
QUOTE_MAX_CHARS = 300
TALLY_DAYS = 14

# "2", "2.", "#2", "(2)", "option 2": a choice by its number. "2 bags" is not one.
_NUMBER = re.compile(r"(?:option|choice|number|no\.?)?\s*[#(]?\s*([1-9])\s*[)\]:.]*")
_ANSWERING = "\n\n(Answering your question"
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
# Shorter than this, the last "sentence" is probably the tail of one ("Is 3 p.m. OK?").
_WHOLE_QUESTION_CHARS = 20


class BadCard(ValueError):
    """Choices that cannot be drawn. The message says what to change."""


def _flat(raw: Any) -> str:
    return " ".join(str(raw if raw is not None else "").split())


def _line(raw: Any, limit: int) -> Optional[str]:
    text = _flat(raw)
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text or None


def _whole(raw: Any, limit: int, what: str) -> Optional[str]:
    """A label or a fact goes on the card whole or not at all: half a price is not a price."""
    text = _flat(raw)
    if len(text) > limit:
        raise BadCard(f"a choice's {what} holds {limit} characters and “{text[:30]}…” has {len(text)}: shorten it")
    return text or None


def _key(text: Any) -> str:
    return _flat(text).casefold().strip(" .!")


def _listed(raw: Any) -> List[Any]:
    """The choices as a list, however he wrote them: a list, the same as a JSON string, or {label: fact}."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = raw.splitlines()
    if isinstance(raw, dict):
        raw = [raw] if "label" in raw else [{"label": k, "fact": v} for k, v in raw.items()]
    return [c for c in raw if c not in (None, "")] if isinstance(raw, (list, tuple)) else []


def _choice(raw: Any) -> Dict[str, Optional[str]]:
    """``{label, fact}``: the fact with the price, the time and the place it does not say already."""
    if not isinstance(raw, dict):
        raw = {"label": raw}
    facts = [_flat(raw.get("fact"))]
    for one in (_flat(raw.get(k)) for k in ("price", "time", "place")):
        if one and not re.search(rf"(?<!\w){re.escape(one)}(?!\w)", facts[0], re.IGNORECASE):
            facts.append(one)
    return {"label": _whole(raw.get("label"), LABEL_CHARS, "label"),
            "fact": _whole(" · ".join(f for f in facts if f), FACT_CHARS, "fact")}


def build(choices: Any = None, pick: Any = None, why: Any = None) -> Dict[str, Any]:
    """``{"choices": [{label, fact}], "pick": index, "why"}`` from what he passed; ``{}`` when he gave no choices (the
    question then has only the box to type in). Raises ``BadCard`` rather than leave a choice off, or cut one, quietly.
    The same choice sent twice is one; his pick counts in the list he sent. Pure."""
    sent = [_choice(c) for c in _listed(choices)]
    out: List[Dict[str, Optional[str]]] = []
    for one in sent:
        if one["label"] is None:
            raise BadCard("each choice needs a short label: choices=[{\"label\": …, \"fact\": …}]")
        twin = next((c for c in out if _key(c["label"]) == _key(one["label"])), None)
        if twin is None:
            out.append(one)
        elif _key(twin["fact"]) != _key(one["fact"]):
            raise BadCard(f"two choices are called {twin['label']}: put what differs in the label")
    if not out:
        return {}
    if len(out) > MAX_CHOICES:
        raise BadCard(f"a card holds four choices and you gave {len(out)}: send the best four, the rest in the message")
    index = None
    if not (pick is None or pick is False or pick == ""):
        at = choice_in(pick, sent, numbers=True)
        if at is None:
            raise BadCard("pick is none of the choices: give its number, from 1, or its label")
        index = choice_in(sent[at]["label"], out)
    return {"choices": out, "pick": index, "why": _line(why, WHY_CHARS)}


def load(raw: Any) -> Optional[Dict[str, Any]]:
    """A stored card, or None when the note or the wait holds none. Pure."""
    try:
        out = json.loads(raw) if isinstance(raw, str) and raw else raw
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def _labels(choices: Any) -> List[str]:
    return [str(c.get("label") if isinstance(c, dict) else c) for c in choices or []]


def choice_in(text: Any, choices: Any, *, numbers: bool = False) -> Optional[int]:
    """The choice the owner's words are, as an index: its label and nothing more, or with ``numbers`` its place in the list
    ("2 bags" is words of his own). Only the lock screen numbers them: beside the apps' buttons, "2" under "How many
    nights?" is two nights. The label wins, so "2" on a card of "2" and "4" is the first. Pure."""
    said, labels = _key(text), _labels(choices)
    for i, label in enumerate(labels):
        if said and _key(label) == said:
            return i
    m = _NUMBER.fullmatch(said) if numbers else None
    return int(m[1]) - 1 if m and int(m[1]) <= len(labels) else None


# -------------------------------------------------------- where only text shows --

def _with_fact(choice: Dict[str, Any]) -> str:
    return choice["label"] + (f" — {choice['fact']}" if choice.get("fact") else "")


def numbered(card: Dict[str, Any]) -> str:
    """The choices as short numbered lines, his pick marked; "" without any. Pure."""
    return "\n".join(f"{i}. {_with_fact(c)}" + (" (my pick)" if i - 1 == card.get("pick") else "")
                     for i, c in enumerate(card.get("choices") or [], 1))


def inline(card: Dict[str, Any], mine: str = "your pick", *, numbers: bool = True) -> str:
    """The choices' labels on one line, his pick marked; "" without any. Pure."""
    return ", ".join((f"{i}. {c['label']}" if numbers else f"“{c['label']}”")
                     + (f" ({mine})" if i - 1 == card.get("pick") else "")
                     for i, c in enumerate(card.get("choices") or [], 1))


def question_of(text: Any) -> str:
    """The question itself: the last sentence that asks, else the last one. Pure."""
    said = [s for s in _SENTENCE.split(" ".join(str(text or "").split())) if s]
    end = next((i for i in range(len(said) - 1, -1, -1) if said[i].endswith("?")), len(said) - 1)
    out = ""
    while end >= 0 and len(out) < _WHOLE_QUESTION_CHARS:
        out, end = f"{said[end]} {out}".strip(), end - 1
    return _line(out, QUOTE_MAX_CHARS) or ""


def repeats(text: Any, question: Any) -> bool:
    """Does ``text`` (a push's) ask this question, word for word? Pure."""
    asked = _key(question_of(question))
    return bool(asked) and asked in _key(text)


def _keeping_the_question(text: str, limit: int) -> str:
    """``text`` in ``limit`` characters, cut before its question and never through it. Pure."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    asked = question_of(text)
    room = limit - len(asked) - 2
    head = text[: max(0, room)].rsplit(" ", 1)[0].rstrip(",;:—- ") if room >= 24 else ""
    return f"{head}… {asked}" if head else asked[:limit]


def text_only(message: str, card: Dict[str, Any], *, limit: int) -> str:
    """A push's words: the message, or as much as ``limit`` keeps with the question at its end, then the numbered
    lines. Pure."""
    return f"{_keeping_the_question(message, limit)}\n{numbered(card)}"


# ------------------------------------------------------------------- The owner's turn --

def quoted(title: Any, text: Any) -> str:
    """The question for a thread that has never seen it: its title and words. Pure."""
    head, main = " ".join(str(title or "").split()), " ".join(str(text or "").split())
    whole = main if not head or head == "Edward" or head.casefold() in main.casefold() else f"{head} — {main}"
    return _keeping_the_question(whole, QUOTE_MAX_CHARS)


def turn_text(words: str, *, question: Any, card: Dict[str, Any], choice: Optional[int], title: Any = None,
              task: str = "", new_thread: bool = False, numbers: bool = False) -> str:
    """The owner's words as his own turn says them to Edward: the words, then the question they answer and, for a choice,
    which one it was. ``task`` names the errand it was asked for; ``numbers``: he answered numbered lines
    (``choice_in``). Pure."""
    choices, pick = card.get("choices") or [], card.get("pick")
    if choice is not None:
        what = f" I picked {choice + 1} of {len(choices)}: {_with_fact(choices[choice])}."
        if pick is not None:
            what += " Your pick too." if pick == choice else f" Yours was {choices[pick]['label']}."
    elif choices:
        # Words of his own may still name one ("2, but an aisle seat").
        what = f" The choices were {inline(card)}." if numbers else f" The buttons said {inline(card, numbers=False)}."
    else:
        what = ""
    asked = quoted(title, question) if new_thread else question_of(question)
    return f"{words}{_ANSWERING}{f' on {task}' if task else ''}: “{asked}”{what})"


def owners_words(message: str, questions: Sequence[str]) -> str:
    """His answer as a chat draws it: only his words, when the card it answers (one of ``questions``) is there to say
    the rest. Pure."""
    words, mark, quote = message.rpartition(_ANSWERING)
    return words if mark and any(f": “{question_of(q)}”" in quote for q in questions) else message


# ------------------------------------------------------------ the apps, the pack --

def public(question_id: str, question: Any, card: Dict[str, Any], *, asked_at: Optional[str] = None) -> Dict[str, Any]:
    """The card as the iPhone and the web read it, on Today, the task's page and in the chat alike. ``answer`` is
    what the owner said, once they did. Pure."""
    said = card.get("answer")
    return {
        "id": question_id,
        "question": str(question or ""),
        "choices": [{"label": c["label"], "fact": c.get("fact")} for c in card.get("choices") or []],
        "pick": card.get("pick"),
        "why": card.get("why"),
        "asked_at": asked_at,
        "answer": {k: said.get(k) for k in ("text", "choice", "thread", "at")} if isinstance(said, dict) else None,
    }


def tally_line(rows: Sequence[Dict[str, Any]]) -> Optional[str]:
    """The pack's one fact about his cards: how many went to the owner in ``TALLY_DAYS`` days, how many he answered, how
    many with his pick (none of them too), how many he left alone. A count, never a limit; None when he sent none.
    ``rows``: ``{answer, pick, closed}`` with ``closed`` answered | done | expired | edward | None. Pure."""
    if not rows:
        return None
    answered = [r for r in rows if r.get("answer") or r.get("closed") == "answered"]
    rest = [r for r in rows if r not in answered]
    advised = [r for r in answered if r.get("pick") is not None]
    agreed = sum(1 for r in advised if (r.get("answer") or {}).get("choice") == r["pick"])
    counts = [(sum(1 for r in rest if r.get("closed") in ("done", "expired")), "left alone"),
              (sum(1 for r in rest if r.get("closed") == "edward"), "settled by you"),
              (sum(1 for r in rest if r.get("closed") is None), "open")]
    said = f"{len(answered)} answered" + (f" ({agreed} with your pick)" if advised else "")
    return (f"Question cards, {TALLY_DAYS} days: {len(rows)} sent, {said}"
            + "".join(f", {n} {what}" for n, what in counts if n) + ".")
