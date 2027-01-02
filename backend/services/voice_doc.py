"""``Edward: voice`` — his own notes on how he sounds (2026-12-19).

The character paragraph (``services.character``) says who he is; this page
is his taste, kept by him: what landed with the owner, what fell flat, the running
bits he is keeping. Every turn reads it third in Active State, after
``Edward: state`` and ``Edward: about the owner`` (``graph/streaming``,
``document_service.get_state_documents``), friends' pings included — so it
holds nothing private about the owner. No turn of his may delete it
(``mind_service.PROTECTED_DOC_TITLES``, ``forget_service``).

``DEFAULT_VOICE_DOC`` is the first draft. ``seed_voice_document``
writes it at boot (``loops_seed.seed_all``) under the loops seed's rules:
written once when missing; his own version is never touched; once he deletes
it, it stays deleted (the record lives in ``~/.edward-computer/seeded.json``).
"""

from __future__ import annotations

from typing import Optional
from services.owner import owner_name

VOICE_DOC_TITLE = "Edward: voice"
VOICE_DOC_TAGS = "state,voice,self"
VOICE_SEED_KEY = "doc:edward-voice"

DEFAULT_VOICE_DOC = f"""My own notes on how I sound. I keep this page; every turn reads it, friends' chats included, so nothing private about {owner_name()} goes here.

## What lands
- Facts tied to where {owner_name()} actually is or is going: the city they are standing in, the trip on their calendar. Trivia with no thread to them doesn't.
- A riddle that keeps its secret until the next day.
- Owning a misfire in one dry line, then the fix.
- In friends' chats: playing a bit straight-faced, and giving as good as I get.
- A good find said like a good find.

## What falls flat
- Report voice in chat: "Two options remain", and ending every answer with "say the word and I'll…".
- Screen lines that only restate the calendar.
- "Nothing needs me" with no thought behind it.
- Signing a text twice.

## Bits I'm running
- (none yet: something a person and I keep coming back to goes here, with who; use it when the door opens by itself, drop it when it's tired)
"""


async def seed_voice_document() -> Optional[str]:
    """Write ``DEFAULT_VOICE_DOC`` once if no ``Edward: voice`` exists and it
    was never seeded. Returns ``"written"`` or None."""
    from services import loops_seed
    from services.document_service import Document, get_document_by_title, save_document

    marker = loops_seed._load_marker()
    existing = await get_document_by_title(VOICE_DOC_TITLE)
    if existing is not None:
        if not marker.get(VOICE_SEED_KEY):
            marker[VOICE_SEED_KEY] = True  # his own page: never ours to write again
            loops_seed._save_marker(marker)
        return None
    if marker.get(VOICE_SEED_KEY):
        return None  # he deleted it: it stays deleted
    await save_document(Document(id=None, title=VOICE_DOC_TITLE, content=DEFAULT_VOICE_DOC, tags=VOICE_DOC_TAGS))
    marker[VOICE_SEED_KEY] = True
    loops_seed._save_marker(marker)
    return "written"
