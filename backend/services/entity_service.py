"""
Entity extraction and management service for Edward.

Handles:
- LLM-based entity extraction from conversations
- Entity resolution (name/alias matching)
- Entity-to-memory linking
- Fast substring detection for retrieval-time entity matching
"""

import asyncio
import json
import re
import uuid
from typing import List, Optional, Tuple
from datetime import datetime

from sqlalchemy import case, select, func, or_, update
from langchain_core.messages import HumanMessage

from services.llm_utils import build_background_llm, make_background_system_message
from services.json_parsing import extract_json_payload
from services.database import async_session, EntityModel, EntityMentionModel

import time

# Entity extraction runs off the critical path (see
# memory_service._link_entities_in_background), so the budget is generous:
# 30 s was under the call's p90 (48 % timed out, each a
# paid request thrown away). Each message is clipped.
ENTITY_TIMEOUT_SECONDS = 90
ENTITY_MESSAGE_MAX_CHARS = 4000


ENTITY_EXTRACTION_PROMPT = """Analyze this conversation and extract entities (people, projects, places, organizations, topics).

For each entity, provide:
- name: the primary name used
- entity_type: one of "person", "project", "place", "org", "topic"
- aliases: list of alternate names/references used (empty list if none)
- relationship: how this entity relates to the conversation (e.g., "subject", "mentioned", "discussed")

Return ONLY a JSON array. Example:
[
  {{"name": "Sarah", "entity_type": "person", "aliases": ["Sarah Chen"], "relationship": "discussed"}},
  {{"name": "Project Atlas", "entity_type": "project", "aliases": ["Atlas"], "relationship": "subject"}}
]

If no entities found, return [].

Conversation:
{conversation}"""


def _conversation_text(messages: list) -> str:
    """The last 10 messages as text for the entity prompt, capped. Pure."""
    from services.message_text import format_conversation
    return format_conversation(messages, 10, message_max_chars=ENTITY_MESSAGE_MAX_CHARS)


async def extract_entities(messages: list) -> List[dict]:
    """Use LLM to identify entities from conversation messages.

    Args:
        messages: List of message dicts with 'role' and 'content' keys

    Returns:
        List of entity dicts with name, entity_type, aliases, relationship
    """
    conversation_text = _conversation_text(messages)

    if not conversation_text.strip():
        return []

    llm = build_background_llm(max_tokens=1024)
    started = time.monotonic()

    try:
        response = await asyncio.wait_for(
            llm.ainvoke([
                make_background_system_message(
                    "Extract entities (people, projects, places, orgs, topics) from conversations. Return ONLY a JSON array.",
                ),
                HumanMessage(content=ENTITY_EXTRACTION_PROMPT.format(conversation=conversation_text)),
            ]),
            timeout=ENTITY_TIMEOUT_SECONDS,
        )

        response_text = response.content
        if isinstance(response_text, list):
            response_text = " ".join(
                block.get("text", "") if isinstance(block, dict) else str(block)
                for block in response_text
            )
        response_text = response_text.strip()

        entities = extract_json_payload(
            response_text, expected="array", subsystem="entity_extraction"
        )
        if isinstance(entities, list):
            # Validate each entity has required fields
            valid = []
            for e in entities:
                if isinstance(e, dict) and e.get("name") and e.get("entity_type"):
                    if e["entity_type"] not in ("person", "project", "place", "org", "topic"):
                        e["entity_type"] = "topic"
                    valid.append(e)
            print(f"[ENTITY] ok {len(valid)} entities in {time.monotonic() - started:.1f}s")
            return valid

    except asyncio.TimeoutError:
        print(f"[ENTITY] timed out after {ENTITY_TIMEOUT_SECONDS}s")
    except Exception as e:
        print(f"[ENTITY] Extraction failed: {e}")

    return []


# ---- what may be somebody's other name ---------------------------------------
#
# Two mistakes to avoid: looking an alias up as a fragment of the list's text
# ("al" is inside "walt"), and keeping whatever a chat called somebody as their
# name ("she", "babe", the number of the person they were writing to). A person's memories are found
# through these names, so a wrong one hands him somebody else's.

# Words that point at someone without naming them.
_POINTERS = frozenset("""
    i me my myself you your yourself he him his himself she her hers herself they them their we us our it its who
    user owner sender recipient contact person someone somebody friend assistant bot ai robot
    babe baby bb bae honey hun love lover dear sweetie bro dude man girl guy
    mom mommy mother mum dad daddy father parent parents sister brother son daughter wife husband girlfriend
    boyfriend gf bf partner fiance fiancee fiancé fiancée spouse grandma grandpa grandmother grandfather boss
    home work phone email mail chat thread group message note number icloud gmail imessage whatsapp
""".split())
_ARTICLES = re.compile(r"^(?:the|a|an|my|your|his|her|their|our|this|that)\s+", re.I)
# Everyone calls these two by many words that are not theirs: their rows are
# complete as they stand, and learn no more.
FIXED_NAMES = frozenset({"owner", "edward"})


def names_someone(alias: str) -> bool:
    """Whether a chat's word for somebody is a name that would find them again:
    not a pronoun, an endearment, a relation or a sentence. Pure."""
    s = " ".join(str(alias or "").split())
    if len(s) < 2 or len(s) > 60 or len(s.split()) > 5:
        return False
    if _RELATIONAL.search(s.lower()):
        return False
    bare = _ARTICLES.sub("", s).lower().strip(" .,!?@#'\"“”")
    return bool(bare) and bare not in _POINTERS and not (_ARTICLES.match(s) and len(bare.split()) == 1)


def new_aliases(entity_name: str, entity_type: str, have: List[str], offered: List[str],
                taken: set = frozenset()) -> List[str]:
    """Which of ``offered`` this entity should learn. ``taken`` are names and
    handles (lower case) that are another person's. A phone or an email is
    never learned from a chat's wording: who a handle belongs to is the
    address book's to say (``contact_identity_service``). Pure."""
    if entity_type == "person" and entity_name.strip().lower() in FIXED_NAMES:
        return []
    known = {str(a).lower() for a in have} | {entity_name.lower()}
    out = []
    for a in offered or []:
        a = " ".join(str(a or "").split())
        low = a.lower()
        if not a or low in known or low in taken or not names_someone(a):
            continue
        if entity_type == "person" and person_handles(a, []):
            continue
        known.add(low)
        out.append(a)
    return out


async def resolve_entity(name: str, entity_type: Optional[str] = None) -> Optional[EntityModel]:
    """Case-insensitive lookup by name, then by a whole alias (never a
    fragment of one). Of several, the one mentioned most."""
    name = " ".join((name or "").split())
    if not name:
        return None
    most = (EntityModel.mention_count.desc().nulls_last(), EntityModel.id)
    async with async_session() as session:
        for match in (func.lower(EntityModel.name) == name.lower(),
                      # Aliases are a JSON array's text: the quotes make it a whole one.
                      or_(func.lower(EntityModel.aliases).contains(json.dumps(name.lower()), autoescape=True),
                          func.lower(EntityModel.aliases).contains(json.dumps(name.lower(), ensure_ascii=False),
                                                                   autoescape=True))):
            query = select(EntityModel).where(match)
            if entity_type:
                query = query.where(EntityModel.entity_type == entity_type)
            found = (await session.execute(query.order_by(*most).limit(1))).scalars().first()
            if found is not None:
                return found
    return None


async def _taken_names(session, entity_id: Optional[str]) -> set:
    """Every other person's name, lower case: none of them is an alias here."""
    rows = (await session.execute(select(EntityModel.id, EntityModel.name).where(
        EntityModel.entity_type == "person"))).all()
    return {n.lower() for i, n in rows if i != entity_id and n}


async def upsert_entity(
    name: str,
    entity_type: str,
    aliases: Optional[List[str]] = None,
    metadata: Optional[dict] = None,
) -> EntityModel:
    """Resolve then create or update an entity. Increments mention_count."""
    existing = await resolve_entity(name, entity_type)

    async with async_session() as session:
        if existing:
            # Update existing entity
            result = await session.execute(
                select(EntityModel).where(EntityModel.id == existing.id)
            )
            entity = result.scalar_one()
            entity.mention_count = (entity.mention_count or 0) + 1
            entity.last_seen = datetime.utcnow()

            # Merge aliases
            if aliases:
                current = json.loads(entity.aliases) if entity.aliases else []
                taken = await _taken_names(session, entity.id) if entity.entity_type == "person" else set()
                learned = new_aliases(entity.name, entity.entity_type, current, aliases, taken)
                if learned:
                    entity.aliases = json.dumps(current + learned)

            # Merge metadata
            if metadata:
                current_meta = json.loads(entity.metadata_json) if entity.metadata_json else {}
                current_meta.update(metadata)
                entity.metadata_json = json.dumps(current_meta)

            await session.commit()
            await session.refresh(entity)
            return entity
        else:
            # Create new entity
            taken = await _taken_names(session, None) if entity_type == "person" and aliases else set()
            aliases = new_aliases(name, entity_type, [], aliases or [], taken)
            entity = EntityModel(
                id=str(uuid.uuid4()),
                name=name,
                entity_type=entity_type,
                aliases=json.dumps(aliases) if aliases else None,
                metadata_json=json.dumps(metadata) if metadata else None,
                mention_count=1,
            )
            session.add(entity)
            await session.commit()
            await session.refresh(entity)
            print(f"[ENTITY] Created new entity: {name} ({entity_type})")
            return entity


async def link_entity_to_memory(
    entity_id: str,
    memory_id: Optional[str],
    conversation_id: Optional[str] = None,
    relationship: Optional[str] = None,
    snippet: Optional[str] = None,
) -> Optional[EntityMentionModel]:
    """Create an EntityMention linking entity to memory. Deduplicates by (entity_id, memory_id)."""
    if not memory_id:
        return None

    async with async_session() as session:
        # Check for existing link
        existing = await session.execute(
            select(EntityMentionModel).where(
                EntityMentionModel.entity_id == entity_id,
                EntityMentionModel.memory_id == memory_id,
            )
        )
        if existing.scalar_one_or_none():
            return None

        mention = EntityMentionModel(
            id=str(uuid.uuid4()),
            entity_id=entity_id,
            memory_id=memory_id,
            conversation_id=conversation_id,
            relationship=relationship,
            context_snippet=snippet[:500] if snippet else None,
        )
        session.add(mention)
        await session.commit()
        return mention


async def get_entity_memories(entity_id: str, limit: int = 10, *, live_only: bool = False) -> List[dict]:
    """Load the memories linked to an entity via entity_mentions: the rows
    it is the subject of first (facts and preferences before the rest), then
    the newest.

    ``live_only`` keeps only mentions of rows that exist and have not
    lapsed (``valid_until``), before the limit: filtered
    after it, retired mentions read first crowded out the live ones.

    Returns list of dicts with memory_id, relationship, context_snippet.
    """
    from services.database import MemoryModel

    query = (
        select(EntityMentionModel)
        .where(EntityMentionModel.entity_id == entity_id)
        .where(EntityMentionModel.memory_id.isnot(None))
        .outerjoin(MemoryModel, MemoryModel.id == EntityMentionModel.memory_id)
    )
    if live_only:
        query = query.where(MemoryModel.id.isnot(None)).where(
            or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > datetime.utcnow())
        )
    # Their own durable facts first, then what they are the subject of, then
    # the newest. The old order was the mention's random
    # uuid, so a person's address sat behind whatever ids sorted higher.
    subject = EntityMentionModel.relationship == "subject"
    order = (
        case((subject & MemoryModel.memory_type.in_(("fact", "preference")), 0), else_=1),
        case((subject, 0), else_=1),
        MemoryModel.created_at.desc().nulls_last(),
        EntityMentionModel.id.desc(),
    )
    async with async_session() as session:
        result = await session.execute(query.order_by(*order).limit(limit))
        mentions = list(result.scalars().all())

    return [
        {
            "memory_id": m.memory_id,
            "relationship": m.relationship,
            "context_snippet": m.context_snippet,
        }
        for m in mentions
    ]


async def detect_entities_in_text(text_input: str) -> List[EntityModel]:
    """Fast path: substring match against known entity names and aliases.

    Used during retrieval for quick entity detection without LLM calls. Only
    entities something live is remembered about: every entity
    was once loaded for a turn that names someone, most of them with no live
    memory, and the turn reads only the first three it finds.
    """
    if not text_input or len(text_input) < 2:
        return []

    from services.database import MemoryModel

    text_lower = text_input.lower()
    matched = []

    remembered = (select(EntityMentionModel.entity_id)
                  .join(MemoryModel, MemoryModel.id == EntityMentionModel.memory_id)
                  .where(or_(MemoryModel.valid_until.is_(None), MemoryModel.valid_until > datetime.utcnow())))
    async with async_session() as session:
        result = await session.execute(select(EntityModel).where(EntityModel.id.in_(remembered)))
        all_entities = list(result.scalars().all())

    for entity in all_entities:
        # Check name
        if entity.name.lower() in text_lower:
            matched.append(entity)
            continue

        # Check aliases
        if entity.aliases:
            try:
                aliases = json.loads(entity.aliases)
                if any(alias.lower() in text_lower for alias in aliases):
                    matched.append(entity)
            except (json.JSONDecodeError, TypeError):
                pass

    return matched


def _names_of(entity) -> List[str]:
    names = [entity.name] if getattr(entity, "name", None) else []
    try:
        names += [a for a in json.loads(entity.aliases or "[]") if isinstance(a, str)]
    except (json.JSONDecodeError, TypeError):
        pass
    return [n for n in names if n.strip()]


def rank_detected(entities: List[EntityModel], text_input: str) -> List[EntityModel]:
    """The detected entities best first: the longest
    name or alias found as whole words in the text, a person before the
    rest, then its own name before an alias at equal length; a
    substring-only match ("CL" inside "clay") last.
    Detection is a substring scan, and the turn reads only the first three.
    Pure."""
    text_lower = (text_input or "").lower()

    def best(entity) -> tuple:
        found = [(len(n), i == 0) for i, n in enumerate(_names_of(entity))
                 if re.search(r"(?<!\w)" + re.escape(n.lower()) + r"(?!\w)", text_lower)]
        return max(found, default=(0, False))

    def key(entity) -> tuple:
        length, own_name = best(entity)
        return (-length, getattr(entity, "entity_type", None) != "person", not own_name)

    return sorted(entities, key=key)


async def list_entities(
    entity_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[EntityModel]:
    """List entities with optional type filter."""
    async with async_session() as session:
        query = select(EntityModel)
        if entity_type:
            query = query.where(EntityModel.entity_type == entity_type)
        query = query.order_by(EntityModel.mention_count.desc()).limit(limit).offset(offset)
        result = await session.execute(query)
        return list(result.scalars().all())


async def get_entity_count() -> int:
    """Get total entity count."""
    async with async_session() as session:
        result = await session.execute(select(func.count()).select_from(EntityModel))
        return result.scalar() or 0


# ---------------------------------------------------------------------------
# One person, one row 
# ---------------------------------------------------------------------------
#
# Extraction can make "Nick Fern" and "Nico Fern" two people sharing
# one phone number, so anything keyed on the person (a loop's watch, recall
# by entity) sees half of them. The nightly folds such pairs — code only, and
# conservatively: they must share a handle (a phone's last ten digits, or an
# email) *and* have names that can be one person ("Nick"/"Nico" with the
# same surname, "Kai"/"Kai Tan"). The owner
# themselves and relational labels ("the owner's friend") are never merged; each
# merge is checked against the row kept, never transitively.

_RELATIONAL = re.compile(r"'s\b|’s\b")


def person_handles(name: str, aliases: List[str]) -> set:
    """A person's handles: ``p:<last 10 digits>`` and ``e:<email>``. Pure."""
    out = set()
    for a in [name] + list(aliases or []):
        s = str(a or "").strip().lower()
        digits = re.sub(r"\D", "", s)
        if len(digits) >= 10 and re.fullmatch(r"[\d+()\-. ]+", s):
            out.add("p:" + digits[-10:])
        elif re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", s):
            out.add("e:" + s)
    return out


def _tokens(name: str) -> List[str]:
    return [t for t in re.sub(r"[^a-z0-9' ]", " ", str(name or "").lower()).split() if t]


def never_merged(name: str) -> bool:
    """The owner himself, or a relational label. Pure."""
    t = _tokens(name)
    return not t or t[0] == "owner" or bool(_RELATIONAL.search(str(name or "").lower()))


def names_compatible(a: str, b: str) -> bool:
    """Whether two names can be one person. Pure."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if long_[:len(short)] == short:
        return True  # "sam" / "sam porter", "mary ann" / "mary ann cole"
    import os.path as _p

    common = len(_p.commonprefix([short[0], long_[0]]))
    # One first name the other's prefix ("storm"/"stormy"), or a nickname
    # sharing its first three letters ("nick"/"nicholas").
    first_ok = (short[0].startswith(long_[0]) or long_[0].startswith(short[0])
                or common >= 3)
    if len(short) == 1:
        return first_ok and len(short[0]) >= 3  # "robby" / "rob miller"
    return first_ok and short[-1] == long_[-1]  # "nick hall" / "nicholas hall"


def plan_person_merges(rows: List[dict]) -> List[Tuple[str, str]]:
    """``(kept_id, merged_id)`` pairs for person rows ``{id, name, aliases,
    mentions}``: same handle, compatible names, kept = more mentions. Pure."""
    by_id = {r["id"]: r for r in rows}
    groups: dict = {}
    for r in rows:
        if never_merged(r["name"]):
            continue
        for h in person_handles(r["name"], r.get("aliases") or []):
            groups.setdefault(h, []).append(r["id"])
    gone: set = set()
    plan: List[Tuple[str, str]] = []
    for ids in groups.values():
        live = [i for i in dict.fromkeys(ids) if i not in gone]
        if len(live) < 2:
            continue
        live.sort(key=lambda i: (-(by_id[i].get("mentions") or 0), by_id[i]["name"]))
        keep = live[0]
        for other in live[1:]:
            if names_compatible(by_id[keep]["name"], by_id[other]["name"]):
                plan.append((keep, other))
                gone.add(other)
    return plan


async def merge_duplicate_people() -> List[dict]:
    """Fold person rows that are one person (``plan_person_merges``): the
    other's mentions move to the kept row (a mention it already has is
    dropped), its name and aliases become aliases, counts add up. Returns
    what was merged. Never raises."""
    from sqlalchemy import delete

    try:
        async with async_session() as session:
            people = (await session.execute(select(EntityModel).where(EntityModel.entity_type == "person"))
                      ).scalars().all()
            rows = []
            for p in people:
                try:
                    aliases = json.loads(p.aliases) if p.aliases else []
                except (TypeError, ValueError):
                    aliases = []
                rows.append({"id": p.id, "name": p.name, "aliases": aliases if isinstance(aliases, list) else [],
                             "mentions": p.mention_count or 0})
            plan = plan_person_merges(rows)
            if not plan:
                return []
            by_id = {p.id: p for p in people}
            done = []
            for keep_id, other_id in plan:
                keep, other = by_id[keep_id], by_id[other_id]
                have = set((await session.execute(select(EntityMentionModel.memory_id).where(
                    EntityMentionModel.entity_id == keep_id, EntityMentionModel.memory_id.isnot(None))))
                    .scalars().all())
                if have:
                    await session.execute(delete(EntityMentionModel).where(
                        EntityMentionModel.entity_id == other_id, EntityMentionModel.memory_id.in_(list(have))))
                await session.execute(update(EntityMentionModel).where(EntityMentionModel.entity_id == other_id)
                                      .values(entity_id=keep_id))
                aliases = json.loads(keep.aliases) if keep.aliases else []
                lower = {str(a).lower() for a in aliases} | {keep.name.lower()}
                for a in [other.name] + (json.loads(other.aliases) if other.aliases else []):
                    if str(a).lower() not in lower:
                        aliases.append(a)
                        lower.add(str(a).lower())
                keep.aliases = json.dumps(aliases)
                keep.mention_count = (keep.mention_count or 0) + (other.mention_count or 0)
                if other.first_seen and (keep.first_seen is None or other.first_seen < keep.first_seen):
                    keep.first_seen = other.first_seen
                if other.last_seen and (keep.last_seen is None or other.last_seen > keep.last_seen):
                    keep.last_seen = other.last_seen
                await session.delete(other)
                done.append({"kept": keep.name, "merged": other.name})
            await session.commit()
        print(f"[ENTITY] merged {len(done)} duplicate people: {done}")
        return done
    except Exception as exc:  # noqa: BLE001 — upkeep never costs the nightly
        print(f"[ENTITY] person merge failed (non-fatal): {exc}")
        return []
