"""Shopping / household list logic for the hub. Pure functions, no I/O.

A list on a wall panel is not a list in an app: nobody opens it to tidy
up. So it maintains itself — ticked items sink to the bottom, stay long
enough to be un-ticked after a mis-tap, then clear on their own.

Open items are a queue (oldest first), not a stack: the thing added first
is the thing that has been needed longest.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

DEFAULT_LISTS: List[str] = ["Groceries", "Household"]

# The list was called "Shopping" until the counter rewrite (2026-11-09);
# its rows are the grocery list, not a third list nobody can add to.
LIST_ALIASES: Dict[str, str] = {"shopping": "Groceries", "grocery": "Groceries", "groceries": "Groceries",
                                "household": "Household", "house": "Household"}


def canonical_list(name: str) -> str:
    """"shopping" / "grocery list" → "Groceries"; another name is kept as typed."""
    raw = " ".join((name or "").split())
    key = raw.lower().removesuffix(" list")
    return LIST_ALIASES.get(key, raw or DEFAULT_LISTS[0])

# How long a ticked item lingers before the board clears it.
CLEAR_DONE_AFTER_MINUTES = 12 * 60

_UTC = timezone.utc


def _aware(value: datetime) -> datetime:
    """DB timestamps are naive UTC."""
    return value.replace(tzinfo=_UTC) if value.tzinfo is None else value


def _sort_key(item):
    created = _aware(item.created_at)
    # done sorts after open; within each group, oldest first.
    return (1 if item.done else 0, created)


def visible_items(items, now: datetime) -> List[Any]:
    now = _aware(now)
    cutoff = now - timedelta(minutes=CLEAR_DONE_AFTER_MINUTES)

    kept = []
    for item in items:
        # A done row with no timestamp predates done_at; keep it rather
        # than let a NULL quietly delete someone's list.
        if item.done and item.done_at is not None and _aware(item.done_at) < cutoff:
            continue
        kept.append(item)

    return sorted(kept, key=_sort_key)


def to_dict(item) -> Dict[str, Any]:
    return {
        "id": item.id,
        "list_name": canonical_list(item.list_name),
        "text": item.text,
        "aisle": aisle_for(item.text),
        "done": bool(item.done),
        "created_by": item.created_by,
        "done_by": item.done_by,
    }


def group_by_list(items, now: datetime) -> Dict[str, List[Dict[str, Any]]]:
    """Every default list appears, even empty — the UI needs somewhere to add."""
    grouped: Dict[str, List[Dict[str, Any]]] = {name: [] for name in DEFAULT_LISTS}
    for item in visible_items(items, now):
        grouped.setdefault(canonical_list(item.list_name), []).append(to_dict(item))
    return grouped


# ---------------------------------------------------------------------------
# Grocery manners (2026-11-09)
# ---------------------------------------------------------------------------
#
# The list is mostly filled by voice and by Edward, a breath at a time
# ("milk, eggs and bread"), and read in a shop, an aisle at a time.

import re  # noqa: E402

MAX_ITEM_CHARS = 80
MAX_ITEMS_PER_ADD = 30

# Walked in the order a shop is: the list reads top to bottom as you go.
AISLES: List[str] = ["Produce", "Bakery", "Meat & fish", "Dairy", "Frozen", "Pantry", "Drinks", "Household",
                     "Pets", "Other"]

_AISLE_WORDS: Dict[str, tuple] = {
    "Pets": ("cat ", "dog ", "litter", "kibble", "pet ", "treats", "chewy", "pill pocket"),
    "Produce": ("apple", "banana", "lemon", "lime", "orange", "berr", "grape", "avocado", "tomato", "potato",
                "onion", "garlic", "ginger", "lettuce", "spinach", "kale", "carrot", "celery", "pepper",
                "cucumber", "zucchini", "squash", "broccoli", "cauliflower", "mushroom", "herb", "cilantro",
                "parsley", "basil", "scallion", "salad", "fruit", "veg", "corn", "melon", "peach", "pear",
                "mango", "pineapple", "cabbage", "asparagus", "green beans", "shallot", "jalape"),
    "Bakery": ("bread", "bagel", "bun", "tortilla", "baguette", "croissant", "muffin", "pita", "naan", "roll"),
    "Meat & fish": ("chicken", "beef", "pork", "bacon", "sausage", "turkey", "steak", "salmon", "shrimp", "fish",
                    "ham", "lamb", "tuna steak", "ground "),
    "Dairy": ("milk", "cheese", "butter", "yogurt", "yoghurt", "cream", "egg", "half and half", "creamer",
              "parmesan", "mozzarella", "feta", "tofu"),
    "Frozen": ("frozen", "ice cream", "popsicle", "pizza"),
    "Drinks": ("juice", "soda", "seltzer", "sparkling", "wine", "beer", "kombucha", "la croix", "gatorade"),
    "Household": ("paper towel", "toilet paper", "tissue", "soap", "detergent", "trash bag", "foil", "sponge",
                  "dish", "laundry", "bleach", "cleaner", "battery", "batteries", "light bulb", "shampoo",
                  "toothpaste", "deodorant", "ziploc", "parchment", "plastic wrap"),
    "Pantry": ("coffee", "tea", "rice", "pasta", "noodle", "flour", "sugar", "salt", "oil", "vinegar", "sauce",
               "beans", "lentil", "cereal", "oat", "granola", "honey", "peanut butter", "jam", "jelly", "spice",
               "stock", "broth", "can ", "canned", "chips", "cracker", "nuts", "almond", "chocolate", "cookie",
               "snack", "ketchup", "mustard", "mayo", "salsa", "syrup", "baking", "yeast", "vanilla", "tuna"),
}
# "oat milk" is dairy-aisle, "peanut butter" is pantry: the longer phrase wins.
_AISLE_INDEX = sorted(((w, aisle) for aisle, words in _AISLE_WORDS.items() for w in words),
                      key=lambda pair: -len(pair[0]))
# First match by position in the text would send "oat milk" to Pantry; these
# decide by what the thing is.
_AISLE_HEADS = {"milk": "Dairy", "butter": "Dairy", "cream": "Dairy"}
_AISLE_PHRASES = {"peanut butter": "Pantry", "almond butter": "Pantry", "ice cream": "Frozen",
                  "cream cheese": "Dairy", "coconut milk": "Pantry"}


def aisle_for(text: str) -> str:
    """Where in the shop this is, by keyword. "Other" is an honest answer."""
    t = f" {' '.join((text or '').lower().split())} "
    for phrase, aisle in _AISLE_PHRASES.items():
        if phrase in t:
            return aisle
    for word in ("cat ", "dog ", "litter", "kibble", "pet "):
        if f" {word}" in t or t.strip().startswith(word):
            return "Pets"
    last = t.split()[-1] if t.split() else ""
    if last in _AISLE_HEADS:
        return _AISLE_HEADS[last]
    for word, aisle in _AISLE_INDEX:
        if word in t:
            return aisle
    return "Other"


_SPLIT = re.compile(r"[,;\n]+")
# "milk and eggs" is two things; "mac and cheese" is one. Only the last
# "and" of a comma list, or an "and" between two single words that is not a
# known pair, splits.
_PAIRS = {"mac and cheese", "half and half", "salt and pepper", "oil and vinegar", "peanut butter and jelly",
          "fish and chips", "rice and beans", "bread and butter"}


def split_items(text: str) -> List[str]:
    """One breath ("milk, eggs and bread") → its items, trimmed, in order."""
    chunks = [c.strip(" .") for c in _SPLIT.split(text or "")]
    chunks = [c for c in chunks if c]
    several = len(chunks) > 1
    out: List[str] = []
    for chunk in chunks:
        low = chunk.lower()
        parts = [chunk]
        if " and " in low and low not in _PAIRS and (several or len(low.split()) == 3):
            head, _, tail = chunk.rpartition(" and ")
            if head.strip() and tail.strip() and f"{head} and {tail}".lower() not in _PAIRS:
                parts = [head.strip(), tail.strip()]
        elif low.startswith("and "):
            parts = [chunk[4:].strip()]
        for part in parts:
            part = " ".join(part.split())[:MAX_ITEM_CHARS]
            if part and part.lower() not in (p.lower() for p in out):
                out.append(part)
    return out[:MAX_ITEMS_PER_ADD]


def _same(a: str, b: str) -> bool:
    return " ".join((a or "").lower().split()) == " ".join((b or "").lower().split())


def already_open(text: str, list_name: str, rows) -> bool:
    """True when this is already on the list, un-ticked: asking twice for
    milk is one carton."""
    target = canonical_list(list_name)
    return any(not r.done and canonical_list(r.list_name) == target and _same(r.text, text) for r in rows)


def usuals(rows, list_name: str, limit: int = 12) -> List[str]:
    """What this house keeps buying and does not have down right now: the
    one-tap chips under the list. Bought at least twice, most often first."""
    target = canonical_list(list_name)
    counts: Dict[str, int] = {}
    first_seen: Dict[str, int] = {}
    open_now = set()
    for i, r in enumerate(rows):
        if canonical_list(r.list_name) != target:
            continue
        key = " ".join((r.text or "").lower().split())
        if not key:
            continue
        if not r.done:
            open_now.add(key)
            continue
        counts[key] = counts.get(key, 0) + 1
        first_seen.setdefault(key, i)
    keep = [k for k, n in counts.items() if n >= 2 and k not in open_now]
    keep.sort(key=lambda k: (-counts[k], first_seen[k]))
    return keep[:limit]
