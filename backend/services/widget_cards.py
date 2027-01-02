"""What Edward has drawn on the owner's widget — the pure half (2026-11-09).

Why: a widget card is a small daily pleasure, and it repeated badly. The pulse
drew one of fourteen sparks uniformly at random and remembered nothing:
``widget_state`` is one row, overwritten by the next card, and the only
continuity was his last six notes. In two weeks he drew the same riddle three times
and the same fact four, and a riddle went up with its answer under it in
emoji.

This is a judgement problem (his judgment, not a menu),
so nothing here composes a card or forbids one. It gives him a memory and
room:

- a **card** is what he drew, in his own words: a coarse ``kind`` (his
  word, folded into a family when it is one — riddle, fact, verse …), a few
  words to remember it by (``title``), his note, the spark he took up, and
  for a riddle the answer he kept off the card;
- ``history_lines`` is that memory as the pulse reads it: counts by kind,
  when each was last drawn, and the subjects with how often ("octopus
  hearts ×4"), in at most ``MAX_HISTORY_CHARS``;
- ``choose_sparks`` offers a few ideas, weighted away from the kinds he has
  just drawn (never to zero) — the list is a prompt, and the trigger says
  "or something else entirely";
- a riddle is a promise: ``answer_on_card`` sees the answer on its own card
  (in words or in an emoji's name), ``open_riddles`` is what he still owes,
  and the reveal is a later card of its own.

Everything here is pure and seedable; the rows live in
``services/widget_card_store.py``.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Sequence, Tuple
from services.owner import owner_name

# Storage keeps the newest KEEP_CARDS (about four months at five a day):
# long enough to recognise "I did this in October", small enough to read
# whole on every pulse that runs a turn.
KEEP_CARDS = 600
HISTORY_DAYS = 28
# 2,000 since the first card check (2026-11-09; 1,400 before): the digest now
# also names his latest cards and never drops a kind — about 150 tokens more a
# pulse turn.
MAX_HISTORY_CHARS = 2000
MAX_HISTORY_LINE = 240
# At most this many kinds get a line of their own; any beyond are counted on one.
HISTORY_KIND_LINES = 16
# How many of his latest cards the digest names one by one, newest first.
RECENT_CARDS = 10
# The same card drawn again within this long replaces its row (a redraw, not a repeat).
REDRAW_MINUTES = 10
MAX_NOTE_CHARS = 200
MAX_TITLE_CHARS = 48
MAX_KIND_CHARS = 24
MAX_ANSWER_CHARS = 120
RIDDLE_OPEN_DAYS = 5
SPARKS_OFFERED = 3
MIN_SPARK_WEIGHT = 0.04
# How hard a card pushes its kind down, and how fast that fades: a card an
# hour old leaves its kind at ~0.15, three days old at ~0.58, a week ~0.83.
RECENT_PENALTY = 0.85
PENALTY_HALF_LIFE_DAYS = 3.0
PENALTY_WINDOW_DAYS = 21
OWED_RIDDLE_FACTOR = 0.15
# A card is about a spark when it shares this many of the spark's own words.
SPARK_SUBJECT_WORDS = 2

# (kind, spark). A prompt, not a menu: the trigger offers a few and says
# "or something else entirely". The kinds only steer the weighting.
SPARKS: Tuple[Tuple[str, str], ...] = (
    ("fact", "a strange, true fact worth a smile"),
    ("fact", "a fact about somewhere they have been"),
    ("fact", "a fact about where they are going next"),
    ("fact", "an animal that does something unreasonable"),
    ("fact", "how something ordinary in their house actually works"),
    ("word", "a word of the day and what it means"),
    ("word", "a word from another language that English lacks"),
    ("word", "the odd origin of an everyday word"),
    ("riddle", "a riddle that keeps its secret: the answer gets its own card tomorrow"),
    ("verse", "three lines of verse about right now"),
    ("verse", "a limerick about one of the pets"),
    ("joke", f"a joke {owner_name()} hasn't heard"),
    ("joke", "a pun bad enough to be good"),
    ("countdown", "a countdown to something they're looking forward to"),
    ("countdown", "a count-up: days since something worth counting"),
    # Not "statistics": with the board in view it came out "4 of 4 bowls"
    # (feeding is not for the widget).
    ("pets", "the pets' private lives, told dryly"),
    ("pets", "a headline written from the pets' side of the house"),
    ("week", "something from their own week, noticed kindly"),
    ("week", "one number from their week and what it says"),
    ("note", "what you've been up to, in one line"),
    ("history", "this day in history, the fun kind"),
    ("history", "who or what shares today as a birthday"),
    ("season", "something seasonal: the light, the weather turning, what's in bloom"),
    ("season", "tonight's moon, or what's overhead"),
    ("weekday", "something that only makes sense on this day of the week"),
    ("question", "a question to chew on today"),
    ("question", "a would-you-rather with no safe answer"),
    ("fortune", "a small fortune-cookie line, signed Edward"),
    ("compliment", "a compliment they'd actually believe"),
    ("drawing", "a tiny drawing with no words at all"),
    ("drawing", "a colour scheme that matches the weather or the mood"),
    ("chart", "a chart of something that should not be charted"),
    ("map", "a small map of somewhere that matters to them"),
    ("postcard", "a postcard from somewhere they'd like to go"),
    ("number", "how far something has travelled today: the Earth, a Voyager, the dogs — a different traveller each time"),
    ("recommendation", "one thing worth looking up later: a song, a film, a place"),
    ("story", "a six-word story"),
    ("callback", "a callback to a card of yours from weeks ago"),
    ("memory", "something they told you once that deserves a second look"),
    ("food", "something about what's in season or what's for dinner"),
)

# His word (or, without one, his note) folded into a family, first match
# wins. A word that fits none stays his own kind.
#
# A riddle and its reveal are told apart with care: a new
# riddle that only *mentions* its answer's arrival ("riddle (answer tomorrow)",
# "A riddle. The answer goes up tomorrow.") was once filed as the reveal, which
# skipped the secrecy check, threw its answer away and stamped the oldest owed
# riddle answered. So: an answer that is promised makes the card a riddle; a
# note is a reveal only when it says "riddle answer", "the answer to … riddle"
# or opens with the answer — never for a bare "reveal" or "the answer".
_RIDDLE = r"(?:riddle|puzzle|rebus|brain ?teaser)"
_PROMISED = (r"\b(?:answer|reveal|solution)\w*[^.!?]{0,25}?\b(?:promised|tomorrow|tonight|to come|coming|comes|later|"
             r"goes up|will follow|to follow|follows|waits|in the morning|"
             r"(?:mon|tues|wednes|thurs|fri|satur|sun)day\b(?!['’]s))")
_FAMILIES: Tuple[Tuple[str, str], ...] = (
    ("riddle", _RIDDLE + r"[\s\S]{0,200}?" + _PROMISED),
    ("riddle", _PROMISED + r"[\s\S]{0,200}?" + _RIDDLE),
    ("answer", r"(?:riddle|puzzle)'?s?[- ](?:answer|solution|reveal)\b|\b(?:answer|solution) to [^.]{0,30}(?:riddle|puzzle)"
               r"|^\W*(?:the |a |an )?(?:yesterday'?s |last night'?s |this morning'?s )?(?:answer|solution)\b"),
    ("riddle", _RIDDLE),
    ("word", r"word[- ]of[- ]the[- ]day|word card|\bword\b|etymolog"),
    ("countdown", r"count ?-?down|counts? down|count-?up|\bsleeps? to\b|\bdays? (to|until|till|since|out)\b"),
    ("verse", r"verse|poem|haiku|limerick|couplet"),
    ("joke", r"\bjoke|\bpun\b|one-liner"),
    ("fortune", r"fortune"),
    ("history", r"this day in|on this day|anniversary|years ago today|shares today|history"),
    ("question", r"question|would[- ]you[- ]rather|\basks (which|what|how|who)"),
    ("fact", r"\bfact|strange[- ]but[- ]true|did you know|never spoils"),
    ("pets", r"\bpets?\b|\bdogs?\b|\bcats?\b"),
    ("chart", r"\bchart|\bgraph\b"),
    ("map", r"\bmap\b"),
    ("drawing", r"drawing|sketch|no words|colou?r scheme|palette"),
    ("season", r"season|weather|\bmoon|sunrise|sunset|solstice|equinox|\bsky\b"),
    ("compliment", r"compliment"),
    ("postcard", r"postcard"),
    ("story", r"\bstory\b"),
    ("callback", r"callback"),
    ("weekday", r"day of the week|only on a (mon|tues|wednes|thurs|fri|satur|sun)day"),
    ("week", r"\b(his|her|their|your|owner's) (own )?week\b"),
    ("note", r"been up to"),
    ("day", r"morning (card|scene)|evening card|night card|good ?(morning|night)|boarding|in the air|landing|"
            r"\bflight|\bdelay|\bgate\b|\bhome\b|deadline|reminder|\bdue\b"),
)
_PROMISED_RE = re.compile(_PROMISED, re.IGNORECASE)
_FAMILY_RES = tuple((kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in _FAMILIES)
_RIDDLE_RE = re.compile(_RIDDLE, re.IGNORECASE)
_RIDDLE_ANSWER_MENTION_RE = re.compile(_RIDDLE + r"'?s?[- ](?:answer|solution|reveal)\b", re.IGNORECASE)
# Kinds whose word in a note names the card (unlike "day", which a morning
# card with a reveal on it also says).
_NAMING_KINDS = frozenset({"word", "countdown", "verse", "joke", "fortune", "history", "question", "fact", "chart",
                           "map", "drawing", "season", "compliment", "postcard", "story", "callback"})
_SAID_ANSWER_RE = re.compile(r"\banswer|\breveal|\bsolution", re.IGNORECASE)
# His own kind for a reveal when it also says "riddle": "riddle answer",
# "answer to yesterday's riddle" — not "riddle (answer tomorrow)".
_SAID_REVEAL_RE = re.compile(
    r"(?:riddle|puzzle)'?s?[- ](?:answer|solution|reveal)"
    r"|^\W*(?:the |a |an )?(?:yesterday'?s |last night'?s |this morning'?s )?(?:answer|solution|reveal)"
    r"|\b(?:answer|solution) (?:to|for|of)\b", re.IGNORECASE)

_STOP = frozenset("""a an and are as at be owner owners but by card day days did do does for from had has have he her his
how i if in into is it its just me my new no nor not of on one or our so than that the their them then there these
they this to today up was we were what when which who why will with you your about over under more most much very
fact riddle word verse poem joke countdown answer question fortune drawing picture widget says said shows reads
gives counts down two three four five six line lines three-line four-line short small little tiny morning
evening afternoon midday night""".split())
_QUOTED_RE = re.compile(r"[\"“”]([^\"“”]{3,80})[\"“”]")
_PAREN_RE = re.compile(r"\(([^()]{2,60})\)")
_LEAD_RE = re.compile(r"^(?:(?:is|has|says|shows|reads|gives|counts down|counts|carries|marks|asks|with|as|"
                      r"a|an|the|that|it|its|now|new|small|big|short|tiny|picture card|picture|card)\b(?!['’])[\s,:]*)+",
                      re.IGNORECASE)
# "…, with the answer promised tomorrow": not part of a riddle's name.
_PROMISE_TAIL_RE = re.compile(r"\s*[,;(]?\s*(?:(?:with|and|plus)\s+)?(?:(?:the|its)\s+)?(?:answer|reveal|solution)\b.*$",
                              re.IGNORECASE | re.DOTALL)
_DANGLING = frozenset("and with the a an of to at on in for that it is are by from as or but its his which who than "
                      "then".split())
_CLAUSE_OPENERS = frozenset("it it's its he he's him she she's they they're that which and but there this these i i'll "
                            "i'd we because so".split())


def is_fragment(title: str) -> bool:
    """Is this a piece of a sentence rather than a name for a card? It
    starts with punctuation ("'s quiet overnight…": a marker cut mid-word),
    opens like a clause ("it's quiet overnight", "and the noon deadline") or
    stops on a dangling word ("picture card a candle riddle with"). Such a
    title is noise as memory; the ledger backfill skips the row."""
    text = str(title or "").strip()
    if not text or not text[0].isalnum():
        return True
    words = [w.replace("’", "'") for w in re.findall(r"[\w'’]+", text.lower())]
    return not words or words[0] in _CLAUSE_OPENERS or words[-1] in _DANGLING


def _clean(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit].strip()


def kind_of(said: Optional[str], note: str = "") -> str:
    """The card's coarse kind: his own word when he gave one — folded into a
    family when it names one, else kept as his (lower case, ≤ 24 chars) —
    and otherwise read from his note ("other" when it says nothing)."""
    word = _clean(said, 80)
    if word:
        if _RIDDLE_RE.search(word):
            # A riddle first: "riddle (answer tomorrow)" is a new riddle, and
            # only "riddle answer" / "answer to the riddle" is its reveal.
            if _PROMISED_RE.search(word) or not _SAID_REVEAL_RE.search(word):
                return "riddle"
            return "answer"
        if _SAID_ANSWER_RE.search(word):
            return "answer"
        for kind, rx in _FAMILY_RES:
            if rx.search(word):
                return kind
        own = re.sub(r"[^a-z0-9 ]+", "", word.lower()).strip()
        own = re.sub(r"^(a|an|the) ", "", own)
        return own[:MAX_KIND_CHARS].strip() or "other"
    text = _clean(note, 400)
    # "a three-line verse; a small line says the riddle answer comes Monday"
    # is a verse with a footer, not a second riddle he would then owe: when
    # the note's first word about a riddle is about its *answer*, a kind
    # named before it names the card.
    footer = _RIDDLE_ANSWER_MENTION_RE.search(text)
    first_riddle = _RIDDLE_RE.search(text)
    if footer and first_riddle and footer.start() == first_riddle.start():
        before = text[: footer.start()]
        for kind, rx in _FAMILY_RES:
            if kind in _NAMING_KINDS and rx.search(before):
                return kind
    for kind, rx in _FAMILY_RES:
        if rx.search(text):
            return kind
    return "other"


def _fit(text: str) -> str:
    """A quoted line cut to a title: whole words only, and never stopping on
    a dangling one ("…, enter but")."""
    text = " ".join(str(text or "").split())
    words = text.split(" ")
    while words and len(" ".join(words)) > MAX_TITLE_CHARS:
        words.pop()
    while len(words) > 1 and words[-1].strip(".,;:!?").lower() in _DANGLING:
        words.pop()
    return " ".join(words).rstrip(".,;:")[:MAX_TITLE_CHARS]


def handle_of(title: Optional[str], note: str, kind: str) -> str:
    """A few words to remember the card by: his ``title``, else what the
    note quotes (a riddle's line, the word of the day), else its opening
    words without the scaffolding."""
    given = _clean(title, MAX_TITLE_CHARS)
    if given:
        return given
    text = _clean(note, 400)
    if kind == "answer":
        inner = _PAREN_RE.search(text) or _QUOTED_RE.search(text)
        if inner:
            return _clean(inner.group(1).strip("\"“”"), MAX_TITLE_CHARS)
    if kind == "riddle":
        text = _PROMISE_TAIL_RE.sub("", text) or text
    if kind in ("riddle", "word", "verse", "joke", "fortune", "question", "story"):
        # Whichever the note gives first: the quoted line or the bracketed one.
        found = [m for m in (_QUOTED_RE.search(text), _PAREN_RE.search(text)) if m]
        if found:
            first = min(found, key=lambda m: m.start())
            return _fit(first.group(1).strip("\"“”"))
    head = _LEAD_RE.sub("", text)
    words = re.findall(r"[\w'’\-]+", head)[:6]
    while words and len(" ".join(words)) > MAX_TITLE_CHARS:
        words.pop()
    while len(words) > 1 and words[-1].lower() in _DANGLING:  # never stop on "…and" or "…with"
        words.pop()
    return " ".join(words)


# ---- time ---------------------------------------------------------------------------

def _utc(raw: Any) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
    return None


def _age_days(card: Dict[str, Any], now: datetime) -> Optional[float]:
    at, now = _utc(card.get("at")), _utc(now)
    if at is None or now is None:
        return None
    return max(0.0, (now - at).total_seconds() / 86400.0)


def _when(at: Any, now: datetime, tz: Any) -> str:
    """"today" / "yesterday" / "Wed" / "Oct 27", in the owner's zone."""
    at, now = _utc(at), _utc(now)
    if at is None or now is None:
        return "?"
    zone = tz or timezone.utc
    then, today = at.astimezone(zone), now.astimezone(zone)
    gap = (today.date() - then.date()).days
    if gap <= 0:
        return "today"
    if gap == 1:
        return "yesterday"
    if gap < 7:
        return then.strftime("%a")
    return f"{then.strftime('%b')} {then.day}"


def _clock(at: Any, now: datetime, tz: Any) -> str:
    at = _utc(at)
    if at is None:
        return "?"
    then = at.astimezone(tz or timezone.utc)
    hour = then.hour % 12 or 12
    return f"{_when(at, now, tz)} {hour}:{then.minute:02d}{'am' if then.hour < 12 else 'pm'}"


# ---- the riddle ---------------------------------------------------------------------

def open_riddles(cards: Sequence[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """The riddles he drew and has not answered, oldest first. A riddle
    lapses after ``RIDDLE_OPEN_DAYS`` (nobody is waiting any more), and one
    read back from the old ledger was never owed."""
    out = []
    for c in cards:
        if c.get("kind") != "riddle" or c.get("answered_at") is not None or c.get("source") == "backfill":
            continue
        age = _age_days(c, now)
        if age is None or age > RIDDLE_OPEN_DAYS:
            continue
        out.append(c)
    return sorted(out, key=lambda c: _utc(c.get("at")) or datetime.min.replace(tzinfo=timezone.utc))


# Words that open an answer without being it ("a keyboard", "your left hand").
_ARTICLES = frozenset("a an the your my his her its our some".split())
# "answer tomorrow" on a card is the promise, not the answer "tomorrow".
_PROMISE_ON_CARD_RE = re.compile(
    r"\b(?:answers?|reveal|solution)\b[^.!?\n]{0,25}?\b(?:tomorrow|tonight|later|soon|in the morning|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", re.IGNORECASE)


def _stem(word: str) -> str:
    word = word.lower()
    if word.endswith("'s") or word.endswith("’s"):
        word = word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word


def _answer_phrase(answer: str) -> List[str]:
    """The answer as the run of words to look for: lower case, plurals
    folded, its opening articles dropped ("your left hand" → left hand, "the
    letter E" → letter e). Empty when it is nothing but articles."""
    tokens = re.findall(r"[a-z0-9]+", str(answer or "").lower())
    while tokens and tokens[0] in _ARTICLES:
        tokens.pop(0)
    return [_stem(t) for t in tokens]


def _find_phrase(text: str, phrase: Sequence[str]) -> Optional[Tuple[int, int]]:
    """Where ``phrase`` stands in ``text`` as a run of whole words, or None.
    A run, not a bag: a riddle that says "your right hand … your left" does
    not say "left hand", and "What letter am I?" does not say "letter E"."""
    if not phrase:
        return None
    spots = [(m.start(), m.end(), _stem(m.group(0))) for m in re.finditer(r"[a-z0-9]+", str(text or "").lower())]
    n = len(phrase)
    for i in range(len(spots) - n + 1):
        if all(spots[i + j][2] == phrase[j] for j in range(n)):
            return spots[i][0], spots[i + n - 1][1]
    return None


class _CardText(HTMLParser):
    """What a card shows a reader: its text, and the words of ``alt``,
    ``title`` and ``aria-label``. Never CSS, scripts, comments, tag or
    attribute names — ``text-shadow`` is not the word "shadow"."""

    SPOKEN = ("alt", "title", "aria-label")
    HIDDEN = ("style", "script")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: List[str] = []
        self.spoken: List[Tuple[str, str]] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.HIDDEN:
            self._hidden += 1
        for name, value in attrs:
            if name in self.SPOKEN and value:
                self.spoken.append((name, value))

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN and self._hidden:
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.text.append(data)


def card_text(html: Any) -> Tuple[str, List[Tuple[str, str]]]:
    """``(visible text, [(attribute, value)…])`` of a card's HTML (plain
    text passes through whole)."""
    parser = _CardText()
    try:
        parser.feed(str(html or ""))
        parser.close()
    except Exception:  # noqa: BLE001 - a broken document still shows what parsed
        pass
    return " ".join(" ".join(parser.text).split()), parser.spoken


def riddle_to_close(open_cards: Sequence[Dict[str, Any]], text: str,
                    said_answer: bool = False) -> Optional[Dict[str, Any]]:
    """Which open riddle a reveal answers: the one whose answer the card
    says (``text`` is what it shows, never its markup). When it names none,
    the oldest — but only if he himself called the card an answer
    (``said_answer``): a kind read from his note never closes a riddle on a
    guess, because a wrong guess is a riddle that never gets its answer."""
    if not open_cards:
        return None
    for c in open_cards:
        if _find_phrase(text, _answer_phrase(c.get("answer") or "")):
            return c
    return open_cards[0] if said_answer else None


def answer_on_card(html: str, answer: str) -> Optional[str]:
    """What gives a riddle's answer away on its own card — named exactly, so
    one redraw can fix it — or None. Looked for where the owner would see or hear
    it: the card's visible text and its alt/title/aria-label words, as the
    answer's own run of words (opening articles aside), and a pictograph
    (Unicode category So) whose name holds every word of the answer (⌨ is
    KEYBOARD, ⏰ is ALARM CLOCK). Never CSS or tag names, never punctuation
    (“ is LEFT DOUBLE QUOTATION MARK), never one word of several (❤ HEAVY
    BLACK HEART is not "a black hole"), and "answer tomorrow" is the promise,
    not the answer "tomorrow". A drawing of it is his to leave out — code
    cannot see one."""
    phrase = _answer_phrase(answer)
    if not phrase:
        return None
    text, spoken = card_text(html)
    shown = _PROMISE_ON_CARD_RE.sub(lambda m: " " * len(m.group(0)), text)
    at = _find_phrase(shown, phrase)
    if at:
        return f"the card's text says “{text[max(0, at[0] - 14):at[1] + 14].strip()}”"
    for name, value in spoken:
        if _find_phrase(value, phrase):
            return f"its {name} attribute says “{_clean(value, 60)}”"
    for ch in text + " " + " ".join(value for _name, value in spoken):
        if unicodedata.category(ch) != "So":
            continue
        name = unicodedata.name(ch, "")
        if name and all(w in {_stem(x) for x in re.findall(r"[a-z0-9]+", name.lower())} for w in phrase):
            return f"the symbol {ch} is {name}"
    return None


# ---- the sparks ---------------------------------------------------------------------

def spark_weights(cards: Sequence[Dict[str, Any]], now: datetime) -> Dict[str, float]:
    """How likely each spark kind is to be offered: 1.0 untouched, pushed
    down by each card of that kind in the last three weeks (hard when it is
    fresh, fading with a three-day half-life), never below
    ``MIN_SPARK_WEIGHT``. A riddle still owed its answer makes another
    riddle unlikely."""
    weights = {kind: 1.0 for kind, _text in SPARKS}
    for c in cards:
        kind = c.get("kind")
        if kind not in weights:
            continue
        age = _age_days(c, now)
        if age is None or age > PENALTY_WINDOW_DAYS:
            continue
        weights[kind] *= 1.0 - RECENT_PENALTY * 0.5 ** (age / PENALTY_HALF_LIFE_DAYS)
    if open_riddles(cards, now) and "riddle" in weights:
        weights["riddle"] *= OWED_RIDDLE_FACTOR
    return {kind: max(MIN_SPARK_WEIGHT, w) for kind, w in weights.items()}


def _about(card: Dict[str, Any]) -> frozenset:
    """What a card is about, in his own words for it (title and note)."""
    return _subject_words(f"{card.get('title') or ''} {card.get('note') or ''}")


def spark_weight(spark: Tuple[str, str], cards: Sequence[Dict[str, Any]], now: datetime,
                 kinds: Optional[Dict[str, float]] = None) -> float:
    """One spark's weight: its kind's (``spark_weights``), pushed down again
    by each recent card of *another* kind that is about the spark's own
    words (``SPARK_SUBJECT_WORDS`` of them in his title or note), on the
    same fading scale.

    Why (the first card check, 2026-11-09): he draws "how far something has
    travelled today" and calls the card a chart, then a fact; the spark's
    kind is number, which never cools — and while every kind around it
    does, it is offered more. It came back three weeks out of three. A card
    of the spark's own kind is already counted by the kind."""
    kind, text = spark
    weight = (kinds if kinds is not None else spark_weights(cards, now)).get(kind, 1.0)
    words = _subject_words(text)
    for c in cards:
        if c.get("kind") == kind:
            continue
        age = _age_days(c, now)
        if age is None or age > PENALTY_WINDOW_DAYS:
            continue
        if len(words & _about(c)) >= SPARK_SUBJECT_WORDS:
            weight *= 1.0 - RECENT_PENALTY * 0.5 ** (age / PENALTY_HALF_LIFE_DAYS)
    return max(MIN_SPARK_WEIGHT, weight)


def choose_sparks(cards: Sequence[Dict[str, Any]], now: datetime, rng: Any = None,
                  k: int = SPARKS_OFFERED) -> List[Tuple[str, str]]:
    """``k`` sparks of ``k`` different kinds, drawn by ``spark_weight`` (its
    kind's weight, and its own when he has just drawn it under another
    name). ``rng`` has ``random()`` (tests seed one)."""
    if rng is None:
        import random as rng  # type: ignore[no-redef]
    kinds = spark_weights(cards, now)
    recent = [c for c in cards if (_age_days(c, now) or 0.0) <= PENALTY_WINDOW_DAYS and _age_days(c, now) is not None]
    weights = {item: spark_weight(item, recent, now, kinds) for item in SPARKS}
    pool = list(SPARKS)
    chosen: List[Tuple[str, str]] = []
    while pool and len(chosen) < k:
        total = sum(weights[item] for item in pool)
        # A stand-in rng with only ``choice`` (older tests) takes the first.
        mark = (rng.random() if hasattr(rng, "random") else 0.0) * total
        pick = pool[-1]
        for item in pool:
            mark -= weights[item]
            if mark < 0:
                pick = item
                break
        chosen.append(pick)
        pool = [item for item in pool if item[0] != pick[0]]
    return chosen


def spark_for(kind: str, offered: Sequence[Tuple[str, str]]) -> Optional[str]:
    """The offered spark a card of ``kind`` took up, if it took one."""
    for spark_kind, text in offered or ():
        if spark_kind == kind:
            return text
    return None


# ---- the pack -----------------------------------------------------------------------

def _subject_words(title: str) -> frozenset:
    return frozenset(w for w in (_stem(x) for x in re.findall(r"[a-z0-9'’]+", str(title or "").lower()))
                     if w not in _STOP and not w.isdigit() and len(w) > 1)


def _subjects(cards: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cards of one kind grouped into subjects — "octopus hearts" and "the
    octopus's three hearts" are one — oldest first: label, count, last."""
    groups: List[Dict[str, Any]] = []
    for c in cards:
        title = _clean(c.get("title") or c.get("note"), MAX_TITLE_CHARS)
        if not title:
            continue
        words = _subject_words(title)
        home = None
        for g in groups:
            if words and g["words"]:
                shared = len(words & g["words"])
                if shared and shared / min(len(words), len(g["words"])) > 0.5:
                    home = g
                    break
            elif title.lower() == g["label"].lower():
                home = g
                break
        if home is None:
            groups.append({"label": title, "words": words, "count": 1, "last": c.get("at")})
        else:
            home["count"] += 1
            home["last"] = c.get("at")
    return groups


def _short(label: str, limit: int = 30) -> str:
    return label if len(label) <= limit else label[: limit - 1].rstrip(" ,;:") + "…"


def _mark(group: Dict[str, Any]) -> str:
    return _short(group["label"]) + (f" ×{group['count']}" if group["count"] > 1 else "")


def riddle_lines(cards: Sequence[Dict[str, Any]], now: datetime, tz: Any = None) -> List[str]:
    lines = []
    for c in open_riddles(cards, now)[:2]:
        title = _short(_clean(c.get("title") or c.get("note"), MAX_TITLE_CHARS) or "your riddle", 40)
        answer = _clean(c.get("answer"), 60)
        tail = (f"the answer is “{answer}”" if answer
                else "you kept no answer for it, so work it out again")
        lines.append(f"You owe {owner_name()} a riddle's answer: “{title}” (asked {_clock(c.get('at'), now, tz)}); {tail}. "
                     "It gets its own card (kind: riddle answer) once they have had time with it; "
                     "nothing gives it away before then.")
    return lines


def _kind_line(kind: str, rows: Sequence[Dict[str, Any]], now: datetime, tz: Any, shown: int) -> Tuple[str, bool]:
    """"riddle 10, last yesterday: keys but no locks ×3, …, +4 more", and
    whether it had to leave a subject out. ``shown`` subjects, the worn ones
    first and then the newest — but a subject drawn more than once is named
    however little room there is (up to five): those are what he came here
    to see."""
    subjects = sorted(_subjects(rows), key=lambda g: (-g["count"], -(_utc(g["last"]).timestamp())))
    worn = [g for g in subjects if g["count"] > 1][:5]
    picked = worn + [g for g in subjects if g["count"] == 1][:max(0, shown - len(worn))]
    line = f"  {kind} {len(rows)}, last {_when(rows[-1]['at'], now, tz)}: " + ", ".join(_mark(g) for g in picked)
    hidden = len(subjects) - len(picked)
    if hidden > 0:
        line += f", +{hidden} more"
    return line[:MAX_HISTORY_LINE], hidden > 0


def _wrap(prefix: str, items: Sequence[str], sep: str, max_lines: int) -> List[str]:
    """``items`` after ``prefix`` on at most ``max_lines`` lines of
    ``MAX_HISTORY_LINE``; what does not fit is left off the end."""
    lines: List[str] = []
    current, empty = prefix, True
    for item in items:
        piece = item if empty else sep + item
        if len(current) + len(piece) <= MAX_HISTORY_LINE:
            current, empty = current + piece, False
            continue
        if not empty:
            lines.append(current)
            if len(lines) >= max_lines:
                return lines
        current, empty = ("    " + item)[:MAX_HISTORY_LINE], False
    if not empty:
        lines.append(current)
    return lines[:max_lines]


def recent_lines(cards: Sequence[Dict[str, Any]], now: datetime, tz: Any = None, n: int = RECENT_CARDS) -> List[str]:
    """His latest ``n`` cards one by one, newest first, each with his word
    for its kind: "newest first: today: answer “a bottle”, yesterday: riddle
    “neck but no head”, verse “six-word story” …". The kinds' own lines are
    sorted by how much he has drawn in a month, so last week's pets headline
    sat behind a month of flight cards — or nowhere."""
    items: List[str] = []
    day = None
    for c in list(reversed(list(cards)))[:max(0, n)]:
        when = _when(c.get("at"), now, tz)
        label = _short(_clean(c.get("title") or c.get("note"), MAX_TITLE_CHARS) or "untitled", 28)
        item = f"{c.get('kind') or 'other'} “{label}”"
        items.append(item if when == day else f"{when}: {item}")
        day = when
    return _wrap("  newest first: ", items, ", ", 2) if items else []


def history_lines(cards: Sequence[Dict[str, Any]], now: datetime, tz: Any = None) -> List[str]:
    """His memory of the widget for the pulse's trigger, in at most
    ``MAX_HISTORY_CHARS``: how many cards in the last four weeks; his latest
    cards one by one (``recent_lines`` — once there are more than the kinds'
    lines can name); every kind with its count, when it was last drawn and
    its subjects (a repeat is "×3", the worn ones first, then the newest);
    the subjects worn out before the window; and any riddle answer he owes.
    Nothing when he has drawn nothing.

    Every kind gets its line, the thin ones too (the first card check,
    2026-11-09: only the eight biggest kinds of the month had one and at the
    cap the rest were dropped, so last Tuesday's pets headline and last
    Saturday's bowl statistics were nowhere in it — and he drew both again
    a week later, and called five different cards "verse", the nearest kind
    he could see). Too long, it gives up detail in this order: fewer
    subjects a kind (down to two), fewer of the latest cards, the worn
    line, one subject a kind, then the thinnest kinds fold into "also: pets
    2, last Sat". The head, every kind's count, some of the latest cards and
    what he owes always stay."""
    dated = [c for c in cards if _age_days(c, now) is not None]
    dated.sort(key=lambda c: _utc(c["at"]))
    window = [c for c in dated if _age_days(c, now) <= HISTORY_DAYS]
    older = [c for c in dated if _age_days(c, now) > HISTORY_DAYS]
    owed = riddle_lines(dated, now, tz)
    if not window and not older:
        return owed

    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for c in window:
        by_kind.setdefault(str(c.get("kind") or "other"), []).append(c)
    order = sorted(by_kind, key=lambda k: (-len(by_kind[k]), k))

    worn: List[str] = []
    if older:
        old_by_kind: Dict[str, List[Dict[str, Any]]] = {}
        for c in older:
            old_by_kind.setdefault(str(c.get("kind") or "other"), []).append(c)
        repeats = [g for rows in old_by_kind.values() for g in _subjects(rows) if g["count"] > 1]
        repeats.sort(key=lambda g: -g["count"])
        if repeats:
            worn.append(("  before that, more than once: " + ", ".join(_mark(g) for g in repeats[:6]))[:MAX_HISTORY_LINE])

    head = (f"Your widget cards, last {HISTORY_DAYS // 7} weeks ({len(window)}) — what you have drawn, "
            "so you can go somewhere new:") if window else "Your widget cards — nothing in the last four weeks."

    def kinds(detailed: int, shown: int) -> Tuple[List[str], bool]:
        """The kinds' lines and whether they leave any card unnamed."""
        lines, unnamed = [], len(order) > detailed
        for kind in order[:detailed]:
            line, more = _kind_line(kind, by_kind[kind], now, tz, shown)
            lines.append(line)
            unnamed = unnamed or more
        rest = [f"{k} {len(by_kind[k])}, last {_when(by_kind[k][-1]['at'], now, tz)}" for k in order[detailed:]]
        return lines + (_wrap("  also: ", rest, "; ", 3) if rest else []), unnamed

    detailed, shown, latest = min(len(order), HISTORY_KIND_LINES), 5, RECENT_CARDS
    # The latest cards get their own list only when the kinds' lines cannot
    # name them all; a short history already reads card by card.
    name_latest = kinds(detailed, shown)[1]

    def assemble() -> List[str]:
        recent = recent_lines(window, now, tz, latest) if name_latest else []
        return [head] + recent + kinds(detailed, shown)[0] + worn + owed

    def size(ls: List[str]) -> int:
        return len("\n".join(ls))

    lines = assemble()
    while size(lines) > MAX_HISTORY_CHARS:
        if shown > 2:
            shown -= 1
        elif name_latest and latest > 6:
            latest -= 2
        elif worn:
            worn = []
        elif shown > 1:
            shown -= 1
        elif detailed > 0:
            detailed -= 1
        elif name_latest and latest > 2:
            latest -= 2
        else:
            break
        lines = assemble()
    return lines


# ---- what the widget has already shown (2026-12-19) -------------------------------
#
# The digest above sees four weeks; the repeats that showed were older, a
# month or six weeks after the first. So the pack also lists
# the subjects he has shown over ``SHOWN_DAYS`` (the store keeps ~4 months),
# and a card that comes close to one gets that as a fact on the tool's
# result. Never a refusal: a callback is his to choose.

SHOWN_DAYS = 90
MAX_SHOWN_CHARS = 1100
# A subject is named in a few words (a word card by its word, a riddle by
# its answer), so ninety days of them fit in ~1,100 chars (~280 tokens).
SHOWN_LABEL_CHARS = 18
# A follow-up on the same day (an update, the day-before then the day-of)
# is continuity, not a repeat the owner would notice.
REPEAT_MIN_HOURS = 18
# The kinds whose subject is the point of the card (a fact, a riddle, a
# word) — a countdown or a sunrise is about the day, not a subject he can
# repeat. "answer" cards stand for the riddles read back from the ledger
# with no kept answer.
SHOWN_KINDS = ("riddle", "word", "fact", "history", "joke", "travel", "story", "fortune", "verse", "question")
_SHOWN_LABELS = {"riddle": "riddles (by answer)", "word": "words", "fact": "facts", "history": "history",
                 "joke": "jokes", "travel": "travellers", "story": "stories", "fortune": "fortunes",
                 "verse": "verse", "question": "questions"}
# Words that say when, or what sort of card, never what it is about.
_WHEN_WORDS = frozenset("""mon tue tues wed thu thur thurs fri sat sun monday tuesday wednesday thursday friday saturday
sunday am pm noon midnight dawn dusk tonight yesterday tomorrow jan feb mar apr may jun jul aug sep sept oct nov dec
january february march april june july august september october november december redraw redrawn again same
travel story history fortune pets pet mr signed edward cookie strip replace replaces replaced six-word six about
""".split())
_TIME_PREFIX_RE = re.compile(
    r"^\s*(?:(?:riddle|word|fact|history|fortune|verse|story|six-word story|joke|travel|question)\s*,\s*)?"
    r"(?:(?:mon|tue|wed|thu|fri|sat|sun)\w*\.?\s*)?(?:\d{1,2}(?::\d\d)?\s*(?:am|pm)?|noon|midnight|morning|evening)?"
    r"\s*:\s*", re.IGNORECASE)
_KIND_LEAD_RE = re.compile(r"^\s*(?:a |the )?(?:riddle|word|fact|history|fortune|verse|six-word story|story|joke|"
                           r"travel|question)(?: card)?\s*[,:]\s*", re.IGNORECASE)
# A shared word this long and this specific is a subject by itself ("petrichor").
_RARE_WORD_LEN = 8


def _subject_label(card: Dict[str, Any]) -> str:
    """A card's subject without its clock: "Sat 7:00 AM: word, petrichor (the
    smell of rain" → "petrichor (the smell of rain"."""
    title = _clean(card.get("title") or card.get("note"), MAX_TITLE_CHARS)
    for _ in range(2):
        title = _KIND_LEAD_RE.sub("", _TIME_PREFIX_RE.sub("", title, count=1), count=1)
    return title.strip(" ,;:") or _clean(card.get("title"), MAX_TITLE_CHARS)


def _distinct(text: str) -> frozenset:
    return frozenset(w for w in _subject_words(text) if w not in _WHEN_WORDS)


def _riddle_answer(card: Dict[str, Any]) -> str:
    """A riddle's answer: the one he kept, or — for a reveal read back from
    the ledger — the reveal's title; a riddle that names its answer in its
    title ("candle riddle") gives that."""
    if card.get("answer"):
        return _clean(card["answer"], 40)
    if card.get("kind") == "answer":
        return _clean(card.get("title"), 40)
    label = _subject_label(card)
    return re.sub(r"\s*\briddle\b\s*", " ", label, flags=re.IGNORECASE).strip()


def _shown_cards(cards: Sequence[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    out = []
    for c in cards:
        age = _age_days(c, now)
        if age is None or age > SHOWN_DAYS:
            continue
        kind = str(c.get("kind") or "")
        if kind == "answer" and (c.get("source") != "backfill"
                                 or re.search(r"\b(?:riddle|card)\b", str(c.get("title") or ""), re.IGNORECASE)):
            continue  # a reveal of a kept answer (its riddle says it), or a ledger note that names no answer
        if kind in SHOWN_KINDS or kind == "answer":
            out.append(c)
    return out


def _shown_label(card: Dict[str, Any], kind: str) -> str:
    """A few words for a shown subject: a riddle's answer, else the first
    words of its subject that say what it is ("petrichor (the smell of rain"
    → "petrichor smell rain")."""
    if kind == "riddle":
        return _short(_riddle_answer(card), SHOWN_LABEL_CHARS + 6)
    words = re.findall(r"[A-Za-z0-9'’.-]+", _subject_label(card))
    if len(str(card.get("title") or "")) >= MAX_TITLE_CHARS and len(words) > 1:
        words = words[:-1]  # the kept title was cut mid-word ("…errands done Frid")
    words = [w for w in words
             if _stem(w.strip(".")).lower() not in _STOP and _stem(w.strip(".")).lower() not in _WHEN_WORDS
             and not re.fullmatch(r"[\d.:,-]+", w)]
    out = ""
    for w in words:
        w = w.strip(".")
        if out and len(out) + 1 + len(w) > SHOWN_LABEL_CHARS:
            break
        out = f"{out} {w}".strip()
    out = out[:SHOWN_LABEL_CHARS + 6]
    return out if len(out) >= 3 else ""


def shown_lines(cards: Sequence[Dict[str, Any]], now: datetime, tz: Any = None) -> List[str]:
    """The subjects his widget has shown in ``SHOWN_DAYS``, by kind, newest
    first, a repeat marked ×n — riddles by their answers, so a riddle he
    asked 45 days ago is still in view. At most ``MAX_SHOWN_CHARS``; the
    oldest subjects go first. Nothing when nothing was shown."""
    by_kind: Dict[str, List[Tuple[str, int]]] = {}
    for c in reversed(_shown_cards(cards, now)):
        kind = "riddle" if c.get("kind") == "answer" else str(c.get("kind"))
        label = _shown_label(c, kind)
        if not label:
            continue
        rows = by_kind.setdefault(kind, [])
        key = label.lower()
        for i, (have, n) in enumerate(rows):
            both = _distinct(have) & _distinct(label)
            if have.lower() == key or (kind != "riddle" and both and (both == _distinct(label)
                                                                      or any(len(w) >= _RARE_WORD_LEN for w in both))):
                rows[i] = (have, n + 1)
                break
        else:
            rows.append((label, 1))
    if not by_kind:
        return []
    head = (f"Already shown on the widget (last {SHOWN_DAYS} days, newest first) — {owner_name()} may remember these; "
            "new ground lands better, a callback is yours to choose:")
    order = [k for k in SHOWN_KINDS if k in by_kind]
    keep = {k: len(by_kind[k]) for k in order}

    def assemble() -> List[str]:
        lines = [head]
        for k in order:
            items = [label + (f" ×{n}" if n > 1 else "") for label, n in by_kind[k][:keep[k]]]
            if items:
                lines.append(f"  {_SHOWN_LABELS.get(k, k)}: " + ", ".join(items)
                             + (f", +{len(by_kind[k]) - keep[k]} older" if keep[k] < len(by_kind[k]) else ""))
        return lines

    lines = assemble()
    # Too long: the oldest subjects go first, from the kinds listed last
    # (riddles, words and facts — what the owner named — keep theirs longest).
    while len("\n".join(lines)) > MAX_SHOWN_CHARS:
        trimmable = [k for k in order if keep[k] > 3] or [k for k in order if keep[k] > 1]
        if not trimmable:
            break
        keep[trimmable[-1]] -= 1
        lines = assemble()
    while len("\n".join(lines)) > MAX_SHOWN_CHARS and len(lines) > 2:
        lines = lines[:-1]
    return lines


def near_repeat(cards: Sequence[Dict[str, Any]], *, kind: str, title: str, answer: Optional[str], text: str,
                now: datetime, tz: Any = None) -> Optional[str]:
    """The fact for the tool's result when the card going up comes close to
    one he showed in ``SHOWN_DAYS``, or None. A riddle matches by its
    answer; anything else by its subject — words his title and the card's
    visible text share with an old card's title (two of them, at least half
    the old title's; or one long, rare word like "petrichor"). A fix within
    ``REDRAW_MINUTES`` is not a repeat. Advice, never a refusal."""
    kind = str(kind or "")
    if kind not in SHOWN_KINDS:
        return None  # a countdown, a sunrise, the pets: about the day, not a subject
    shown, _spoken = card_text(text)
    new_words = _distinct(f"{title or ''} {shown}")
    new_phrase = _answer_phrase(answer or "") if kind == "riddle" else []
    best: Optional[Tuple[int, Dict[str, Any]]] = None
    for c in reversed(list(cards)):
        age = _age_days(c, now)
        if age is None or age > SHOWN_DAYS or age * 24 * 60 <= REDRAW_MINUTES:
            continue
        old_kind = str(c.get("kind") or "")
        if old_kind not in SHOWN_KINDS and old_kind != "answer":
            continue
        if new_phrase:
            if old_kind not in ("riddle", "answer"):
                continue
            old = _riddle_answer(c)
            if _answer_phrase(old) == new_phrase or _find_phrase(old, new_phrase) \
                    or _find_phrase(str(c.get("title") or ""), new_phrase):
                best = (99, c)
                break
            continue
        if kind == "riddle" or old_kind == "answer" or age * 24 < REPEAT_MIN_HOURS:
            continue
        old_words = _distinct(_subject_label(c))
        shared = old_words & new_words
        rare = [w for w in shared if len(w) >= _RARE_WORD_LEN]
        if (len(shared) >= 2 and len(shared) * 2 >= len(old_words)) or rare:
            score = len(shared) + len(rare)
            if best is None or score > best[0]:
                best = (score, c)
    if best is None:
        return None
    c = best[1]
    at = _utc(c.get("at"))
    days = int((_utc(now) - at).total_seconds() // 86400) if at else None
    on = at.astimezone(tz).strftime("%b %-d") if (at and tz) else (at.strftime("%b %-d") if at else "before")
    what = (f"riddle “{_short(_riddle_answer(c), 30)}”" if new_phrase
            else f"{c.get('kind')} “{_short(_subject_label(c), 40)}”")
    ago = ("" if days is None else " (earlier today)" if days == 0 else " (yesterday)" if days == 1
           else f" ({days} days ago)")
    if new_phrase and c.get("kind") == "riddle" and c.get("answered_at") is None and c.get("source") != "backfill" \
            and days is not None and days <= RIDDLE_OPEN_DAYS:
        return (f"This is the same riddle as the one you asked on {on}, still unanswered — kept as one riddle "
                "with one answer owed.")
    return (f"Shown before: {what} on {on}{ago}. {owner_name()} may remember it; if this is not a callback you meant, "
            "something new would land better.")


def hidden_riddle(cards: Sequence[Dict[str, Any]], now: datetime) -> Optional[Dict[str, Any]]:
    """The newest riddle still owed its answer, for the phone's hidden field
    (``GET /api/widget`` → ``riddle``): the widget never draws it; a tap
    shows it. None when nothing is owed."""
    owed = [c for c in open_riddles(cards, now) if (c.get("answer") or "").strip()]
    if not owed:
        return None
    c = owed[-1]
    at = _utc(c.get("at"))
    return {"question": _subject_label(c), "answer": _clean(c.get("answer"), MAX_ANSWER_CHARS),
            "asked_at": at.isoformat().replace("+00:00", "Z") if at else None}


def scrub_answer(text: Any, answer: str) -> str:
    """``text`` with every run of the answer's words cut out — for a line the
    phone may show or read aloud (the picture's note) while the riddle is
    owed. Unchanged when the answer is not in it."""
    raw = str(text or "")
    phrase = _answer_phrase(answer)
    if not phrase:
        return raw
    out = raw
    while True:
        at = _find_phrase(out, phrase)
        if not at:
            return out
        start = at[0]
        # Its opening article goes with it ("a candle", not "a …").
        m = re.search(r"\b(?:a|an|the|your)\s+$", out[:start], re.IGNORECASE)
        if m:
            start = m.start()
        out = (out[:start] + "…" + out[at[1]:])


def is_redraw(last: Optional[Dict[str, Any]], kind: str, title: str, now: datetime) -> bool:
    """Is the card going up now the last one drawn again — the same kind and
    subject within ``REDRAW_MINUTES``? He fixes a card by drawing it again
    (a stray word, a line that fell off the edge); that is one card, and
    counting it twice told the digest "Payday ×2". The same subject an
    hour later is a real repeat and stays one."""
    if not last or str(last.get("kind") or "") != str(kind or ""):
        return False
    age = _age_days(last, now)
    if age is None or age * 24 * 60 > REDRAW_MINUTES:
        return False
    was, new = _clean(last.get("title") or last.get("note"), MAX_TITLE_CHARS), _clean(title, MAX_TITLE_CHARS)
    # Every word counts here, numbers too: "3 days to Oslo" and "2 days to
    # Oslo" are two cards, "Payday friday word" and "Payday, Friday" one.
    a, b = (frozenset(re.findall(r"[a-z0-9]+", t.lower())) for t in (was, new))
    if not a or not b:
        return was.lower() == new.lower()
    return a <= b or b <= a


# ---- reading the old ledger ---------------------------------------------------------

_FIRST_SENTENCE_RE = re.compile(r"^(.*?[.!?])(?:\s|$)", re.DOTALL)
_ABOUT_WIDGET_RE = re.compile(r"\bwidget|\bcard\b|morning scene", re.IGNORECASE)
_NEW_CARD_MARKERS = ("The new card ", "The new one ", "the new card ", "The card now ", "It's now ", "It now ",
                     "It reveals ", "now has ", "new picture card: ", " with a ", " with an ", " with the ",
                     " as a ", " as an ", " card for a ", " card for an ")
# A ledger note says a reveal in more ways than a card's own note may be
# trusted to ("gives the answer (a clock)", "posted the answer now"). Reading
# them liberally is safe here and only here: a backfilled row never closes a
# riddle and is never owed.
_LEDGER_ANSWER_RE = re.compile(r"\b(?:gives?|gave|posts?|posted|reveals?|has|shows?|with) the (?:riddle'?s? )?answer\b"
                               r"|\bthe answer \(", re.IGNORECASE)


def card_from_decision(reason: str) -> Optional[Dict[str, str]]:
    """One of the pulse's old decision notes ("I replaced the octopus card
    on the owner's phone … with a riddle: …") read back as the card it put up:
    ``{kind, title, note}``, or None when the note is about another surface
    or changed nothing. Used once, to seed the history from the ledger."""
    text = _clean(reason, 600)
    if not text.startswith("I "):
        return None
    first = _FIRST_SENTENCE_RE.match(text)
    opening = first.group(1) if first else text
    if not _ABOUT_WIDGET_RE.search(opening) or re.search(r"\bleft\b[^.]*\b(alone|as it is)\b", opening, re.IGNORECASE):
        return None
    spots = [(text.find(m), m) for m in _NEW_CARD_MARKERS if text.find(m) >= 0]
    if spots:
        at, marker = min(spots)
        said = text[at + len(marker):]
    elif first and text[first.end():].strip():
        said = text[first.end():].strip()  # "I replaced the X card. <what the new one is>"
    else:
        said = text
    sentence = _FIRST_SENTENCE_RE.match(said)
    described = (sentence.group(1) if sentence else said).strip()
    if len(described) < 4:
        described = said.strip() or text
    # The head names the card ("a riddle: …"); a footer further on ("…and
    # the riddle answer is due then too") must not rename it.
    kind, whole = kind_of(None, described[:60]), kind_of(None, described)
    promised = bool(_PROMISED_RE.search(described))
    if kind == "other" or (kind == "riddle" and whole == "answer" and not promised):
        kind = whole
    if kind in ("riddle", "other") and not promised and _LEDGER_ANSWER_RE.search(described):
        kind = "answer"
    title = handle_of(None, described, kind)
    # A title that is a piece of a sentence ("'s quiet overnight and doesn't
    # claim") means the note described the widget rather than named a card.
    if is_fragment(title):
        return None
    return {"kind": kind, "title": title, "note": _clean(described, MAX_NOTE_CHARS)}


# ---- where a card came from (2026-12-20) ------------------------------------------
#
# The cards that land draw on the owner's own life, and "why is that there?" must
# have an answer. A card keeps its provenance server-side: what he
# said it drew on (the ``screen`` tool's ``source``), which memory ids exist,
# the turn, the pulse's trigger, what the turn looked at. Facts for him and for
# the owner; nothing here refuses a card.

# The owner's own life: their calendar, threads, photos and own words, Edward's
# memory of them, and the pursuits and sessions on their behalf.
OWN_SOURCE_KINDS = ("memory", "calendar", "thread", "message", "pursuit", "session", "photo", "commitment", "owner")
WORLD_SOURCE_KINDS = ("web", "thought", "day")
SOURCE_KINDS = OWN_SOURCE_KINDS + WORLD_SOURCE_KINDS
_SOURCE_ALIASES = {"memories": "memory", "cal": "calendar", "event": "calendar", "chat": "thread",
                   "messages": "message", "imessage": "message", "url": "web", "search": "web", "photos": "photo",
                   "self": "thought", "mine": "thought", "date": "day", "season": "day"}
MAX_SOURCES = 6
MAX_SOURCE_REF_CHARS = 120
MAX_SAID_CHARS = 400
OWN_SHARE_CARDS = 12
_SOURCE_SPLIT = re.compile(r"\s*[,;|\n]\s*")


def parse_source(raw: Any) -> List[Dict[str, str]]:
    """``"calendar:Dentist 8 am, memory:3f2a; web:https://…"`` → ``[{kind, ref}]``.
    A kind he did not use from ``SOURCE_KINDS`` is ``other`` with the whole
    item as its ref. At most ``MAX_SOURCES``. Pure."""
    out: List[Dict[str, str]] = []
    for item in _SOURCE_SPLIT.split(str(raw or "").strip()):
        item = item.strip()
        if not item:
            continue
        head, sep, rest = item.partition(":")
        kind = _SOURCE_ALIASES.get(head.strip().lower(), head.strip().lower())
        if kind in SOURCE_KINDS and (sep or " " not in head.strip()):
            out.append({"kind": kind, "ref": rest.strip()[:MAX_SOURCE_REF_CHARS] if sep else ""})
        else:
            out.append({"kind": "other", "ref": item[:MAX_SOURCE_REF_CHARS]})
        if len(out) >= MAX_SOURCES:
            break
    return out


def cites_owner(card: Dict[str, Any]) -> Optional[bool]:
    """True when the card says it drew on the owner's own life, False when it
    names only the world, None when it named nothing."""
    prov = (card or {}).get("provenance")
    sources = [s for s in (prov or {}).get("source") or [] if isinstance(s, dict)] if isinstance(prov, dict) else []
    if not sources:
        return None
    return any(s.get("kind") in OWN_SOURCE_KINDS for s in sources)


def own_share_line(cards: Sequence[Dict[str, Any]], now: datetime) -> Optional[str]:
    """"4 of your last 12 widget cards drew on the owner's own life …, 6 on the world,
    2 said nothing" — a fact for the trigger. None with no cards."""
    dated = [c for c in cards if _utc(c.get("at")) is not None]
    dated.sort(key=lambda c: _utc(c["at"]))
    last = dated[-OWN_SHARE_CARDS:]
    if not last:
        return None
    marks = [cites_owner(c) for c in last]
    own, world, unsaid = marks.count(True), marks.count(False), marks.count(None)
    line = (f"{own} of your last {len(last)} widget cards drew on {owner_name()}'s own life (their calendar, threads, "
            f"your memory of them), {world} on the world")
    return line + (f", {unsaid} said nothing of where they came from." if unsaid else ".")


WEEK_DAYS = 7
MAX_WEEK_CHARS = 900
_DREW_ON = {True: f"{owner_name()}'s life", False: "the world", None: "no source"}


def week_lines(cards: Sequence[Dict[str, Any]], now: datetime, tz: Any = None) -> List[str]:
    """This week's cards one by one, newest first, each with its kind, its
    subject and what it drew on (2026-12-20: a check found several
    repeating a subject — the month's kind lines can bury this week's
    subjects). A fact for the trigger; nothing when he drew nothing."""
    week = [c for c in cards if (age := _age_days(c, now)) is not None and age <= WEEK_DAYS]
    if not week:
        return []
    week.sort(key=lambda c: _utc(c["at"]), reverse=True)
    items = []
    for c in week:
        label = _short(_clean(c.get("title") or c.get("note"), MAX_TITLE_CHARS) or "untitled", 36)
        items.append(f"{_when(c.get('at'), now, tz)} {c.get('kind') or 'other'} “{label}” ({_DREW_ON[cites_owner(c)]})")
    head = f"This week's widget cards ({len(week)}, newest first): "
    out, line = [], head
    for item in items:
        piece = item if line == head else " · " + item
        if len(line) + len(piece) > MAX_WEEK_CHARS:
            break
        line += piece
    out.append(line)
    return out


def _source_phrase(s: Dict[str, Any]) -> str:
    kind, ref = str(s.get("kind") or "other"), str(s.get("ref") or "")
    if not ref:
        return kind
    if kind in ("memory", "thread", "message", "web"):
        return f"{kind} {ref}"
    return f"{kind} '{ref}'"


def provenance_phrase(prov: Optional[Dict[str, Any]]) -> str:
    """"drew on calendar 'Dentist 8 am', memory 3f2a; looked at messages,
    memory; a pulse (cron)" — the answer to "why is that on my widget"."""
    if not isinstance(prov, dict):
        return "no source kept"
    bits: List[str] = []
    sources = [s for s in prov.get("source") or [] if isinstance(s, dict)]
    bits.append("drew on " + ", ".join(_source_phrase(s) for s in sources) if sources else "said nothing of its source")
    if prov.get("missing"):
        bits.append("cited memories that do not exist: " + ", ".join(map(str, prov["missing"])))
    if prov.get("looked"):
        bits.append("looked at " + ", ".join(map(str, prov["looked"])))
    who = prov.get("turn_source")
    if who:
        bits.append(f"a {who} turn" + (f" ({prov['trigger']})" if prov.get("trigger") else ""))
    return "; ".join(bits)
