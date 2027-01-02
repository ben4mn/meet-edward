"""Every table's model, the engine, and ``init_db``'s migrations, run at each start."""

import os
import uuid
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from sqlalchemy import Column, String, Float, Text, DateTime, Integer, BigInteger, Boolean, func, Index, Time, text, Numeric, LargeBinary
from sqlalchemy.dialects.postgresql import JSONB
from pgvector.sqlalchemy import Vector

from models.schemas import DEFAULT_CHAT_MODEL, DEFAULT_SYSTEM_PROMPT
from services.owner import owner_name
from services.timezone_utils import FALLBACK_TZ, default_timezone

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://edward:edward@localhost:5432/edward"
)

# Convert postgresql:// to postgresql+asyncpg:// if needed
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

# Per-connection server_settings:
# - timezone=UTC: our `created_at` columns are TIMESTAMP WITHOUT TIME ZONE,
#   so `server_default=func.now()` is cast through the session's TimeZone
#   setting. Without this pin, rows stored while the cluster was set to
#   America/Chicago end up holding local wall-clock time mislabelled as
#   UTC by the API serializer (iMessage events rendered 5h off).
# - tcp_keepalives_*: on 2026-05-22 a crashed backend left ~15 sessions
#   pinned to heartbeat_config for 4 days because Postgres never noticed
#   the dead client. With keepalives the server probes idle sockets after
#   60s and reaps within ~120s of an unresponsive client.
CONNECT_ARGS = {
    "server_settings": {
        "timezone": "UTC",
        "tcp_keepalives_idle": "60",
        "tcp_keepalives_interval": "10",
        "tcp_keepalives_count": "6",
    }
}

engine = create_async_engine(
    DATABASE_URL,
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
    pool_size=10,
    max_overflow=5,
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=CONNECT_ARGS,
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

Base = declarative_base()

class SettingsModel(Base):
    __tablename__ = "settings"

    id = Column(String, primary_key=True, default="default")
    name = Column(String, default="Edward")
    personality = Column(Text, default="You are Edward, a helpful and friendly AI assistant.")
    model = Column(String, default=DEFAULT_CHAT_MODEL)
    temperature = Column(Float, default=0.7)
    # The default persona names the owner with the token {OWNER}, rendered
    # at compose time (graph/streaming.compose_system_prompt): the name itself
    # is never stored.
    system_prompt = Column(Text, default=DEFAULT_SYSTEM_PROMPT)
    provider = Column(String, default="anthropic")  # read by the apps; nothing else
    password_hash = Column(String, nullable=True)  # Hashed password for web authentication
    debug_streaming = Column(Boolean, default=False, server_default="false", nullable=False)
    # A fresh install's row takes TIMEZONE from .env (setup.sh writes it),
    # else America/Chicago (``timezone_utils.default_timezone``); the
    # server default only fills rows that predate the column.
    timezone = Column(String, default=default_timezone, server_default=FALLBACK_TZ, nullable=False)
    home_city = Column(String, nullable=True)  # "Springfield, Illinois": where the owner lives, for searches and every turn
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ConversationModel(Base):
    __tablename__ = "conversations"

    id = Column(String, primary_key=True)
    title = Column(String, default="New Conversation")
    source = Column(String, default="user")  # "user" | "scheduled_event" | "external_message" | "edward_thought" | ...
    channel = Column(String, default="text")  # "text" | "voice"
    notified_user = Column(Boolean, default=False)  # True if Edward sent push/message to get attention
    search_tags = Column(Text, nullable=True)  # Comma-separated keywords for FTS
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    message_count = Column(Integer, default=0)
    # For Edward-initiated proactive pushes (source="edward_thought"): the
    # narrative he wrote into the push body, surfaced as a synthetic first
    # assistant message in the chat UI so the user can read it and reply.
    initial_message = Column(Text, nullable=True)
    # JSON-encoded signal pack from the wake-up tick (or other context
    # carrier) so that the owner's first reply turn can recover what Edward was
    # actually thinking about. Without it the conversation is amnesiac
    # after the opener.
    context_pack = Column(Text, nullable=True)
    # The owner's last words here and when (2026-12-26): a thread Edward began is
    # theirs together once the owner has written in it (``flow_service``).
    owner_said = Column(Text, nullable=True)
    owner_said_at = Column(DateTime, nullable=True)


class MemoryModel(Base):
    __tablename__ = "memories"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    content = Column(Text, nullable=False)
    embedding = Column(Vector(384), nullable=True)  # all-MiniLM-L6-v2 produces 384-dim vectors
    memory_type = Column(String, nullable=False)  # fact, preference, context, instruction
    importance = Column(Float, default=0.5)  # 0-1 scale
    source_conversation_id = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())  # Track modifications
    last_accessed = Column(DateTime, nullable=True)  # Set on first actual access
    access_count = Column(Integer, default=0)  # Times retrieval RETURNED this
    # "Returned by retrieval" and "actually shown to the model" are different
    # questions. access_count answers the first and feeds the decay curve;
    # used_count answers the second and feeds the tier ladder.
    used_count = Column(Integer, default=0, nullable=False, server_default="0")
    last_used_at = Column(DateTime, nullable=True)
    # times the row reached a turn's final context (his own rows in his
    # own wakes included, unlike last_used_at), and the latest such time.
    # used_count stays citation.
    shown_count = Column(Integer, default=0, nullable=False, server_default="0")
    last_shown_at = Column(DateTime, nullable=True)
    temporal_nature = Column(String, default="timeless")  # timeless, temporary, evolving
    tier = Column(String, default="observation")  # observation, belief, knowledge
    reinforcement_count = Column(Integer, default=0)
    source_type = Column(String, default="inferred")  # user_stated, inferred, tool_derived, imported
    confidence = Column(Float, default=0.5)  # 0-1 scale, independent of importance
    user_id = Column(String, nullable=True, index=True)  # For future multi-user support
    valid_from = Column(DateTime, nullable=True)  # When the belief began (NULL = from created_at)
    valid_until = Column(DateTime, nullable=True)  # When the belief was retired (NULL = still valid)
    # Mind rebuild Phase 1 (2026-09-18): one store for what Edward heard,
    # read, thought and did. ``origin`` says how the memory came to be;
    # ``about`` says whom it concerns. Both are orthogonal to ``tier``.
    origin = Column(String, nullable=False, default="heard", server_default="heard")  # heard, read, thought, did
    about = Column(String, nullable=False, default="owner", server_default="owner")  # owner, contact, self, world
    # --- provenance (2026-09-24) ---
    # Where the row came from, as a small JSON (services/provenance_service.py):
    # the turn, the extraction profile, event ids / chat identifiers when the
    # caller knew them. ``how_do_i_know`` answers from this, never from narration.
    source_ref = Column(Text, nullable=True)
    # When sleep last read this row again (services/memory_tidy.py). NULL: not
    # since it was written or reworded, so tonight's tidy reads it.
    reviewed_at = Column(DateTime, nullable=True)

    __table_args__ = (
        # No vector index, on purpose: an approximate one hands back its ~40
        # nearest rows and drops the retired ones after, so with nine rows in
        # ten retired a question found almost no live rows. Read
        # exactly, the few thousand rows take 10 ms.
        # GIN index for full-text search on content
        Index('ix_memories_content_fts', text("to_tsvector('english', content)"),
              postgresql_using='gin'),
        # Retrieval filters frequently on valid_until — partial index for the
        # common case (valid memories, i.e. NULL or future).
        Index('ix_memories_valid_until', 'valid_until'),
    )


class MemoryChangeModel(Base):
    """What changed one memory or page, with what stood there before
    (services/change_history.py). A tidy or an audit (services/memory_tidy.py)
    writes one ``stamp`` a pass, which ``revert`` puts back whole; any other
    edit has its own, and ``memory(action="undo")`` puts the last one back."""
    __tablename__ = "memory_changes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stamp = Column(DateTime, nullable=False, index=True)
    memory_id = Column(String, nullable=False, index=True)
    action = Column(String(16), nullable=False)  # fix, merge, retire, edit, page
    into_id = Column(String, nullable=True)  # merge: the row that stays
    by = Column(String(24), nullable=False)  # tidy, audit, edit
    why = Column(Text, nullable=True)
    before_json = Column(Text, nullable=False)
    after = Column(Text, nullable=True)  # fix: the new text, when it changed


class DocumentModel(Base):
    """Persistent document store for full documents (recipes, notes, reference guides, etc.)."""
    __tablename__ = "documents"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False)
    tags = Column(String, nullable=True)  # Comma-separated: "work,reference,api"
    embedding = Column(Vector(384), nullable=True)
    source_conversation_id = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    last_accessed = Column(DateTime, server_default=func.now())
    access_count = Column(Integer, default=0)
    user_id = Column(String, nullable=True, index=True)

    __table_args__ = (
        Index('ix_documents_embedding', 'embedding', postgresql_using='hnsw',
              postgresql_with={'m': 16, 'ef_construction': 64},
              postgresql_ops={'embedding': 'vector_cosine_ops'}),
        Index('ix_documents_content_fts',
              text("to_tsvector('english', title || ' ' || content)"),
              postgresql_using='gin'),
    )


class ExternalContactModel(Base):
    """External contacts for SMS/messaging conversations."""
    __tablename__ = "external_contacts"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    phone_number = Column(String, unique=True, nullable=False, index=True)
    conversation_id = Column(String, nullable=False)  # References conversations table
    contact_name = Column(String, nullable=True)  # User can set a friendly name
    platform = Column(String, default="sms")  # sms, whatsapp, etc.
    last_channel = Column(String, default="sms")  # sms or whatsapp — tracks which channel to reply on
    created_at = Column(DateTime, server_default=func.now())
    last_contacted = Column(DateTime, server_default=func.now())


class ScheduledEventModel(Base):
    """Scheduled events for reminders, messages, and self-assigned tasks."""
    __tablename__ = "scheduled_events"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id = Column(String, nullable=True)  # Which conversation to execute in
    description = Column(Text, nullable=False)  # What Edward should do
    scheduled_at = Column(DateTime, nullable=False)  # Original scheduled time
    next_fire_at = Column(DateTime, nullable=False, index=True)  # Next execution time
    recurrence_pattern = Column(String, nullable=True)  # Cron string for recurring events
    status = Column(String, default="pending")  # pending/processing/completed/cancelled/failed
    created_by = Column(String, default="edward")  # "user" or "edward"
    delivery_channel = Column(String, nullable=True)  # sms/imessage/null for auto
    last_fired_at = Column(DateTime, nullable=True)
    fire_count = Column(Integer, default=0)
    last_result = Column(Text, nullable=True)
    event_metadata = Column(Text, nullable=True)  # JSON text for extra data
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class SkillModel(Base):
    """Skills/integrations configuration and status."""
    __tablename__ = "skills"

    id = Column(String, primary_key=True)  # 'imessage_applescript', 'twilio_sms', etc.
    enabled = Column(Boolean, default=False)
    last_error = Column(Text, nullable=True)  # Last error message if any
    last_connected_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class FileModel(Base):
    """Persistent file storage for uploads, generated artifacts, and processed files."""
    __tablename__ = "files"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    filename = Column(String(255), nullable=False)
    stored_path = Column(String(512), nullable=False)  # Relative to FILE_STORAGE_ROOT
    mime_type = Column(String(127), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    category = Column(String(50), default="general")  # upload, generated, artifact, processed, general
    description = Column(Text, nullable=True)
    tags = Column(String, nullable=True)  # Comma-separated
    source = Column(String(50), default="user")  # user, edward, sandbox
    source_conversation_id = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    last_accessed = Column(DateTime, server_default=func.now())
    access_count = Column(Integer, default=0)

    __table_args__ = (
        Index('ix_files_category', 'category'),
        Index('ix_files_source', 'source'),
        Index('ix_files_created_at', 'created_at'),
    )


class WidgetStateModel(Base):
    """Single-row table storing current content for the owner's iPhone widget (the native app's)."""
    __tablename__ = "widget_state"

    id = Column(String, primary_key=True, default="default")
    title = Column(String, default="Edward")
    subtitle = Column(String, nullable=True)
    theme = Column(Text, nullable=True)  # JSON: {backgroundColor, textColor, secondaryTextColor, accentColor}
    sections = Column(Text, nullable=True)  # JSON array of section objects
    script = Column(Text, nullable=True)  # Scriptable JS (retired ): never served; writes clear it
    # Picture mode (2026-10-24): Edward's HTML scene, rendered once to a PNG at
    # the widget's size; the phone shows it edge to edge under any sections.
    picture_html = Column(Text, nullable=True)
    picture_png = Column(LargeBinary, nullable=True)
    picture_note = Column(String, nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    updated_by = Column(String, default="system")  # "edward" or "system"


class WidgetCardModel(Base):
    """One card Edward drew on the owner's widget — his memory of the surface
    (2026-11-09). ``widget_state`` is one row that the next card overwrites,
    so he could not tell that he had drawn the same riddle three times in two
    weeks. A row per card: his own word for its kind, a few words to remember
    it by, his note, the spark he took up, and for a riddle the answer he kept
    off the card (``answered_at`` is when the reveal went up). Never the
    picture itself. Bounded to the newest ``widget_cards.KEEP_CARDS`` by the
    write that adds one (``services/widget_card_store.py``); the pulse reads
    it into its trigger, never into ``signal_parts``. A new table only
    (create_all makes it and its index); no ALTERs. Naive UTC timestamps
    stamped from Python. Undo = ``DROP TABLE widget_cards``."""
    __tablename__ = "widget_cards"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, nullable=False, index=True, default=lambda: _utcnow_naive(),
                        server_default=func.now())
    kind = Column(String(32), nullable=False, default="other")
    title = Column(String(80), nullable=True)
    note = Column(String(300), nullable=True)
    spark = Column(String(160), nullable=True)
    answer = Column(String(200), nullable=True)
    answered_at = Column(DateTime, nullable=True)
    # pulse | chat | … (the turn's source), or backfill (read from the ledger)
    source = Column(String(32), nullable=False, default="pulse")
    # Where the card came from (2026-12-20), JSON: what he said it
    # drew on, the memory ids that exist, the turn, the pulse's trigger,
    # what the turn looked at. Server-side only: never on GET /api/widget.
    provenance = Column(Text, nullable=True)


class WidgetTokenModel(Base):
    """API tokens for the iPhone widget's access."""
    __tablename__ = "widget_tokens"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    token = Column(String(64), unique=True, nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now())
    last_used_at = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)


class PushSubscriptionModel(Base):
    """Where a push can land: a Web Push subscription, or — ``kind="ios-native"``
    (Edward for iPhone, 2026-11-09) — an APNs device, whose device token is
    in ``endpoint`` and whose two key columns are empty strings (they are
    NOT NULL on the live table; nothing reads them for a native row)."""
    __tablename__ = "push_subscriptions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    endpoint = Column(String, unique=True, nullable=False)  # Push service URL, or the APNs device token
    p256dh_key = Column(String, nullable=False)  # Client public key ("" for ios-native)
    auth_key = Column(String, nullable=False)  # Shared auth secret ("" for ios-native)
    user_agent = Column(String, nullable=True)
    # Session E (2026-09-02): device identity so a push can be *targeted*.
    device_id = Column(String(120), nullable=True)
    device_name = Column(String(120), nullable=True)
    kind = Column(String(20), nullable=True)
    last_seen_at = Column(DateTime, nullable=True)  # For debugging
    created_at = Column(DateTime, server_default=func.now())
    last_used_at = Column(DateTime, server_default=func.now())
    failed_count = Column(Integer, default=0)  # Track failed deliveries
    is_active = Column(Boolean, default=True)  # Soft disable on repeated failures
    # The owner's say over one device (2026-11-09, push_targeting.plan_delivery):
    # NULL = the rule decides (the phone's PWA stands by while the native app
    # can ring), TRUE = never ring this one, FALSE = always ring it. Separate
    # from is_active, which is the transport saying the row is dead.
    muted = Column(Boolean, nullable=True)
    # ios-native only: the app's bundle id (the APNs topic) and which APNs
    # the token belongs to ("production" | "sandbox" — a development build's
    # token is refused by the production host).
    apns_topic = Column(String(120), nullable=True)
    apns_env = Column(String(12), nullable=True)
    # ios-native only (Live Activities, 2026-11-09): the ActivityKit
    # push-to-start token — what lets Edward start a Live Activity on this
    # phone while the app is closed (services/live_activity.py). One per
    # device, gone with the row; NULL = this phone cannot be started on.
    live_start_token = Column(String(200), nullable=True)
    live_start_token_at = Column(DateTime, nullable=True)


class LiveActivityTokenModel(Base):
    """One Live Activity's update token on one phone (2026-11-09,
    services/live_activity.py). ActivityKit hands the app a token per
    running activity, changes it when it likes, and the app sends each one
    here; an update or an end is pushed to it. A table, not columns on
    ``push_subscriptions``: a phone holds several at once and each lives for
    hours, not for the life of the device. Rows are found by ``device_id``
    and only ever used through a live ``ios-native`` row with that id, so a
    signed-out phone's leftovers are inert; they are swept after a day.
    A new table only (create_all makes it and its indexes); no ALTERs."""
    __tablename__ = "live_activity_tokens"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    activity_id = Column(String(120), nullable=False, index=True)
    device_id = Column(String(120), nullable=False, index=True)
    token = Column(String(200), nullable=False)
    # Naive UTC from Python (the column convention); the lambdas because
    # ``_utcnow_naive`` is defined further down this file.
    created_at = Column(DateTime, nullable=False, default=lambda: _utcnow_naive(), server_default=func.now())
    updated_at = Column(DateTime, nullable=False, default=lambda: _utcnow_naive(), server_default=func.now())


class MessageReactionModel(Base):
    """An emoji the owner or Edward put on a message of a chat (2026-12-30,
    ``services/reactions.py``). ``message_id`` is the checkpoint's id for it;
    ``said`` its first words, kept for when the thread is trimmed. A new table
    only (create_all makes it and its indexes); no ALTERs."""
    __tablename__ = "message_reactions"

    conversation_id = Column(String, primary_key=True)
    message_id = Column(String, primary_key=True)
    by = Column(String(16), primary_key=True)       # owner | edward
    emoji = Column(String(32), primary_key=True)
    role = Column(String(16), nullable=False, default="assistant")  # whose message: assistant | user
    said = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=lambda: _utcnow_naive(), index=True)


class PushLogModel(Base):
    """The push ledger (2026-09-12): one row per notification sent to the
    owner's phone, whichever code path sent it, opened when they tap it or open the
    conversation it pointed at. See services/push_ledger.py."""
    __tablename__ = "push_log"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    sent_at = Column(DateTime, server_default=func.now(), index=True)
    source = Column(String(40), nullable=False, default="unknown")
    title = Column(String(200), nullable=False, default="")
    body = Column(Text, nullable=False, default="")
    url = Column(String, nullable=True)
    tag = Column(String(120), nullable=True)
    conversation_id = Column(String, nullable=True, index=True)
    delivery_id = Column(String, nullable=True, index=True)
    sent = Column(Integer, default=0)
    failed = Column(Integer, default=0)
    held_reason = Column(String(40), nullable=True)
    opened_at = Column(DateTime, nullable=True)
    open_source = Column(String(20), nullable=True)
    # "Snooze 1h" on the notification: re-sent once when snoozed_until passes.
    snoozed_until = Column(DateTime, nullable=True, index=True)
    resent_at = Column(DateTime, nullable=True)
    # Which wire it went out on (2026-11-09): "web", "apns" or "web+apns" —
    # the transports that were asked. NULL on rows from before, on a held
    # push, and on a text to the owner (owner_channel).
    transport = Column(String(20), nullable=True)
    # The pursuit an update is about (``tell_owner(pursuit=…)``): a Reply
    # to it lands on that task.
    pursuit_id = Column(String, nullable=True)
    # The question card it announced (2026-12-21): a Reply of "2" is its answer.
    note_id = Column(String, nullable=True)


class EdwardNoteModel(Base):
    """Edward's notes (2026-09-12): what the templated services have to say,
    as inputs for Today and the wake-up ticks rather than phone pushes.
    See services/notes_service.py."""
    __tablename__ = "edward_notes"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    kind = Column(String(40), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="")
    body = Column(Text, nullable=False, default="")
    url = Column(String, nullable=True)
    needs_you = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now(), index=True)
    expires_at = Column(DateTime, nullable=True)
    # The owner pressed "Done" on it (2026-10-11): a dismissal, not an expiry —
    # the noticing ladder reads it (services/noticing_service.py).
    dismissed_at = Column(DateTime, nullable=True)
    # It resolved itself (2026-12-19): off Today because the owner answered
    # (``answered``: their turn in the thread it opened, or their own message in
    # the chat it was about) or Edward said it is settled (``edward``,
    # ``tell_owner(resolve=…)``). Never the owner's "Done" — that is dismissed_at.
    resolved_at = Column(DateTime, nullable=True)
    resolved_reason = Column(String(16), nullable=True)
    # How it was settled, in Edward's words (2026-12-20):
    # ``tell_owner(resolve=<id>, message=<outcome>)``; null for ``answered``.
    resolution = Column(String(300), nullable=True)
    # The pursuit an update is about (``tell_owner(pursuit=…)``).
    pursuit_id = Column(String, nullable=True)
    # The note asks the owner something (2026-12-21; ``services/question_card.py``):
    # {choices, pick, why, thread} and, once they answered, {answer}. NULL = it
    # asks nothing.
    ask_json = Column(Text, nullable=True)


def _utcnow_naive():
    """Naive UTC, the column convention (every timestamp stamped from Python)."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(tzinfo=None)


class NoticingModel(Base):
    """One private noticing (2026-10-11): something in the owner's messages
    that could matter to them, a code-made security or care item, and what the
    pure gate decided about it. See services/noticing_service.py and
    services/speak_gate.py. Naive UTC timestamps stamped from Python; the
    ``claim`` never reaches a glanceable surface. Pruned at 30 days."""
    __tablename__ = "noticings"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, nullable=False, default=lambda: _utcnow_naive(), server_default=func.now())
    updated_at = Column(DateTime, nullable=True)
    origin = Column(String(16), nullable=False, default="noticer")      # noticer | care | code | sweep
    pass_id = Column(String(36), nullable=True)
    kind = Column(String(24), nullable=False)       # deadline|conflict|unanswered|security|household|follow_through|misstatement|answerable|prep
    category = Column(String(24), nullable=True)
    claim = Column(Text, nullable=False)
    sensitive = Column(Boolean, nullable=False, default=False)
    sources_json = Column(Text, nullable=False, default="[]")
    chat_identifier = Column(String(255), nullable=True)
    who_json = Column(Text, nullable=True)
    dedupe_key = Column(String(160), nullable=True)
    closes_at = Column(DateTime, nullable=True)
    suggested = Column(String(16), nullable=True)
    status = Column(String(16), nullable=False, default="open")  # open|held|shadow|silent|spoken|dropped|failed|expired
    due_at = Column(DateTime, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    decision = Column(String(16), nullable=True)
    decision_reason = Column(Text, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    floor_push = Column(Boolean, nullable=False, default=False)
    surfaced_at = Column(DateTime, nullable=True)
    channel = Column(String(16), nullable=True)
    push_log_id = Column(String(36), nullable=True)
    note_id = Column(String(36), nullable=True)
    thought_id = Column(String(36), nullable=True)
    ledger_id = Column(Integer, nullable=True)
    outcome = Column(String(16), nullable=True)     # opened|acted|seen|dismissed|ignored
    outcome_at = Column(DateTime, nullable=True)
    # The ``mem:<id>`` rows a misstatement or an answerable question rests on
    # (2026-10-31), kept apart from ``sources_json`` (messages only).
    knowledge_json = Column(Text, nullable=True)
    # (2026-12-20): the chime-in decision, made once per state of the
    # chat (``reply_state``: its newest inbound line's id, or ``none``); a
    # re-gate of the same noticing in the same state never drafts again, and
    # ``sending``/``sent``/``shadow`` close it for good
    # (``proactive_reply_service.consider``).
    reply_state = Column(String(64), nullable=True)
    reply_outcome = Column(String(16), nullable=True)
    reply_considered_at = Column(DateTime, nullable=True)


class PersistentDatabaseModel(Base):
    """Persistent SQL databases that survive across conversations."""
    __tablename__ = "persistent_databases"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(50), unique=True, nullable=False)  # User-friendly name, e.g., "biscuit_tracking"
    schema_name = Column(String(64), unique=True, nullable=False)  # PostgreSQL schema, e.g., "edward_db_biscuit_tracking"
    description = Column(Text, nullable=True)  # Optional description of the database purpose
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    last_accessed = Column(DateTime, server_default=func.now())
    row_count = Column(Integer, default=0)  # Approximate row count across all tables
    user_id = Column(String, nullable=True)  # Future multi-tenant support


class CustomMCPServerModel(Base):
    """Custom MCP servers added by Edward at runtime."""
    __tablename__ = "custom_mcp_servers"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(100), nullable=False, unique=True)
    description = Column(Text, nullable=True)
    package_name = Column(String(255), nullable=False)
    runtime = Column(String(10), nullable=False)  # "npx" or "uvx"
    args = Column(Text, nullable=True)  # JSON array of extra args
    env_vars = Column(Text, nullable=True)  # JSON object of env vars
    tool_prefix = Column(String(50), nullable=False)
    enabled = Column(Boolean, default=True)
    tool_names = Column(Text, nullable=True)  # JSON array of tool names
    source_url = Column(Text, nullable=True)
    added_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class HeartbeatEventModel(Base):
    """Events ingested by the heartbeat system from iMessage and other sources."""
    __tablename__ = "heartbeat_events"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    source = Column(String(50), nullable=False)       # "imessage"
    event_type = Column(String(50), nullable=False)    # "message_received", "message_sent"
    sender = Column(String(255), nullable=True)
    contact_name = Column(String(255), nullable=True)
    person_key = Column(String(160), nullable=True)
    display_label = Column(String(255), nullable=True)
    identity_provenance = Column(String(80), nullable=True)
    chat_identifier = Column(String(255), nullable=True)
    chat_name = Column(String(255), nullable=True)
    summary = Column(Text, nullable=True)
    raw_data = Column(Text, nullable=True)
    source_id = Column(String(255), nullable=True, unique=True)
    is_from_user = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())
    triage_status = Column(String(20), default="pending")
    # Failed classify/respond attempts — drives retry-then-degrade instead of
    # silently dropping events (2026-07-07 heartbeat work).
    triage_attempts = Column(Integer, default=0)
    triage_cycle_id = Column(String, nullable=True)
    briefed = Column(Boolean, default=False)
    # D1+B — LLM-initiated push dispatcher. ``notified_at`` is NULL until
    # the dispatcher covers the event (either via a direct push or a
    # multi-event digest). ``notification_batch_id`` links events that
    # were grouped into the same digest.
    notified_at = Column(DateTime, nullable=True)
    notification_batch_id = Column(String, nullable=True)
    # D3 — was-this-useful feedback. ``user_acted_on_it`` records whether
    # the user actually engaged with the pushed conversation (e.g. replied)
    # so the dispatcher can soften cadence for senders the user ignores.
    user_acted_on_it = Column(Boolean, default=False)
    user_acted_at = Column(DateTime, nullable=True)
    # Settle-before-act (2026-09-02, services/heartbeat/act_queue.py).
    inbound_at = Column(DateTime, nullable=True)          # Apple message timestamp, UTC
    watch_until = Column(DateTime, nullable=True)         # end of the settle window
    acted_at = Column(DateTime, nullable=True)            # when Layer 3 finished
    handled_by_owner_at = Column(DateTime, nullable=True) # the owner replied first; no turn taken
    # --- mind wake attempts (2026-09-24) ---
    # Wakes that were served this escalation and then failed or timed out
    # (mind_service._note_failed_attempt). At three the mind gives up on it:
    # notified_at is stamped with batch "mind:gave-up" so it stops being
    # re-served to every wake; Today still lists it.
    mind_attempts = Column(Integer, nullable=True)


class InterruptDeliveryModel(Base):
    """One row per interrupt delivery attempt ladder (services/interrupt_service.py)."""
    __tablename__ = "interrupt_deliveries"

    id = Column(String, primary_key=True)
    interrupt_id = Column(String, nullable=False)
    conversation_id = Column(String, nullable=True)
    event_ids = Column(Text, nullable=True)
    title = Column(String(255), nullable=True)
    urgency = Column(String(10), nullable=True)
    plan = Column(Text, nullable=True)
    step_index = Column(Integer, default=0)
    surface = Column(String(20), nullable=True)
    target = Column(String(120), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    acked_at = Column(DateTime, nullable=True)
    ack_source = Column(String(20), nullable=True)
    outcome = Column(String(20), default="pending")
    created_at = Column(DateTime, server_default=func.now())


class ScreenStateModel(Base):
    """Edward's screen on the host Mac: his scene (the stage, 2026-09-28), the
    lines he said there, the owner's hold, and what is on top (services/screen_service.py).
    The ``layout*`` columns are the old 6×4 tile layout, read only to convert it."""
    __tablename__ = "screen_state"

    id = Column(String, primary_key=True, default="mini")
    scene = Column(Text, nullable=True)             # JSON {pieces, me}, NULL = the stock scene (or a legacy layout)
    scene_why = Column(String(300), nullable=True)
    scene_updated_at = Column(DateTime, nullable=True)
    scene_updated_by = Column(String(40), nullable=True)
    asked_at = Column(DateTime, nullable=True)      # the owner's ask holds the screen until asked_until
    asked_until = Column(DateTime, nullable=True)
    lines = Column(Text, nullable=True)             # JSON list: the last few lines he said on screen
    layout = Column(Text, nullable=True)            # legacy: JSON list of tiles
    layout_note = Column(String(300), nullable=True)
    layout_updated_at = Column(DateTime, nullable=True)
    layout_updated_by = Column(String(40), nullable=True)
    show = Column(Text, nullable=True)              # JSON show content, NULL = nothing on top
    show_dismissed_at = Column(DateTime, nullable=True)
    show_dismissed_by = Column(String(40), nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class HubCanvasModel(Base):
    """What the pet-station screen is showing right now (services/hub_canvas_service.py)."""
    __tablename__ = "hub_canvas"

    id = Column(String, primary_key=True, default="default")
    content = Column(Text, nullable=True)          # JSON CanvasContent, NULL = nothing
    dismissed_at = Column(DateTime, nullable=True)
    dismissed_by = Column(String(40), nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class PresenceBeaconModel(Base):
    """The device record: one row per surface — what it is, whose, when last
    seen (its beacon, services/presence_logic.py) and where, if it shares that
    or stands somewhere (services/device_service.py)."""
    __tablename__ = "presence_beacons"

    device_id = Column(String(120), primary_key=True)
    device_name = Column(String(120), nullable=True)
    kind = Column(String(20), nullable=False)
    state = Column(String(20), nullable=False)
    idle_seconds = Column(Integer, default=0)
    app = Column(String(200), nullable=True)
    capabilities = Column(Text, nullable=True)
    last_seen_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    # The owner's name for the device ("Work MacBook Pro"); wins over device_name (2026-10-26)
    alias = Column(String(120), nullable=True)
    # 2026-12-29, services/device_service.py. owner | house; NULL = by its kind
    owner = Column(String(20), nullable=True)
    account = Column(String(80), nullable=True)              # who is signed in on that computer (its last beacon)
    set_place = Column(String(300), nullable=True)           # where a screen that doesn't move stands
    sharing = Column(String(10), nullable=True)              # on | paused | off (NULL)
    paused_until = Column(DateTime, nullable=True)           # NULL while paused = until resumed
    sharing_changed_at = Column(DateTime, nullable=True)
    apns_token = Column(String(200), nullable=True)          # for a silent "where are you now", nothing else
    apns_topic = Column(String(120), nullable=True)
    apns_env = Column(String(20), nullable=True)
    lat = Column(Float, nullable=True)                       # the latest fix only
    lon = Column(Float, nullable=True)
    accuracy_m = Column(Float, nullable=True)
    place = Column(String(300), nullable=True)               # named on the device
    fix_at = Column(DateTime, nullable=True)
    received_at = Column(DateTime, nullable=True)


class ContactIdentityAliasModel(Base):
    """Stable mapping from raw inbound identifiers to canonical people."""
    __tablename__ = "contact_identity_aliases"

    alias_key = Column(String(160), primary_key=True)
    alias_type = Column(String(40), nullable=False)
    raw_identifier = Column(String(255), nullable=False)
    person_key = Column(String(160), nullable=False, index=True)
    display_label = Column(String(255), nullable=False)
    display_name_key = Column(String(160), nullable=True, index=True)
    provenance = Column(String(80), nullable=False)
    source = Column(String(50), nullable=True)
    chat_identifier = Column(String(255), nullable=True, index=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class HeartbeatFeedbackModel(Base):
    """What the owner said of a heartbeat decision while they were asked to grade
    them. Nothing asks since 2026-12-21, or reads it; the rows stay."""
    __tablename__ = "heartbeat_feedback"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    event_id = Column(String, nullable=False, index=True)
    verdict = Column(String(40), nullable=False)
    triage_status = Column(String(20), nullable=True)
    contact_key = Column(String(255), nullable=True, index=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class ImessageOutgoingSendModel(Base):
    """Ledger of messages Edward sent via AppleScript.

    Used by the heartbeat listener to distinguish Edward's own iCloud-echoed
    replies (is_from_me=True) from `@edward` mentions the user typed on
    another device (also is_from_me=True when signed into the same Apple ID).

    The text is truncated to 200 chars and SHA-256 hashed to keep the index
    compact.

    The pings work (2026-10-11) added the read-back columns: the chat.db row
    each send became (``message_rowid``/``message_guid``), the normalised
    text hash the listener's echo check compares (``text_norm_hash``), the
    route that worked, the ping it answered and the turn that sent it.
    ``ok`` is load-bearing: the echo index (``services/imessage_sent.py``)
    and the dedupes trust only ok rows. ``sent_at`` and ``confirmed_at``
    are timestamptz, so bind **aware UTC** only (a naive cutoff missed a
    row stamped now on this Central-time Mac). ``services.pings.schema.ALTERS``
    adds the same columns to an existing table. Retention: 90 days, by the
    ping sweeper's daily prune (the 10-minute prune this docstring used to
    promise was never written).
    """
    __tablename__ = "imessage_outgoing_sends"

    id = Column(Integer, primary_key=True, autoincrement=True)
    chat_identifier = Column(String(255), nullable=True)
    text_hash = Column(String(64), nullable=False)
    sent_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    chat_guid = Column(String(255), nullable=True)
    route = Column(String(40), nullable=True)
    ok = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    error = Column(Text, nullable=True)
    message_rowid = Column(BigInteger, nullable=True)
    message_guid = Column(String(80), nullable=True)
    text_norm_hash = Column(String(64), nullable=True)
    text_len = Column(Integer, nullable=True)
    ping_id = Column(Integer, nullable=True)
    purpose = Column(String(20), nullable=True)
    turn_source = Column(String(30), nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("idx_imessage_outgoing_sends_hash_time", "text_hash", "sent_at"),
    )


class IMessageChatConversationModel(Base):
    """Persistent mapping from an iMessage chat (1:1 or group) to a single
    Edward conversation_id.

    Replaces the per-trigger UUID generation that used to fragment every
    new mention or post-window-expiry message into its own orphan
    conversation. With this table, every iMessage in the same chat routes
    to the same LangGraph thread across days, restarts, and listening
    windows — so Edward's checkpoint actually carries his prior replies
    in that chat.
    """
    __tablename__ = "imessage_chat_conversations"

    chat_identifier = Column(String(255), primary_key=True)
    conversation_id = Column(String, nullable=False)  # → conversations.id
    chat_name = Column(String, nullable=True)
    is_group = Column(Boolean, default=False)
    last_active = Column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
    created_at = Column(DateTime, server_default=func.now())


class HeartbeatConfigModel(Base):
    """Configuration for the heartbeat system."""
    __tablename__ = "heartbeat_config"

    id = Column(String, primary_key=True, default="default")
    enabled = Column(Boolean, default=True)
    triage_interval_seconds = Column(Integer, default=900)
    digest_token_cap = Column(Integer, default=800)
    dismiss_reply_review_enabled = Column(Boolean, default=True)
    dismiss_reply_review_window_days = Column(Integer, default=30)
    dismiss_reply_review_min_count = Column(Integer, default=2)
    dismiss_reply_review_reply_window_hours = Column(Integer, default=2)
    active_chat_question_override_window_hours = Column(Integer, default=72)
    reply_affinity_enabled = Column(Boolean, default=True)
    reply_affinity_history_messages = Column(Integer, default=30)
    reply_affinity_min_history_messages = Column(Integer, default=8)
    reply_affinity_min_reply_count = Column(Integer, default=3)
    reply_affinity_reply_rate_threshold = Column(Float, default=0.35)
    reply_affinity_reply_window_hours = Column(Integer, default=72)
    reply_affinity_false_dismissal_count_threshold = Column(Integer, default=1)
    contact_reply_prior_enabled = Column(Boolean, default=True)
    contact_reply_prior_window_days = Column(Integer, default=30)
    contact_reply_prior_min_count = Column(Integer, default=2)
    contact_reply_prior_max_boost = Column(Float, default=0.16)
    reply_propensity_window_size = Column(Integer, default=20)
    reply_propensity_smoothing_constant = Column(Float, default=4.0)
    reply_propensity_cutoff = Column(Float, default=0.65)
    reply_propensity_max_boost = Column(Float, default=0.15)
    reply_after_dismiss_enabled = Column(Boolean, default=True)
    reply_after_dismiss_window_hours = Column(Integer, default=24)
    reply_after_dismiss_half_life_hours = Column(Integer, default=168)
    reply_after_dismiss_activation = Column(Float, default=3.0)
    reply_after_dismiss_max_boost = Column(Float, default=0.15)
    reply_after_dismiss_audit_window_days = Column(Integer, default=30)
    reply_after_dismiss_audit_min_dismissals = Column(Integer, default=2)
    reply_after_dismiss_audit_rate_threshold = Column(Float, default=0.4)
    reply_after_dismiss_audit_min_replies = Column(Integer, default=2)
    reply_after_dismiss_audit_max_boost = Column(Float, default=0.15)
    contact_priority_adjustment_enabled = Column(Boolean, default=True)
    contact_priority_adjustment_window_days = Column(Integer, default=30)
    contact_priority_adjustment_lookback_limit = Column(Integer, default=20)
    contact_priority_adjustment_min_dismissed = Column(Integer, default=4)
    contact_priority_adjustment_min_replied = Column(Integer, default=2)
    contact_priority_adjustment_rate_threshold = Column(Float, default=0.6)
    contact_priority_adjustment_smoothing_constant = Column(Float, default=4.0)
    contact_priority_adjustment_max_boost = Column(Float, default=0.18)
    contact_triage_bias_window_days = Column(Integer, default=30)
    contact_triage_bias_min_dismissed = Column(Integer, default=3)
    contact_triage_bias_min_mismatches = Column(Integer, default=3)
    contact_triage_bias_rate_threshold = Column(Float, default=0.67)
    contact_triage_bias_max_boost = Column(Float, default=0.18)
    chat_audit_mismatch_override_enabled = Column(Boolean, default=True)
    chat_audit_mismatch_override_window_days = Column(Integer, default=30)
    chat_audit_mismatch_override_min_count = Column(Integer, default=2)
    chat_audit_mismatch_override_max_boost = Column(Float, default=0.2)
    stable_contact_dismiss_mismatch_override_enabled = Column(Boolean, default=True)
    stable_contact_dismiss_mismatch_override_window_days = Column(Integer, default=30)
    stable_contact_dismiss_mismatch_override_min_count = Column(Integer, default=2)
    stable_contact_dismiss_mismatch_override_max_boost = Column(Float, default=0.2)
    false_dismiss_contact_override_enabled = Column(Boolean, default=True)
    false_dismiss_contact_override_threshold = Column(Integer, default=3)
    false_dismiss_contact_override_lookback_days = Column(Integer, default=30)
    contact_level_triage_override_enabled = Column(Boolean, default=True)
    contact_level_triage_override_window_days = Column(Integer, default=30)
    contact_level_triage_override_min_mismatches = Column(Integer, default=3)
    contact_level_triage_override_max_adjustment = Column(Float, default=0.12)
    contact_triage_mismatch_adjustment_enabled = Column(Boolean, default=True)
    contact_triage_mismatch_adjustment_window_days = Column(Integer, default=30)
    contact_triage_mismatch_adjustment_min_count = Column(Integer, default=3)
    contact_triage_mismatch_adjustment_score_penalty = Column(Float, default=0.2)
    contact_triage_mismatch_adjustment_max_boost = Column(Float, default=0.2)
    contact_engagement_boost_window_days = Column(Integer, default=30)
    contact_engagement_boost_min_dismissals = Column(Integer, default=3)
    contact_engagement_boost_min_replies = Column(Integer, default=2)
    contact_engagement_boost_rate_threshold = Column(Float, default=0.5)
    contact_engagement_boost_max_boost = Column(Float, default=0.2)
    allowed_senders = Column(Text, nullable=True)  # JSON array of {"identifier": "...", "label": "..."}
    # Per-track configuration
    # Settle-before-act (2026-09-02). layer3_async_enabled is the rollout
    # flag: off = legacy inline Layer 3; on = hold ordinary ACT/ESCALATE
    # through a settle window and re-check chat.db for the owner's reply first.
    layer3_async_enabled = Column(Boolean, default=False)
    # Mind rebuild Phase 6a (2026-09-18): when on, a triage cycle applies
    # identity filters only and hands the rest to the mind as a wake. On by
    # default: the legacy triage layers are dormant.
    mind_enabled = Column(Boolean, default=True)
    settle_window_seconds = Column(Integer, default=240)
    settle_window_present_seconds = Column(Integer, default=480)
    # Reading every iMessage on this Mac is opt-in (needs Full Disk Access
    # for chat.db): off until the owner turns Listening on.
    imessage_enabled = Column(Boolean, default=False)
    imessage_poll_seconds = Column(Integer, default=3)
    calendar_enabled = Column(Boolean, default=False)
    calendar_poll_seconds = Column(Integer, default=300)
    calendar_lookahead_minutes = Column(Integer, default=30)
    email_enabled = Column(Boolean, default=False)
    email_poll_seconds = Column(Integer, default=300)
    email_last_rowid = Column(Integer, nullable=True)
    imessage_last_rowid = Column(Integer, nullable=True)
    imessage_thread_limit_direct = Column(Integer, default=30)
    imessage_thread_limit_group = Column(Integer, default=75)
    gmail_enabled = Column(Boolean, default=False)
    gmail_poll_seconds = Column(Integer, default=120)
    # Direct-channel triggering (2026-07-07): JSON list of the owner's own handles —
    # a 1:1 chat with one of these is the self-chat command channel; messages
    # there fast-track like @edward mentions.
    imessage_owner_handles = Column(Text, nullable=True)
    # Fire a debounced immediate triage cycle on any inbound 1:1 message
    # instead of waiting for the scheduled interval.
    imessage_event_triggered_triage = Column(Boolean, default=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ChatStanddownModel(Base):
    """Binding per-chat stand-down: someone in the chat told Edward to stay
    out (2026-07-09 incident — a promise to stay out must survive the next
    triage turn). Recorded by Edward via the stand_down tool; enforced by
    triage (messaging tools stripped for the chat); released by a fresh
    @edward mention or expiry."""
    __tablename__ = "chat_standdowns"

    chat_identifier = Column(String(255), primary_key=True)
    requested_by = Column(String(255), nullable=True)
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    released_at = Column(DateTime(timezone=True), nullable=True)


class MemoryEnrichmentModel(Base):
    """Reflection thread output — memories found via multi-query search after each turn."""
    __tablename__ = "memory_enrichments"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id = Column(String, nullable=False, index=True)
    memory_id = Column(String, nullable=False)
    memory_content = Column(Text, nullable=False)
    memory_type = Column(String, nullable=False)
    importance = Column(Float, default=0.5)
    temporal_nature = Column(String, default="timeless")
    query_source = Column(String, nullable=True)
    score = Column(Float, default=0.0)
    consumed = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())


class SelfObservationModel(Base):
    """Structured observations Edward makes about Edward (Track F1).

    Populated by ``@observed_tool``, heartbeat follow-ups, reflection
    miss-detection, etc. Collapsed by ``signature`` so a repeated
    failure becomes one row with an incrementing ``occurrences``.
    Surfaced in the journal, the wakeup signal pack and the Dreaming panel.
    """
    __tablename__ = "self_observations"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    kind = Column(String, nullable=False, index=True)  # tool_failure, push_ignored, retrieval_miss, ...
    source = Column(String, nullable=False, index=True)
    severity = Column(Float, default=0.3)
    confidence = Column(Float, default=0.7)
    description = Column(Text, nullable=False)
    evidence_json = Column(Text, nullable=True)
    signature = Column(String, nullable=False, unique=True, index=True)
    occurrences = Column(Integer, default=1)
    status = Column(String, default="open")  # open, superseded, acted_on, ignored
    created_at = Column(DateTime, server_default=func.now())
    last_seen_at = Column(DateTime, server_default=func.now())


class SelfObservationHitModel(Base):
    """One row per ``record_observation`` call.

    ``self_observations`` collapses repeats into one row with a counter,
    which loses *when*. Hits keep the time series so a health check can
    tell whether a pattern stopped after a fix. Pruned after
    ``turn_ledger.RETENTION_DAYS``; evidence is capped at 500 chars.
    """
    __tablename__ = "self_observation_hits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    observation_id = Column(String, nullable=False, index=True)
    seen_at = Column(DateTime, nullable=False, index=True)
    evidence_json = Column(Text, nullable=True)


class TurnLogModel(Base):
    """One row per LLM turn from every entry point (chat, voice,
    heartbeat, scheduler, workers, pulse …) — the turn ledger.

    Lean on purpose: no message or response text, tools as a compact
    JSON list, pruned after ``turn_ledger.RETENTION_DAYS``. This is what
    a health check reads to judge how Edward thinks.
    """
    __tablename__ = "turn_log"

    id = Column(String, primary_key=True)
    conversation_id = Column(String, nullable=True, index=True)
    source = Column(String(40), nullable=False, index=True)
    model = Column(String, nullable=True)
    provider = Column(String(20), nullable=True)
    fast_context = Column(Boolean, default=False, nullable=False, server_default="false")
    is_worker = Column(Boolean, default=False, nullable=False, server_default="false")
    started_at = Column(DateTime, nullable=False, index=True)
    ended_at = Column(DateTime, nullable=True)
    ttft_ms = Column(Integer, nullable=True)
    total_ms = Column(Integer, nullable=True)
    iterations = Column(Integer, default=0, nullable=False, server_default="0")
    tool_calls = Column(Integer, default=0, nullable=False, server_default="0")
    tool_failures = Column(Integer, default=0, nullable=False, server_default="0")
    tools_json = Column(Text, nullable=True)
    memories_retrieved = Column(Integer, default=0, nullable=False, server_default="0")
    memories_used = Column(Integer, default=0, nullable=False, server_default="0")
    memories_extracted = Column(Integer, nullable=True)
    message_chars = Column(Integer, default=0, nullable=False, server_default="0")
    response_chars = Column(Integer, default=0, nullable=False, server_default="0")
    repeat_of_previous = Column(Boolean, default=False, nullable=False, server_default="false")
    abandoned_previous = Column(Boolean, default=False, nullable=False, server_default="false")
    outcome = Column(String(20), default="running", nullable=False, index=True)
    error_class = Column(String(160), nullable=True)
    # taint and approvals (2026-09-24): the turn read third-party text (by
    # construction or through a tool) — ``taint_service``. ALTERs in init_db.
    tainted = Column(Boolean, default=False, nullable=False, server_default="false")
    taint_reason = Column(String(80), nullable=True)


class LedgerEventModel(Base):
    """Narrow event ledger for a health check: pulse decisions, rate-gate
    deferrals, scheduled-event outcomes, browser-hand failures, voice
    session summaries. See ``services/event_ledger.py``. Pruned with the
    turn ledger (30 days); detail capped at 600 chars."""
    __tablename__ = "ledger_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    kind = Column(String(30), nullable=False, index=True)
    source = Column(String(60), nullable=False)
    outcome = Column(String(20), nullable=False)
    reason = Column(String(300), nullable=True)
    ref_id = Column(String(80), nullable=True)
    detail_json = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False, index=True)


class OwnRuleVersionModel(Base):
    """Every version of the words Edward runs on (2026-12-29,
    ``services/own_rules.py``), never pruned. ``content`` NULL: back to the
    text in his code, or gone."""
    __tablename__ = "own_rule_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rule = Column(String(300), nullable=False, index=True)
    content = Column(Text, nullable=True)
    why = Column(Text, nullable=False)
    thread = Column(String(80), nullable=True)
    default_sha = Column(String(16), nullable=True)
    created_at = Column(DateTime, server_default=text("(now() at time zone 'utc')"), nullable=False)


class WakeRecordModel(Base):
    """What one wake thought, for its record in the flow (2026-12-26,
    ``services/flow_service.py``): the reasoning summaries, what it did in
    words, his whole closing note. One row per ``mind`` ledger row, pruned
    with it (30 days). Secrets are scrubbed before it is written."""
    __tablename__ = "wake_records"

    ledger_id = Column(Integer, primary_key=True, autoincrement=False)
    created_at = Column(DateTime, nullable=False, index=True)
    woke_for = Column(Text, nullable=True)
    thinking_json = Column(Text, nullable=False, default="[]")
    did_json = Column(Text, nullable=False, default="[]")
    closing = Column(Text, nullable=True)
    tools_json = Column(Text, nullable=False, default="[]")
    model = Column(String, nullable=True)
    seconds = Column(Integer, nullable=True)


class StoryModel(Base):
    """One thing the flow's records are about, named by Edward
    (2026-12-29, ``services/story_service.py``): "Cabin weekend", its icon,
    and where it stands. ``scope`` is whose list it is in (owner)."""
    __tablename__ = "stories"

    id = Column(String(36), primary_key=True, default=lambda: uuid.uuid4().hex[:12])
    scope = Column(String(16), nullable=False, default="owner", index=True)
    title = Column(String(80), nullable=False)
    icon = Column(String(24), nullable=False)
    hue = Column(Integer, nullable=False, default=0)
    line = Column(String(200), nullable=True)
    # "edward": he named it himself, so filing leaves the name and icon.
    set_by = Column(String(16), nullable=True)
    created_at = Column(DateTime, nullable=False)
    at = Column(DateTime, nullable=False, index=True)  # its newest record


class StoryRecordModel(Base):
    """Which story a record of the flow is in. ``ref`` is the flow's own name
    for it (``chat:<id>``, ``wake:<id>`` …)."""
    __tablename__ = "story_records"

    ref = Column(String(120), primary_key=True)
    story_id = Column(String(36), nullable=False, index=True)  # "" = in none, it stands on its own
    # The owner asked for something in it: a request, not only a chat.
    asks = Column(Boolean, nullable=False, default=False)
    stamp = Column(String(16), nullable=False)  # what it said when filed
    at = Column(DateTime, nullable=False)


class UserSignalModel(Base):
    """What the owner did in the apps (a Today need acted on, an action that
    failed, …). Small rows, allowlisted kinds, pruned with the turn
    ledger."""
    __tablename__ = "user_signals"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    kind = Column(String(40), nullable=False, index=True)
    conversation_id = Column(String, nullable=True)
    ref_id = Column(String, nullable=True)
    detail_json = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False, index=True)


# --- pursuits: a goal he works at over days (2026-11-08) ---
# A new table only (create_all makes it and its indexes); no ALTERs.

class PursuitModel(Base):
    """One thing Edward is working at over days, with a running log.

    A task that loops and takes a while (tracking a price, say).
    Everything before this was one turn long — a wake read its pack, acted and
    forgot, and ``wake_me`` could bring him back at a time but not back to a
    *thing*. The thing is this row: a goal, a cadence, a budget, and
    ``notes_json``, his own stamped log, which is what he reads to pick the
    work up where he left it.

    The sweep (``*/5``, no model) finds the rows whose ``next_check_at`` has
    passed and asks for one ``pursuit`` wake for all of them; it also closes
    in code the ones that are out of deadline, budget or checks, so an
    indefinite loop with indefinite tool usage cannot quietly spend a day's
    cap. Logic in ``services/pursuit_logic.py`` (pure), I/O in
    ``services/pursuit_service.py``, the tool in ``services/toolset/pursue.py``.

    Never deleted by the sweep: a finished or abandoned pursuit keeps its log,
    because what came of it is what he learns from (``services/outcomes.py``).
    Naive UTC timestamps stamped from Python."""
    __tablename__ = "pursuits"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, nullable=False, default=lambda: _utcnow_naive(), server_default=func.now())
    updated_at = Column(DateTime, nullable=True)
    # owner | edward — whose idea it was; the owner's are never closed by a wake.
    created_by = Column(String(16), nullable=False, default="owner")
    title = Column(String(120), nullable=False)
    goal = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="active", index=True)  # active|paused|done|given_up
    cadence_seconds = Column(Integer, nullable=False, default=6 * 3600)
    next_check_at = Column(DateTime, nullable=True, index=True)
    last_check_at = Column(DateTime, nullable=True)
    checks = Column(Integer, nullable=False, default=0)
    max_checks = Column(Integer, nullable=False, default=200)
    budget_usd = Column(Float, nullable=False, default=10.0)
    spent_usd = Column(Float, nullable=False, default=0.0)
    deadline = Column(DateTime, nullable=True)
    # His stamped log, newest last, bounded by pursuit_logic.append_note.
    notes_json = Column(Text, nullable=False, default="[]")
    result = Column(Text, nullable=True)
    closed_at = Column(DateTime, nullable=True)
    # The thread it was asked in, so a pursuit started in a ping can answer
    # there; None means it reports through tell_owner and Today.
    conversation_id = Column(String(64), nullable=True)
    # What the loop watches (2026-11-11, ``services/watch_logic.py``): people,
    # chats, mail senders, subjects, keywords — his own data. A stored event
    # that matches goes on the log and makes the loop due.
    watch_json = Column(Text, nullable=True)
    # How many pursuits the wake at ``last_check_at`` was handed (
    # 2026-12-19): the next look charges this pursuit that wake's
    # ``llm_calls`` cost divided by it (``pursuit_service._wake_cost``).
    look_share = Column(Integer, nullable=True)
    # Per chat, how the watch's matches have gone (2026-12-19,
    # ``watch_logic.churn_*``): after 3 wakes in a row that did nothing,
    # that chat's matches come together, one wake every 3 h.
    watch_churn_json = Column(Text, nullable=True)
    # A goal, not only a reply-watcher (2026-12-19, ``pursuit_logic``
    # ``clean_sources`` / ``upsert_counterparty``): where he looks (sites,
    # chats, inboxes), who he is dealing with ({name, channel, state, offer,
    # offer_usd, note, since, updated}; state contacted|replied|negotiating|
    # holding|dropped), the most the owner will pay and on what terms, and the
    # script jobs (scheduled event ids) it owns. NULL on older rows.
    sources_json = Column(Text, nullable=True)
    counterparties_json = Column(Text, nullable=True)
    ceiling_usd = Column(Float, nullable=True)
    terms = Column(Text, nullable=True)
    jobs_json = Column(Text, nullable=True)
    # What each owned script job last printed (2026-12-19,
    # ``pursuit_logic.record_job_run``): {job id: {label, runs, last_run,
    # exit, output, hash, changed_at}}. Only a change in it wakes him.
    job_runs_json = Column(Text, nullable=True)
    # Whose goal it is (2026-12-20): ``edward`` = something he wants
    # for himself (learn a thing, make something, a project of his), ``owner``
    # or NULL (older rows) = work for the owner. ``created_by`` is only whose idea
    # it was: he starts many of the owner's errands himself.
    owner = Column(String(16), nullable=True)
    # What a hunt turned up for the owner (2026-12-20, ``pursuit_logic.upsert_find``):
    # [{key, title, price, price_usd, market, market_usd, url, image, source,
    # why, state: new|told|dismissed|gone, first_seen, updated}], ≤ 30.
    finds_json = Column(Text, nullable=True)
    # Who closed it (2026-12-21): ``owner`` (their word in a turn they asked,
    # their page's Stop), ``edward`` (a wake's own done / give_up) or ``sweep``
    # (out of budget, deadline or checks). NULL on open rows and older ones.
    closed_by = Column(String(16), nullable=True)
    # When the owner last heard about it: a reach naming it after an
    # automatic stop, or the floor's plain note — the floor's "never twice".
    last_told_at = Column(DateTime, nullable=True)
    # A pause with an end (2026-12-21): the sweep makes it active and
    # due at this time ("pause until January"). NULL = open-ended.
    resume_at = Column(DateTime, nullable=True)
    # Waiting on the owner (2026-12-21): the one question that blocks a
    # step, ``{"question", "asked_at"}`` (Z-suffixed UTC) and, since
    # 2026-12-21, its card: the note's ``id``, ``choices``, ``pick``, ``why``.
    # NULL = nothing asked. His answer clears it.
    waiting_json = Column(Text, nullable=True)
    # How often the owner wants to hear (2026-12-21): their words ("every few
    # days", "only when there's one to buy"). NULL = they said nothing.
    updates = Column(Text, nullable=True)
    # What he does next (2026-12-21): one line he sets with a note
    # (``pursue(note, next_step=…)``), shown on the owner's page and Today. NULL =
    # none said.
    next_step = Column(Text, nullable=True)


# --- phone calls ---
# A new table only (create_all makes it and its indexes); no ALTERs.

class CallModel(Base):
    """One phone call through ElevenLabs Agents: one Edward placed
    (``services/call_service.py``: who, why, the conversation that asked) or
    one that came in (``services/call_answer.py``), and what came back on the
    signed post-call webhook — transcript, summary, duration, cost. Never deleted: what a call said is what the
    follow-up reads. Naive UTC timestamps stamped from Python."""
    __tablename__ = "calls"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, nullable=False, index=True, default=lambda: _utcnow_naive())
    updated_at = Column(DateTime, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    # starting | ringing | done | failed
    status = Column(String(20), nullable=False, default="starting", index=True)
    # ``inbound``: somebody rang him (2026-12-21); NULL: he placed it.
    direction = Column(String(10), nullable=True)
    to_number = Column(String(40), nullable=True)     # the other person's number, both ways
    goal = Column(Text, nullable=True)
    context = Column(Text, nullable=True)
    max_minutes = Column(Integer, nullable=True)
    conversation_id = Column(String, nullable=True, index=True)          # Edward's thread that asked
    el_conversation_id = Column(String(80), nullable=True, index=True)   # ElevenLabs' conversation id
    call_sid = Column(String(64), nullable=True)
    call_result = Column(String(30), nullable=True)   # answered | voicemail | busy | no-answer | failed …
    summary = Column(Text, nullable=True)
    transcript_json = Column(Text, nullable=True)
    # What he was asked and looked up while the line was open (2026-12-21,
    # ``services/call_ask.py``): [{question, at_s, answer, failed, took_s, told}].
    asks_json = Column(Text, nullable=True)
    duration_s = Column(Integer, nullable=True)
    cost_credits = Column(Float, nullable=True)       # ElevenLabs' metadata.cost
    cost_usd = Column(Float, nullable=True)           # metadata.cost_fiat when present
    cost_per_min_usd = Column(Float, nullable=True)
    error = Column(Text, nullable=True)
    # The ``call`` tool: his reason in his words, the turn's source,
    # the wake and journal entry it ran in, the ping chat that asked (its
    # stamp), and the one follow-up wake the result asked for.
    reason = Column(Text, nullable=True)
    source = Column(String(40), nullable=True)
    wake_reason = Column(String(40), nullable=True)
    thought_id = Column(String(64), nullable=True)
    asked_json = Column(Text, nullable=True)
    followup_event_id = Column(String(64), nullable=True)
    followup_thought_id = Column(String(64), nullable=True)
    polled_at = Column(DateTime, nullable=True)
    # The pursuit it was for (``call(loop=…)``): its transcript lands
    # on that log and makes it due instead of a separate wake. NULL = none.
    pursuit_id = Column(String(36), nullable=True)
    # Learning from calls (2026-12-20): his own review after the call
    # (``call(action="review")``). ``verdict`` is what the owner marked while they
    # was asked to; nothing asks or reads it since 2026-12-21.
    goal_met = Column(Boolean, nullable=True)
    lesson = Column(Text, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    verdict = Column(String(8), nullable=True)        # right | wrong
    verdict_at = Column(DateTime, nullable=True)
    # Closing the loop (2026-12-21): when whoever asked (a ping's chat,
    # The owner's chat, voice) was told what came of it, and how — ``thread``
    # (his own words there), ``fallback`` (code's plain line after two
    # silent wakes), ``next call <id8>`` (a call placed in the follow-up
    # carries the duty). ``services/loop_close.py``.
    reported_at = Column(DateTime, nullable=True)
    report_via = Column(String(40), nullable=True)


# --- the pay-per-token ledger (2026-10-10) ---
# A new table only (create_all makes it and its index); no ALTERs.

class LLMCallModel(Base):
    """One row per pay-per-token model call (the Claude API), priced in
    dollars — the ledger the daily spend cap reads
    (``services/llm_spend.py``; prices in ``services/llm_pricing.py``).

    Every token is paid from a prepaid balance; the credits view sums
    ``cost_usd`` since the grant. ``input_tokens`` is the uncached
    remainder of the prompt (the API's meaning); ``output_tokens``
    includes ``thinking_tokens``. No prompt or response text.
    ``created_at`` is stamped in UTC by Python, never by the server. Kept
    ``llm_spend.RETENTION_DAYS`` (400) — longer than the other ledgers,
    because the credits remaining are a sum since the purchase date."""
    __tablename__ = "llm_calls"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, nullable=False, index=True)
    provider = Column(String(20), nullable=False, default="anthropic")
    model = Column(String(60), nullable=True)
    purpose = Column(String(60), nullable=True)       # the spend label: mind:<reason>, pulse, turn:<source>, a caller
    priority = Column(String(20), nullable=True)      # interactive | triage | background
    input_tokens = Column(Integer, nullable=False, default=0)        # uncached remainder
    cache_read_tokens = Column(Integer, nullable=False, default=0)
    cache_write_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)        # includes thinking
    thinking_tokens = Column(Integer, nullable=False, default=0)
    web_searches = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Numeric(14, 8), nullable=False, default=0)
    latency_ms = Column(Integer, nullable=True)
    ttft_ms = Column(Integer, nullable=True)
    ok = Column(Boolean, nullable=False, default=True)
    error = Column(Text, nullable=True)
    conversation_id = Column(String, nullable=True)
    turn_source = Column(String(40), nullable=True)   # turn_ledger's source of the turn that caused the call
    turn_id = Column(String(40), nullable=True)


# --- the commitment ledger (memory redesign Phase 1, 2026-10-23) ---
# A new table only (create_all makes it and its index); no ALTERs. A
# commitment is something the owner owes or is owed — the real unit of noticing
# (Dot's integrity check runs between two of these rows, not between two
# paraphrased memories). In Phase 1 it is written log-only by
# ``services/commitment_service.py``'s shadow extraction, alongside memory
# extraction; the nightly closes the ones it can confirm done. Nothing here
# ever mutates or deletes a memory row. ``source_ref`` is the same provenance
# JSON the memory rows carry. Undo = ``DROP TABLE commitments``.

class CommitmentModel(Base):
    """One commitment the owner owns (or that someone owes them)."""
    __tablename__ = "commitments"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    what = Column(Text, nullable=False)
    owner = Column(String(40), nullable=False, default="owner", server_default="owner")
    due = Column(DateTime, nullable=True)                         # naive UTC; nullable
    source_ref = Column(JSONB, nullable=True)                     # provenance (turn, profile, ids)
    status = Column(String(16), nullable=False, default="open",
                    server_default="open")                        # open | done | dropped
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, server_default=func.now())
    updated_at = Column(DateTime, nullable=True, default=_utcnow_naive, onupdate=_utcnow_naive)
    # Why and when it closed (2026-12-19): the janitor's and Edward's
    # closes keep their reason on the row; nothing is deleted.
    closed_reason = Column(Text, nullable=True)
    closed_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_commitments_status_due", "status", "due"),
    )


# --- taint and approvals (2026-09-24) ---
# A queue, not knowledge: a send held for the owner's decision
# (docs/architecture/trust-boundary.md). ``create_all`` makes the table; ``turn_log.tainted`` /
# ``taint_reason`` are added by the matching block in ``init_db``.

class PendingApprovalModel(Base):
    """A send to a third party that a tainted, unattended turn asked to make
    while ``EDWARD_TAINT_APPROVALS=on`` — held until the owner approves or denies
    it out of band (a push with Approve / Deny, or Today). Written only by
    ``services/approvals_service.py``. ``args_json`` is what runs on
    approve, exactly once; ``status`` pending → approved | denied | expired
    (24 h)."""
    __tablename__ = "pending_approvals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False, index=True)
    tool_name = Column(String(80), nullable=False)
    args_json = Column(Text, nullable=False)
    summary = Column(String(300), nullable=True)
    conversation_id = Column(String, nullable=True, index=True)
    turn_id = Column(String(40), nullable=True)
    turn_source = Column(String(40), nullable=True)
    taint_reason = Column(String(80), nullable=True)
    status = Column(String(20), nullable=False, default="pending", server_default="pending", index=True)
    decided_at = Column(DateTime, nullable=True)
    result_text = Column(Text, nullable=True)


class GmailCredentialsModel(Base):
    """One connected Gmail account (2026-12-20: one row per account;
    the first account kept its ``id="default"`` row in place): its OAuth
    tokens, history cursor, the owner's label for it and its last clean sync."""
    __tablename__ = "gmail_credentials"

    id = Column(String, primary_key=True, default="default")
    access_token = Column(Text, nullable=True)
    refresh_token = Column(Text, nullable=True)
    token_expiry = Column(DateTime, nullable=True)
    email_address = Column(String(255), nullable=True)
    last_history_id = Column(String(50), nullable=True)  # For incremental sync
    label = Column(String(80), nullable=True)  # The owner's name for it ("work"); None = the address
    last_sync_at = Column(DateTime, nullable=True)  # the listener's last clean poll (naive UTC)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class EmailActionModel(Base):
    """Audit log for email actions (delete, move to junk, unsubscribe)."""
    __tablename__ = "email_actions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email_rowid = Column(Integer, nullable=True)
    sender = Column(String(255), nullable=True)
    sender_domain = Column(String(255), nullable=True, index=True)
    subject = Column(String(500), nullable=True)
    action = Column(String(50), nullable=False)  # delete, move_to_junk, unsubscribe
    action_source = Column(String(50), nullable=False)  # llm, rule, user, auto
    status = Column(String(20), default="pending")  # pending, completed, failed
    error = Column(Text, nullable=True)
    conversation_id = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class EmailSenderPrefModel(Base):
    """Learned sender preferences for email handling."""
    __tablename__ = "email_sender_prefs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    sender_domain = Column(String(255), unique=True, nullable=False, index=True)
    sender_address = Column(String(255), nullable=True)
    preference = Column(String(20), nullable=False)  # keep, delete, junk, unsubscribe
    source = Column(String(50), nullable=False)  # user, llm, auto_learned
    action_count = Column(Integer, default=0)
    last_applied_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class EmailUnsubQueueModel(Base):
    """Queue of recommended unsubscribe actions."""
    __tablename__ = "email_unsub_queue"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    sender_domain = Column(String(255), nullable=False, index=True)
    sender_address = Column(String(255), nullable=True)
    subject_sample = Column(String(500), nullable=True)
    email_count = Column(Integer, default=0)
    unsubscribe_method = Column(String(20), nullable=True)  # one_click, http_get, mailto, unknown
    unsubscribe_url = Column(Text, nullable=True)
    unsubscribe_mailto = Column(String(255), nullable=True)
    status = Column(String(20), default="recommended")  # recommended, approved, executing, completed, failed, skipped
    error = Column(Text, nullable=True)
    approval_conversation_id = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class UsageEventModel(Base):
    """Per-request token usage tracking."""
    __tablename__ = "usage_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String, nullable=False)       # "anthropic" | "openai"
    model = Column(String, nullable=False)           # e.g. "claude-sonnet-4-5-20250514"
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    cache_creation_tokens = Column(Integer, default=0)
    cache_read_tokens = Column(Integer, default=0)
    conversation_id = Column(String, nullable=True)
    source = Column(String, default="chat")          # "chat" | "heartbeat" | "extraction" | "reflection" etc.
    created_at = Column(DateTime, server_default=func.now())


class EntityModel(Base):
    """Core entity table for people, projects, places, orgs, topics."""
    __tablename__ = "entities"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False, index=True)
    entity_type = Column(String, nullable=False, index=True)  # person, project, place, org, topic
    aliases = Column(Text, nullable=True)  # JSON array of alternate names
    metadata_json = Column(Text, nullable=True)  # JSON object for flexible properties
    first_seen = Column(DateTime, server_default=func.now())
    last_seen = Column(DateTime, server_default=func.now())
    mention_count = Column(Integer, default=0)

    __table_args__ = (
        Index('ix_entities_name_fts', text("to_tsvector('english', name)"),
              postgresql_using='gin'),
    )


class EntityMentionModel(Base):
    """Links entities to memories and conversations."""
    __tablename__ = "entity_mentions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    entity_id = Column(String, nullable=False, index=True)
    memory_id = Column(String, nullable=True)
    conversation_id = Column(String, nullable=True)
    relationship = Column(String, nullable=True)  # subject, mentioned, discussed, etc.
    context_snippet = Column(Text, nullable=True)

    __table_args__ = (
        Index('ix_entity_mentions_memory', 'memory_id'),
        Index('ix_entity_mentions_unique', 'entity_id', 'memory_id',
              unique=True, postgresql_where=text('memory_id IS NOT NULL')),
    )


class OpenLoopModel(Base):
    """Unresolved items Edward should track and potentially nudge about."""
    __tablename__ = "open_loops"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    description = Column(Text, nullable=False)
    source_memory_id = Column(String, nullable=True)
    source_conversation_id = Column(String, nullable=True)
    entity_id = Column(String, nullable=True)
    status = Column(String, default="open")  # open, resolved, snoozed, expired
    priority = Column(Float, default=0.5)
    detected_at = Column(DateTime, server_default=func.now())
    last_nudged_at = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    snooze_until = Column(DateTime, nullable=True)
    nudge_count = Column(Integer, default=0)

    __table_args__ = (
        Index('ix_open_loops_active', 'status',
              postgresql_where=text("status = 'open'")),
    )


class ProactiveConfigModel(Base):
    """Single-row config for all proactive intelligence behaviors."""
    __tablename__ = "proactive_config"

    id = Column(String, primary_key=True, default="default")
    # Morning briefing
    morning_briefing_enabled = Column(Boolean, default=False)
    morning_briefing_time = Column(String, default="08:00")
    morning_briefing_channel = Column(String, default="push")  # push, imessage, chat
    # Meeting prep
    meeting_prep_enabled = Column(Boolean, default=False)
    meeting_prep_advance_minutes = Column(Integer, default=30)
    meeting_context_horizon_minutes = Column(Integer, default=60)
    meeting_followthrough_minutes = Column(Integer, default=90)
    # Pattern detection
    pattern_detection_enabled = Column(Boolean, default=False)
    # Open loop nudges
    open_loop_nudge_enabled = Column(Boolean, default=False)
    open_loop_nudge_days = Column(Integer, default=7)
    # Relationship maintenance
    relationship_maintenance_enabled = Column(Boolean, default=True)
    # Recurring entity dossiers
    dossier_enabled = Column(Boolean, default=True)
    dossier_min_acted_pushes = Column(Integer, default=2)
    dossier_min_inbound_threads = Column(Integer, default=3)
    dossier_window_days = Column(Integer, default=7)
    # Extraction depth
    extraction_depth = Column(String, default="standard")  # light, standard, deep
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class DisplayConfigModel(Base):
    """Always-on display tweaks (accent, time-of-day, panel toggles, etc.).

    Single-row config. Mutable both from the display's gear panel and from
    Edward via the ``update_display_settings`` LangGraph tool, so ``data``
    is a free-form JSON blob — keeps shape changes from needing migrations.
    """
    __tablename__ = "display_config"

    id = Column(String, primary_key=True, default="default")
    data = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    updated_by = Column(String, default="system")  # "edward" | "user" | "system"


# ---------------------------------------------------------------------------
# Household hub — pet station (/hub)
# ---------------------------------------------------------------------------

class PetModel(Base):
    """The household's pets (the hub's feeding and meds board)."""
    __tablename__ = "pets"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    species = Column(String)                       # "dog" | "cat"
    photo_url = Column(String)
    sort_order = Column(Integer, default=0)        # left-to-right on the hub
    notes = Column(Text)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())


class CareItemModel(Base):
    """One dose slot: a bowl, a pill, or a supplement.

    Deliberately one row per *slot*, not per drug — a twice-daily
    medication is two rows (am + pm). That keeps a care day's state a
    simple "is there an event for this item today?" instead of counting
    doses against a schedule.

    ``schedule_type`` carries the alerting contract (see hub_pet_service):
      window : given whenever inside am/pm. Never overdue. Cat wet food.
      timed  : due at ``at_time``, overdue after a grace period (e.g. a 6-and-6 dose).
      prn    : as-needed home pharmacy. Logged when used, never due.
    """
    __tablename__ = "care_items"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    pet_id = Column(String, index=True, nullable=False)
    kind = Column(String, nullable=False)          # "feeding" | "med" | "supplement"
    name = Column(String, nullable=False)
    dose = Column(String)
    schedule_type = Column(String, nullable=False, default="window")
    window = Column(String)                        # "am" | "pm" | NULL for prn
    at_time = Column(Time)                         # wall clock, timed items only
    # Set when this item rides along with another (a supplement that goes
    # into the PM bowl) — one tap logs both.
    bundle_with_id = Column(String, index=True)
    doses_remaining = Column(Integer)
    refill_threshold = Column(Integer)
    sort_order = Column(Integer, default=0)
    active = Column(Boolean, default=True)
    # Seeded from a pet-sitter note with an unconfirmed drug name or
    # strength; the hub badges these until a human confirms them.
    needs_review = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())


class HubListItemModel(Base):
    """One line on a hub list (Shopping / Household).

    ``done_at`` drives the board's self-clearing: ticked items linger long
    enough to be un-ticked after a mis-tap, then drop off on their own.
    """
    __tablename__ = "hub_list_items"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    list_name = Column(String, nullable=False, index=True)
    text = Column(Text, nullable=False)
    done = Column(Boolean, default=False)
    created_by = Column(String)
    done_by = Column(String)
    created_at = Column(DateTime, server_default=func.now())
    done_at = Column(DateTime)


class CareEventModel(Base):
    """A logged give. Presence of a row for (item, care day) = done."""
    __tablename__ = "care_events"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    care_item_id = Column(String, index=True, nullable=False)
    given_at = Column(DateTime, nullable=False, index=True)   # naive UTC
    # Free text, not an enum: someone in the household today, but a pet
    # sitter needs to log too and shouldn't require a migration.
    given_by = Column(String)
    method = Column(String, default="tap")         # "tap" | "voice"
    status = Column(String, default="given")       # "given" | "skipped" | "refused"
    note = Column(Text)
    created_at = Column(DateTime, server_default=func.now())


class WishlistItemModel(Base):
    """A change Edward means to make to himself (``services/wishlist_service.py``).

    A tool he lacks, a recurring failure a code change would fix, something
    that would help the owner, or what the owner asked for. He builds it himself
    (``services/agents/``), which moves it open → building → done; the owner can
    drop one (declined). The same wish voiced again is merged:
    ``times_wanted`` counts how often it came up.
    """
    __tablename__ = "wishlist_items"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(200), nullable=False)
    why = Column(Text, nullable=False, default="")
    detail = Column(Text, nullable=True)
    status = Column(String(20), default="open")      # open | planned | building | done | declined
    priority = Column(Integer, default=2)            # 1 high, 2 normal, 3 low
    source = Column(String(20), default="edward")    # edward | owner
    conversation_id = Column(String, nullable=True)  # the chat where Edward wanted it
    times_wanted = Column(Integer, default=1)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    # (2026-12-20): the evidence ids a wish rests on (``obs:<id>``,
    # ``fail:<ErrorClass>``, ``said:<what>``, ``note:<id>``, ``ledger:<id>``,
    # from the nightly's failure facts).
    evidence_json = Column(Text, nullable=True)
    roadmap_id = Column(String(20), nullable=True)


LLM_DB_ROLE = "edward_llm"


def llm_role_grant_statements(schema_name: str) -> list:
    """Grants that give the low-privilege query_persistent_db role full use of
    one edward_db_* schema. The role deliberately has NO grants on public —
    the 2026-07-05 incident showed user SQL from the LLM tool could write any
    public table (it mass-disabled `skills`).
    """
    return [
        f'GRANT USAGE, CREATE ON SCHEMA "{schema_name}" TO {LLM_DB_ROLE}',
        f'GRANT ALL ON ALL TABLES IN SCHEMA "{schema_name}" TO {LLM_DB_ROLE}',
        f'GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA "{schema_name}" TO {LLM_DB_ROLE}',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema_name}" GRANT ALL ON TABLES TO {LLM_DB_ROLE}',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema_name}" GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {LLM_DB_ROLE}',
    ]


_RESYNC_SEQUENCES_SQL = """
SELECT quote_ident(ns.nspname) || '.' || quote_ident(t.relname) AS tbl,
       quote_ident(a.attname)                                   AS col,
       quote_ident(sn.nspname) || '.' || quote_ident(s.relname)  AS seq
FROM pg_class s
JOIN pg_namespace sn ON sn.oid = s.relnamespace
JOIN pg_depend d  ON d.objid = s.oid AND d.deptype = 'a'
JOIN pg_class t   ON t.oid = d.refobjid
JOIN pg_namespace ns ON ns.oid = t.relnamespace
JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid
WHERE s.relkind = 'S' AND ns.nspname = 'public'
"""


async def resync_sequences(conn=None) -> list[str]:
    """Advance any owned sequence that has fallen behind its column.

    A ``pg_dump`` restore writes rows with their original ids and never
    touches the owning sequence, so after one the sequence points at a value
    the table has already used and every insert dies on a primary-key
    collision. That is what the 2026-09-07 restore did here, and nothing
    noticed for three days: ``imessage_outgoing_sends`` (the ledger the
    heartbeat listener uses to recognise Edward's own echoed replies) sat at
    ``last_value=20`` against ``max(id)=176``, so echo suppression silently
    degraded to the in-memory deque the ledger was written to replace, and
    ``skills_audit`` — the guardrail from the 2026-07 mass skill-disable —
    was failing to record anything at all.

    ``setval(seq, max(id), true)`` is idempotent and only ever moves a
    sequence forward: a healthy sequence keeps handing out consecutive ids,
    and an empty table is left where it is. Returns the sequences repaired.
    """
    async def _run(c) -> list[str]:
        repaired: list[str] = []
        rows = (await c.execute(text(_RESYNC_SEQUENCES_SQL))).fetchall()
        for tbl, col, seq in rows:
            try:
                behind = (await c.execute(text(
                    f"SELECT last_value, is_called, "
                    f"(SELECT max({col}) FROM {tbl}) AS max_id FROM {seq}"
                ))).first()
                if behind is None:
                    continue
                last_value, is_called, max_id = behind
                if max_id is None:
                    continue
                # Next id is last_value+1 when is_called, else last_value.
                next_id = last_value + 1 if is_called else last_value
                if next_id > max_id:
                    continue
                await c.execute(text(f"SELECT setval('{seq}', :m, true)"), {"m": max_id})
                repaired.append(f"{seq} -> {max_id} (was {last_value})")
            except Exception as exc:
                # One odd table must never stop the backend from starting.
                print(f"[db] sequence resync skipped {seq}: {exc}")
        if repaired:
            print(f"[db] resynced {len(repaired)} sequence(s): {', '.join(repaired)}")
        return repaired

    if conn is not None:
        return await _run(conn)
    async with engine.begin() as own:
        return await _run(own)


async def migrate_gmail_accounts(conn) -> None:
    """``gmail_credentials`` becomes one row per account: additive
    columns only. The single account's row (``id="default"``) keeps its
    tokens and history cursor and stays the primary."""
    for col in ("label VARCHAR(80)", "last_sync_at TIMESTAMP"):
        await conn.execute(text(f"ALTER TABLE gmail_credentials ADD COLUMN IF NOT EXISTS {col}"))


# (2026-12-20): the heartbeat sub-engine tables (batch A) and the old
# triage cycles' tables. deleted every reader and writer; these were
# quiet for 14 days or more when dropped. Archive their rows first with
# backend/scripts/archive_batch_a.sh (its TABLES list is pinned to this one,
# tests/test_batch_a_tables_dropped.py). The ten learned-profile
# tables went on 2026-12-28.
BATCH_A_DROPPED_TABLES = (
    "heartbeat_service_interaction_profiles",
    "heartbeat_chat_backoffs",
    "coordination_thread_state",
    "live_conversation_sessions",
    "coordination_context_state",
    "action_episode_tracker",
    "communication_preference_records",
    "heartbeat_reply_expectation_profiles",
    "heartbeat_interaction_style_profiles",
    "heartbeat_conversational_archetype_profiles",
    "heartbeat_engagement_profiles",
    "coordination_cases",
    "admin_obligation_state",
    "conversation_momentum_records",
    "communication_style_profiles",
    "heartbeat_chat_signals",
    "heartbeat_chat_triage_feedback",
    "triage_results",
    "triage_decisions",
    "heartbeat_contact_triage_calibration",
    "heartbeat_false_dismissal_signals",
    "heartbeat_contact_exemplars",
    "heartbeat_contact_topic_affinity",
    "heartbeat_contact_affinity",
    "heartbeat_dismiss_calibration_profiles",
    "heartbeat_adaptive_dismissal_counters",
    "heartbeat_sender_reply_after_dismiss",
    "heartbeat_reciprocity_style_profiles",
    "heartbeat_contact_shorthand_profiles",
)


async def drop_batch_a_tables(conn) -> None:
    """Idempotent: ``DROP TABLE IF EXISTS … CASCADE`` (no foreign key or
    view touches them in production; CASCADE as the other retired drops)."""
    await conn.execute(text(
        "DROP TABLE IF EXISTS " + ", ".join(BATCH_A_DROPPED_TABLES) + " CASCADE"
    ))


async def init_db():
    """Initialize the database tables."""
    async with engine.begin() as conn:
        # Bound this transaction so a stuck ALTER TABLE can never pin a table
        # for days (see 2026-05-22 incident: an unfinished ALTER held an
        # ACCESS EXCLUSIVE lock for 4 days and exhausted the next backend's
        # pool). lock_timeout aborts if we can't acquire the lock quickly;
        # statement_timeout caps any single DDL/migration step.
        await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        await conn.execute(text("SET LOCAL statement_timeout = '60s'"))
        # Enable pgvector extension
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        # Create tables
        await conn.run_sync(Base.metadata.create_all)

        # Repair any sequence left behind by a restore before anything
        # tries to insert against it (2026-09-07 — see resync_sequences).
        await resync_sequences(conn)

        # Migration: several Gmail accounts (2026-12-20)
        await migrate_gmail_accounts(conn)

        # Migration: a closed commitment keeps why and when (2026-12-19)
        for col in ("closed_reason TEXT", "closed_at TIMESTAMP"):
            await conn.execute(text(f"ALTER TABLE commitments ADD COLUMN IF NOT EXISTS {col}"))

        # Migration: the owner's names for their devices (2026-10-26)
        await conn.execute(text("ALTER TABLE presence_beacons ADD COLUMN IF NOT EXISTS alias VARCHAR(120)"))
        for column in ("owner VARCHAR(20)", "account VARCHAR(80)", "set_place VARCHAR(300)", "sharing VARCHAR(10)", "paused_until TIMESTAMP",
                       "sharing_changed_at TIMESTAMP", "apns_token VARCHAR(200)", "apns_topic VARCHAR(120)",
                       "apns_env VARCHAR(20)", "lat DOUBLE PRECISION", "lon DOUBLE PRECISION",
                       "accuracy_m DOUBLE PRECISION", "place VARCHAR(300)", "fix_at TIMESTAMP",
                       "received_at TIMESTAMP"):
            await conn.execute(text(f"ALTER TABLE presence_beacons ADD COLUMN IF NOT EXISTS {column}"))

        # Migration: the widget's picture mode (2026-10-24)
        for col in ("picture_html TEXT", "picture_png BYTEA", "picture_note VARCHAR"):
            await conn.execute(text(f"ALTER TABLE widget_state ADD COLUMN IF NOT EXISTS {col}"))

        # Migration: Add new columns to memories table if they don't exist
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS user_id VARCHAR;
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW();
        """))
        # Migration: Add temporal_nature column to memories if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS temporal_nature VARCHAR DEFAULT 'timeless';
        """))
        # Migration: Add temporal-edge columns (C Phase 1). NULL valid_until
        # means the belief is still valid; a non-NULL past timestamp means
        # something retired it (decay, the sleep fold, a closed intention).
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS valid_from TIMESTAMP;
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS valid_until TIMESTAMP;
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_memories_valid_until ON memories(valid_until);
        """))
        # Gone since 2026-12-21 (see MemoryModel); an older backup brings it back.
        await conn.execute(text("DROP INDEX IF EXISTS ix_memories_embedding"))
        # Create index on user_id if it doesn't exist
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_memories_user_id ON memories(user_id);
        """))


        # Create conversations table if it doesn't exist (handled by create_all above)
        # Add index for sorting conversations by updated_at
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_conversations_updated_at ON conversations(updated_at DESC);
        """))


        # Migration: Add initial_message column for Edward-initiated thought
        # conversations (proactive pushes that need a real chat thread to land on).
        await conn.execute(text("""
            ALTER TABLE conversations ADD COLUMN IF NOT EXISTS initial_message TEXT;
        """))
        # Migration: Add context_pack — JSON of the wake-up signal pack so
        # the owner's first reply turn has the original context. Without this, the
        # thought conversation is amnesiac the moment the owner types.
        await conn.execute(text("""
            ALTER TABLE conversations ADD COLUMN IF NOT EXISTS context_pack TEXT;
        """))
        # Migration: the owner's last words in a thread and when (2026-12-26). The
        # turns still in the ledger say where they had written before, and the
        # cards they answered what they said and what it was about.
        await conn.execute(text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS owner_said TEXT"))
        await conn.execute(text("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS owner_said_at TIMESTAMP"))
        await conn.execute(text("ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS ask_json TEXT"))
        try:
            async with conn.begin_nested():
                await conn.execute(text("""
                    UPDATE conversations c
                    SET owner_said = left(a.said, 200), owner_said_at = a.at,
                        title = CASE WHEN c.source IN ('edward_thought', 'scheduled_event')
                                          AND coalesce(a.title, '') NOT IN ('', 'Edward')
                                     THEN left(a.title, 100) ELSE c.title END
                    FROM (SELECT DISTINCT ON (thread) * FROM (
                              SELECT title, ask_json::json #>> '{answer,thread}' AS thread,
                                     ask_json::json #>> '{answer,text}' AS said,
                                     (ask_json::json #>> '{answer,at}')::timestamptz AT TIME ZONE 'UTC' AS at
                              FROM edward_notes WHERE ask_json LIKE '{%"answer"%') n
                          WHERE said IS NOT NULL AND at IS NOT NULL ORDER BY thread, at DESC) a
                    WHERE a.thread = c.id AND c.owner_said_at IS NULL;
                """))
        except Exception as exc:  # noqa: BLE001 — an old answer that does not read costs only its row's words
            print(f"[db] could not bring back {owner_name()}'s earlier answers: {type(exc).__name__}")
        await conn.execute(text("""
            UPDATE conversations c SET owner_said_at = t.at
            FROM (SELECT conversation_id, max(started_at) AS at FROM turn_log
                  WHERE source IN ('chat', 'voice') GROUP BY conversation_id) t
            WHERE t.conversation_id = c.id AND c.owner_said_at IS NULL;
        """))

        # Migration: Add source column to conversations if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE conversations ADD COLUMN IF NOT EXISTS source VARCHAR DEFAULT 'user';
        """))

        # Migration: Add notified_user column to conversations if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE conversations ADD COLUMN IF NOT EXISTS notified_user BOOLEAN DEFAULT false;
        """))

        # Migration: Add channel column to conversations if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE conversations ADD COLUMN IF NOT EXISTS channel VARCHAR DEFAULT 'text';
        """))

        # Migration: Add search_tags column and FTS index for conversation search
        await conn.execute(text("""
            ALTER TABLE conversations ADD COLUMN IF NOT EXISTS search_tags TEXT;
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_conversations_search_fts
            ON conversations USING gin(to_tsvector('english', COALESCE(title, '') || ' ' || COALESCE(search_tags, '')));
        """))

        # Backfill: make existing conversations searchable by title immediately
        await conn.execute(text("""
            UPDATE conversations SET search_tags = title WHERE search_tags IS NULL AND title IS NOT NULL;
        """))

        # Create external_contacts table index if it doesn't exist
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_external_contacts_phone ON external_contacts(phone_number);
        """))

        # Migration: Add last_channel column to external_contacts if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE external_contacts ADD COLUMN IF NOT EXISTS last_channel VARCHAR DEFAULT 'sms';
        """))

        # Scheduled events: partial index for efficient due-event polling
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_scheduled_events_next_fire
            ON scheduled_events(next_fire_at)
            WHERE status = 'pending';
        """))

        # Skills table is created by create_all above

        # Migration: Add password_hash column to settings if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE settings ADD COLUMN IF NOT EXISTS password_hash VARCHAR;
        """))

        # Migration: the identity prompt names the tool he has, not the one
        # it replaced on 2026-10-11 (2026-12-21); the rest is the owner's own text
        await conn.execute(text("UPDATE settings SET system_prompt = replace(system_prompt, 'schedule_event', "
                                "'schedule') WHERE position('schedule_event' in system_prompt) > 0"))

        # Migration: Add provider column to settings if it doesn't exist
        await conn.execute(text("""
            ALTER TABLE settings ADD COLUMN IF NOT EXISTS provider VARCHAR DEFAULT 'anthropic';
        """))

        # Migration: debug_streaming flag — gates per-memory and per-tool
        # internal SSE events for the debug panel.
        await conn.execute(text("""
            ALTER TABLE settings ADD COLUMN IF NOT EXISTS debug_streaming BOOLEAN NOT NULL DEFAULT FALSE;
        """))

        # Migration: user-configurable IANA timezone, single source of truth
        # for both Edward's prompt and frontend timestamp rendering.
        await conn.execute(text("""
            ALTER TABLE settings ADD COLUMN IF NOT EXISTS timezone VARCHAR NOT NULL DEFAULT 'America/Chicago';
        """))
        # Where the owner lives, said apart from the zone: a zone id names a
        # city that may not be theirs.
        await conn.execute(text("ALTER TABLE settings ADD COLUMN IF NOT EXISTS home_city VARCHAR"))

        # Push subscriptions table: index on endpoint for upsert operations
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_push_subscriptions_endpoint ON push_subscriptions(endpoint);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_push_subscriptions_active ON push_subscriptions(is_active)
            WHERE is_active = true;
        """))

        # Persistent databases table: index on name for lookups
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_persistent_databases_name ON persistent_databases(name);
        """))

        # Documents table: migration safety for existing databases
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_documents_user_id ON documents(user_id);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_documents_updated_at ON documents(updated_at DESC);
        """))

        # Files table: indexes for common queries
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_files_category ON files(category);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_files_source ON files(source);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_files_created_at ON files(created_at);
        """))

        # Heartbeat: migration for allowed_senders column
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS allowed_senders TEXT;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS dismiss_reply_review_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS dismiss_reply_review_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS dismiss_reply_review_min_count INTEGER DEFAULT 1;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS dismiss_reply_review_reply_window_hours INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS active_chat_question_override_window_hours INTEGER DEFAULT 72;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_history_messages INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_min_history_messages INTEGER DEFAULT 8;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_min_reply_count INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_reply_rate_threshold DOUBLE PRECISION DEFAULT 0.35;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_reply_window_hours INTEGER DEFAULT 72;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_affinity_false_dismissal_count_threshold INTEGER DEFAULT 1;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_reply_prior_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_reply_prior_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_reply_prior_min_count INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_reply_prior_max_boost DOUBLE PRECISION DEFAULT 0.16;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_propensity_window_size INTEGER DEFAULT 20;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_propensity_smoothing_constant DOUBLE PRECISION DEFAULT 4.0;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_propensity_cutoff DOUBLE PRECISION DEFAULT 0.65;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_propensity_max_boost DOUBLE PRECISION DEFAULT 0.15;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_window_hours INTEGER DEFAULT 24;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_half_life_hours INTEGER DEFAULT 168;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_activation DOUBLE PRECISION DEFAULT 3.0;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_max_boost DOUBLE PRECISION DEFAULT 0.15;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_audit_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_audit_min_dismissals INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_audit_rate_threshold DOUBLE PRECISION DEFAULT 0.4;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_audit_min_replies INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS reply_after_dismiss_audit_max_boost DOUBLE PRECISION DEFAULT 0.15;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_bias_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_bias_min_dismissed INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_bias_min_mismatches INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_bias_rate_threshold DOUBLE PRECISION DEFAULT 0.67;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_bias_max_boost DOUBLE PRECISION DEFAULT 0.18;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS chat_audit_mismatch_override_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS chat_audit_mismatch_override_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS chat_audit_mismatch_override_min_count INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS chat_audit_mismatch_override_max_boost DOUBLE PRECISION DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS stable_contact_dismiss_mismatch_override_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS stable_contact_dismiss_mismatch_override_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS stable_contact_dismiss_mismatch_override_min_count INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS stable_contact_dismiss_mismatch_override_max_boost DOUBLE PRECISION DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS false_dismiss_contact_override_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS false_dismiss_contact_override_threshold INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS false_dismiss_contact_override_lookback_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_level_triage_override_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_level_triage_override_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_level_triage_override_min_mismatches INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_level_triage_override_max_adjustment DOUBLE PRECISION DEFAULT 0.12;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_mismatch_adjustment_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_mismatch_adjustment_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_mismatch_adjustment_min_count INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_mismatch_adjustment_score_penalty DOUBLE PRECISION DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_triage_mismatch_adjustment_max_boost DOUBLE PRECISION DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_engagement_boost_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_engagement_boost_min_dismissals INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_engagement_boost_min_replies INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_engagement_boost_rate_threshold DOUBLE PRECISION DEFAULT 0.5;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_engagement_boost_max_boost DOUBLE PRECISION DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN dismiss_reply_review_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN dismiss_reply_review_min_count SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN dismiss_reply_review_reply_window_hours SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN active_chat_question_override_window_hours SET DEFAULT 72;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_history_messages SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_min_history_messages SET DEFAULT 8;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_min_reply_count SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_reply_rate_threshold SET DEFAULT 0.35;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_reply_window_hours SET DEFAULT 72;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_affinity_false_dismissal_count_threshold SET DEFAULT 1;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_reply_prior_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_reply_prior_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_reply_prior_min_count SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_reply_prior_max_boost SET DEFAULT 0.16;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_propensity_window_size SET DEFAULT 20;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_propensity_smoothing_constant SET DEFAULT 4.0;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_propensity_cutoff SET DEFAULT 0.65;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_propensity_max_boost SET DEFAULT 0.15;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_window_hours SET DEFAULT 24;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_half_life_hours SET DEFAULT 168;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_activation SET DEFAULT 3.0;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_max_boost SET DEFAULT 0.15;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_audit_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_audit_min_dismissals SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_audit_rate_threshold SET DEFAULT 0.4;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_audit_min_replies SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN reply_after_dismiss_audit_max_boost SET DEFAULT 0.15;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_bias_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_bias_min_dismissed SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_bias_min_mismatches SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_bias_rate_threshold SET DEFAULT 0.67;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_bias_max_boost SET DEFAULT 0.18;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN chat_audit_mismatch_override_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN chat_audit_mismatch_override_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN chat_audit_mismatch_override_min_count SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN chat_audit_mismatch_override_max_boost SET DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN stable_contact_dismiss_mismatch_override_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN stable_contact_dismiss_mismatch_override_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN stable_contact_dismiss_mismatch_override_min_count SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN stable_contact_dismiss_mismatch_override_max_boost SET DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN false_dismiss_contact_override_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN false_dismiss_contact_override_threshold SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN false_dismiss_contact_override_lookback_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_level_triage_override_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_level_triage_override_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_level_triage_override_min_mismatches SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_level_triage_override_max_adjustment SET DEFAULT 0.12;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_mismatch_adjustment_enabled SET DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_mismatch_adjustment_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_mismatch_adjustment_min_count SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_mismatch_adjustment_score_penalty SET DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_triage_mismatch_adjustment_max_boost SET DEFAULT 0.2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_engagement_boost_window_days SET DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_engagement_boost_min_dismissals SET DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_engagement_boost_min_replies SET DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_engagement_boost_rate_threshold SET DEFAULT 0.5;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ALTER COLUMN contact_engagement_boost_max_boost SET DEFAULT 0.2;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET dismiss_reply_review_window_days = 30
            WHERE dismiss_reply_review_window_days IS NULL
               OR dismiss_reply_review_window_days IN (14, 21);
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_mismatch_adjustment_enabled = true
            WHERE contact_triage_mismatch_adjustment_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_level_triage_override_enabled = true
            WHERE contact_level_triage_override_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_level_triage_override_window_days = 30
            WHERE contact_level_triage_override_window_days IS NULL
               OR contact_level_triage_override_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_level_triage_override_min_mismatches = 3
            WHERE contact_level_triage_override_min_mismatches IS NULL
               OR contact_level_triage_override_min_mismatches <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_level_triage_override_max_adjustment = 0.12
            WHERE contact_level_triage_override_max_adjustment IS NULL
               OR contact_level_triage_override_max_adjustment < 0
               OR contact_level_triage_override_max_adjustment > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_mismatch_adjustment_window_days = 30
            WHERE contact_triage_mismatch_adjustment_window_days IS NULL
               OR contact_triage_mismatch_adjustment_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_mismatch_adjustment_min_count = 3
            WHERE contact_triage_mismatch_adjustment_min_count IS NULL
               OR contact_triage_mismatch_adjustment_min_count <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_mismatch_adjustment_score_penalty = 0.2
            WHERE contact_triage_mismatch_adjustment_score_penalty IS NULL
               OR contact_triage_mismatch_adjustment_score_penalty < 0
               OR contact_triage_mismatch_adjustment_score_penalty > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_mismatch_adjustment_max_boost = 0.2
            WHERE contact_triage_mismatch_adjustment_max_boost IS NULL
               OR contact_triage_mismatch_adjustment_max_boost < 0
               OR contact_triage_mismatch_adjustment_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_engagement_boost_window_days = 30
            WHERE contact_engagement_boost_window_days IS NULL
               OR contact_engagement_boost_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_engagement_boost_min_dismissals = 3
            WHERE contact_engagement_boost_min_dismissals IS NULL
               OR contact_engagement_boost_min_dismissals <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_engagement_boost_min_replies = 2
            WHERE contact_engagement_boost_min_replies IS NULL
               OR contact_engagement_boost_min_replies <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_engagement_boost_rate_threshold = 0.5
            WHERE contact_engagement_boost_rate_threshold IS NULL
               OR contact_engagement_boost_rate_threshold <= 0
               OR contact_engagement_boost_rate_threshold > 1;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_engagement_boost_max_boost = 0.2
            WHERE contact_engagement_boost_max_boost IS NULL
               OR contact_engagement_boost_max_boost < 0
               OR contact_engagement_boost_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET dismiss_reply_review_min_count = 2
            WHERE dismiss_reply_review_min_count IS NULL
               OR dismiss_reply_review_min_count = 1;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET dismiss_reply_review_reply_window_hours = 2
            WHERE dismiss_reply_review_reply_window_hours IS NULL
               OR dismiss_reply_review_reply_window_hours = 24;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET active_chat_question_override_window_hours = 72
            WHERE active_chat_question_override_window_hours IS NULL
               OR active_chat_question_override_window_hours <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_enabled = true
            WHERE reply_affinity_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_history_messages = 30
            WHERE reply_affinity_history_messages IS NULL
               OR reply_affinity_history_messages <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_min_history_messages = 8
            WHERE reply_affinity_min_history_messages IS NULL
               OR reply_affinity_min_history_messages <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_min_reply_count = 3
            WHERE reply_affinity_min_reply_count IS NULL
               OR reply_affinity_min_reply_count <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_reply_rate_threshold = 0.35
            WHERE reply_affinity_reply_rate_threshold IS NULL
               OR reply_affinity_reply_rate_threshold <= 0
               OR reply_affinity_reply_rate_threshold > 1;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_reply_window_hours = 72
            WHERE reply_affinity_reply_window_hours IS NULL
               OR reply_affinity_reply_window_hours <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_affinity_false_dismissal_count_threshold = 1
            WHERE reply_affinity_false_dismissal_count_threshold IS NULL
               OR reply_affinity_false_dismissal_count_threshold <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_reply_prior_enabled = true
            WHERE contact_reply_prior_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_reply_prior_window_days = 30
            WHERE contact_reply_prior_window_days IS NULL
               OR contact_reply_prior_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_reply_prior_min_count = 2
            WHERE contact_reply_prior_min_count IS NULL
               OR contact_reply_prior_min_count < 2;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_reply_prior_max_boost = 0.16
            WHERE contact_reply_prior_max_boost IS NULL
               OR contact_reply_prior_max_boost < 0
               OR contact_reply_prior_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET chat_audit_mismatch_override_enabled = true
            WHERE chat_audit_mismatch_override_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET chat_audit_mismatch_override_window_days = 30
            WHERE chat_audit_mismatch_override_window_days IS NULL
               OR chat_audit_mismatch_override_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET chat_audit_mismatch_override_min_count = 2
            WHERE chat_audit_mismatch_override_min_count IS NULL
               OR chat_audit_mismatch_override_min_count <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET chat_audit_mismatch_override_max_boost = 0.2
            WHERE chat_audit_mismatch_override_max_boost IS NULL
               OR chat_audit_mismatch_override_max_boost < 0
               OR chat_audit_mismatch_override_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET stable_contact_dismiss_mismatch_override_enabled = true
            WHERE stable_contact_dismiss_mismatch_override_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET stable_contact_dismiss_mismatch_override_window_days = 30
            WHERE stable_contact_dismiss_mismatch_override_window_days IS NULL
               OR stable_contact_dismiss_mismatch_override_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET stable_contact_dismiss_mismatch_override_min_count = 2
            WHERE stable_contact_dismiss_mismatch_override_min_count IS NULL
               OR stable_contact_dismiss_mismatch_override_min_count <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET stable_contact_dismiss_mismatch_override_max_boost = 0.2
            WHERE stable_contact_dismiss_mismatch_override_max_boost IS NULL
               OR stable_contact_dismiss_mismatch_override_max_boost < 0
               OR stable_contact_dismiss_mismatch_override_max_boost > 0.5
               OR stable_contact_dismiss_mismatch_override_max_boost = 0.18;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET false_dismiss_contact_override_enabled = true
            WHERE false_dismiss_contact_override_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET false_dismiss_contact_override_threshold = 3
            WHERE false_dismiss_contact_override_threshold IS NULL
               OR false_dismiss_contact_override_threshold <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET false_dismiss_contact_override_lookback_days = 30
            WHERE false_dismiss_contact_override_lookback_days IS NULL
               OR false_dismiss_contact_override_lookback_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_propensity_window_size = 20
            WHERE reply_propensity_window_size IS NULL
               OR reply_propensity_window_size <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_propensity_smoothing_constant = 4.0
            WHERE reply_propensity_smoothing_constant IS NULL
               OR reply_propensity_smoothing_constant < 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_propensity_cutoff = 0.65
            WHERE reply_propensity_cutoff IS NULL
               OR reply_propensity_cutoff <= 0
               OR reply_propensity_cutoff >= 1;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_propensity_max_boost = 0.15
            WHERE reply_propensity_max_boost IS NULL
               OR reply_propensity_max_boost < 0
               OR reply_propensity_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_enabled = true
            WHERE reply_after_dismiss_enabled IS NULL;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_window_hours = 24
            WHERE reply_after_dismiss_window_hours IS NULL
               OR reply_after_dismiss_window_hours <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_half_life_hours = 168
            WHERE reply_after_dismiss_half_life_hours IS NULL
               OR reply_after_dismiss_half_life_hours <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_activation = 3.0
            WHERE reply_after_dismiss_activation IS NULL
               OR reply_after_dismiss_activation <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_max_boost = 0.15
            WHERE reply_after_dismiss_max_boost IS NULL
               OR reply_after_dismiss_max_boost < 0
               OR reply_after_dismiss_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_audit_window_days = 30
            WHERE reply_after_dismiss_audit_window_days IS NULL
               OR reply_after_dismiss_audit_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_audit_min_dismissals = 2
            WHERE reply_after_dismiss_audit_min_dismissals IS NULL
               OR reply_after_dismiss_audit_min_dismissals <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_audit_rate_threshold = 0.4
            WHERE reply_after_dismiss_audit_rate_threshold IS NULL
               OR reply_after_dismiss_audit_rate_threshold <= 0
               OR reply_after_dismiss_audit_rate_threshold > 1;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_audit_min_replies = 2
            WHERE reply_after_dismiss_audit_min_replies IS NULL
               OR reply_after_dismiss_audit_min_replies <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET reply_after_dismiss_audit_max_boost = 0.15
            WHERE reply_after_dismiss_audit_max_boost IS NULL
               OR reply_after_dismiss_audit_max_boost < 0
               OR reply_after_dismiss_audit_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_bias_window_days = 30
            WHERE contact_triage_bias_window_days IS NULL
               OR contact_triage_bias_window_days <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_bias_min_dismissed = 3
            WHERE contact_triage_bias_min_dismissed IS NULL
               OR contact_triage_bias_min_dismissed <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_bias_min_mismatches = 3
            WHERE contact_triage_bias_min_mismatches IS NULL
               OR contact_triage_bias_min_mismatches <= 0;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_bias_rate_threshold = 0.67
            WHERE contact_triage_bias_rate_threshold IS NULL
               OR contact_triage_bias_rate_threshold <= 0
               OR contact_triage_bias_rate_threshold > 1;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET contact_triage_bias_max_boost = 0.18
            WHERE contact_triage_bias_max_boost IS NULL
               OR contact_triage_bias_max_boost < 0
               OR contact_triage_bias_max_boost > 0.5;
        """))
        await conn.execute(text("""
            UPDATE heartbeat_config
            SET chat_audit_mismatch_override_min_count = 2
            WHERE chat_audit_mismatch_override_min_count IS NULL
               OR chat_audit_mismatch_override_min_count <= 0;
        """))

        # Heartbeat: per-track config columns
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_enabled BOOLEAN DEFAULT false;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_poll_seconds INTEGER DEFAULT 3;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS calendar_enabled BOOLEAN DEFAULT false;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS calendar_poll_seconds INTEGER DEFAULT 300;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS calendar_lookahead_minutes INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS email_enabled BOOLEAN DEFAULT false;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS email_poll_seconds INTEGER DEFAULT 300;
        """))

        # Heartbeat: Gmail track config columns
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS gmail_enabled BOOLEAN DEFAULT false;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS gmail_poll_seconds INTEGER DEFAULT 120;
        """))

        # Heartbeat: per-contact reply-after-dismiss priority adjustment
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_enabled BOOLEAN DEFAULT true;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_window_days INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_lookback_limit INTEGER DEFAULT 20;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_min_dismissed INTEGER DEFAULT 4;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_min_replied INTEGER DEFAULT 2;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_rate_threshold DOUBLE PRECISION DEFAULT 0.6;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_smoothing_constant DOUBLE PRECISION DEFAULT 4.0;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS contact_priority_adjustment_max_boost DOUBLE PRECISION DEFAULT 0.18;
        """))

        # Heartbeat: email persistent high-water mark
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS email_last_rowid INTEGER;
        """))

        # Heartbeat: iMessage persistent high-water mark (Fix #2)
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_last_rowid INTEGER;
        """))

        # Heartbeat: iMessage thread-context depth (group chats need more)
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_thread_limit_direct INTEGER DEFAULT 30;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_thread_limit_group INTEGER DEFAULT 75;
        """))

        # Heartbeat: iMessage outgoing-send ledger (self-trigger dedup)
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS imessage_outgoing_sends (
                id SERIAL PRIMARY KEY,
                chat_identifier VARCHAR(255),
                text_hash VARCHAR(64) NOT NULL,
                sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """))

        # Pings, the send ledger's read-back columns and media items (2026-10-11).
        from services.pings import schema as _pings_schema
        from services.media import schema as _media_schema
        await conn.run_sync(_pings_schema.METADATA.create_all)
        await conn.run_sync(_media_schema.METADATA.create_all)
        for _stmt in _pings_schema.ALTERS:
            await conn.execute(text(_stmt))

        # Persistent iMessage chat → conversation mapping. Stable across
        # listening-window expiry, restarts, days — so the same group chat
        # always lands in the same LangGraph thread.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS imessage_chat_conversations (
                chat_identifier VARCHAR(255) PRIMARY KEY,
                conversation_id VARCHAR NOT NULL,
                chat_name VARCHAR,
                is_group BOOLEAN DEFAULT false,
                last_active TIMESTAMPTZ DEFAULT NOW(),
                created_at TIMESTAMPTZ DEFAULT NOW()
            );
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_imessage_outgoing_sends_hash_time
            ON imessage_outgoing_sends(text_hash, sent_at);
        """))

        # Memory: tier system columns
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS tier VARCHAR DEFAULT 'observation';
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS reinforcement_count INTEGER DEFAULT 0;
        """))
        # Mind rebuild Phase 1 (2026-09-18): origin / about on every memory.
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS origin VARCHAR NOT NULL DEFAULT 'heard';
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS about VARCHAR NOT NULL DEFAULT 'owner';
        """))

        # Memory: honest usage signal (P1). used_count counts turns where the
        # memory actually reached the model's context, as distinct from
        # access_count which counts retrieval hits.
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS used_count INTEGER NOT NULL DEFAULT 0;
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMP;
        """))
        # honest counters — shown (any final context) beside cited.
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS shown_count INTEGER NOT NULL DEFAULT 0;
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS last_shown_at TIMESTAMP;
        """))
        # The night's tidy (2026-12-21): when a row was last read again.
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMP;
        """))

        # Memory: source attribution + confidence columns
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS source_type VARCHAR DEFAULT 'inferred';
        """))
        await conn.execute(text("""
            ALTER TABLE memories ADD COLUMN IF NOT EXISTS confidence FLOAT DEFAULT 0.5;
        """))

        # The first self-evolution went on 2026-09-12 (today's is
        # services/agents/evolve.py). Drop its tables
        # (wishlist_items is created by create_all above).
        await conn.execute(text("""
            DROP TABLE IF EXISTS evolution_proposals, dream_signature_cooldowns,
                                 evolution_config, evolution_history CASCADE;
        """))

        # The Graphiti/kuzu memory graph is gone (2026-10-25): the worker, its queue and the graph search tool.
        await conn.execute(text("DROP TABLE IF EXISTS graph_ingest_queue CASCADE;"))

        # The consolidation loop is gone (2026-10-25): its links, contradiction flags,
        # cycle metrics and config. Sleep reads the day's rows again now
        # (services/memory_tidy.py).
        await conn.execute(text("""
            DROP TABLE IF EXISTS memory_connections, memory_flags,
                                 consolidation_cycles, consolidation_config CASCADE;
        """))

        # The engine layer is gone (2026-09-18, mind rebuild Phase 8): the
        # per-turn "reply drafting context" engines, the ledgers, the
        # artifact/stakeholder/negotiation/scenario machinery and the folded
        # tables (relationship facts, preferences, decisions, watchpoints —
        # scripts/fold_*.py first). Batches B (dead), C (prompt-only) and D
        # (folded and wake-pack). Batch A (the heartbeat sub-engines): 
        # below.
        await conn.execute(text("""
            DROP TABLE IF EXISTS
                impact_alert_records,
                timeline_events,
                workflow_templates,
                runbook_records,
                workflow_state_records,
                commitment_records,
                deadline_records,
                assumption_tracking_records,
                stakeholder_awareness_records,
                preference_records,
                preference_contract_records,
                autonomy_audit_log,
                relationship_maintenance_logs,
                scenario_effects,
                artifact_revision_snapshots,
                artifact_change_events,
                impact_candidates,
                artifact_alignment_records,
                artifact_authority_records,
                artifact_fact_cards,
                artifact_deltas,
                playbook_templates,
                active_playbook_runs,
                dependency_edges,
                planned_work_blocks,
                capacity_pressure_events,
                cadence_records,
                evidence_gap_records,
                scenario_cases,
                episode_records,
                precedent_cases,
                commitment_patterns,
                commitment_outcomes,
                attention_items,
                human_capability_map,
                stakeholder_links,
                stakeholder_contexts,
                stakeholder_role_records,
                stakeholder_position_records,
                stakeholder_alignment_map,
                preference_policy_rules,
                constraint_ledger_records,
                objective_records,
                autonomy_policy,
                autonomy_policy_records,
                autonomy_actions,
                meeting_briefs,
                meeting_outcomes,
                risk_register_records,
                assumption_risk_register,
                experiment_records,
                fact_claims,
                claim_records,
                negotiation_states,
                negotiation_items,
                relationship_fact_graph,
                preference_memory_graph,
                decision_memories,
                watchpoint_records,
                workstreams,
                workstream_items,
                initiatives,
                initiative_links,
                commitments_ledger,
                commitment_ledger,
                outbound_commitment_ledger,
                inbound_obligation_records,
                unresolved_asks_ledger,
                open_question_resolver,
                outbound_ask_state,
                outbound_request_records,
                recurring_entity_dossiers,
                open_relationship_threads,
                push_entity_affinity,
                relationship_maintenance_profiles,
                proactive_outreach_candidates,
                watch_target_registry,
                external_signal_snapshots,
                external_signal_events,
                wakeup_ticks
            CASCADE;
        """))
        await drop_batch_a_tables(conn)

        # Heartbeat: migration for contact_name column
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS contact_name VARCHAR(255);
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS person_key VARCHAR(160);
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS display_label VARCHAR(255);
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS identity_provenance VARCHAR(80);
        """))

        # Migration: Remove server_default from memories.last_accessed
        # Null out last_accessed where it was auto-set to created_at (never actually accessed)
        await conn.execute(text("""
            ALTER TABLE memories ALTER COLUMN last_accessed DROP DEFAULT;
        """))
        await conn.execute(text("""
            UPDATE memories SET last_accessed = NULL
            WHERE last_accessed IS NOT NULL AND access_count = 0;
        """))

        # Heartbeat: indexes for efficient queries
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_heartbeat_events_source_id ON heartbeat_events(source_id);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_heartbeat_events_status ON heartbeat_events(triage_status)
            WHERE triage_status = 'pending';
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_heartbeat_events_created ON heartbeat_events(created_at DESC);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_heartbeat_events_person_key
            ON heartbeat_events(person_key);
        """))
        # D1+B — push dispatcher columns
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS notified_at TIMESTAMP;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS notification_batch_id VARCHAR;
        """))
        # D3 — push engagement feedback
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS user_acted_on_it BOOLEAN DEFAULT false;
        """))
        await conn.execute(text("""
            ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS user_acted_at TIMESTAMP;
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_heartbeat_events_unnotified
            ON heartbeat_events(sender, created_at)
            WHERE triage_status = 'escalated' AND notified_at IS NULL;
        """))
        await conn.execute(text("""
            ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS meeting_context_horizon_minutes INTEGER DEFAULT 60;
        """))
        await conn.execute(text("""
            ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS meeting_followthrough_minutes INTEGER DEFAULT 90;
        """))
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS contact_identity_aliases (
                alias_key VARCHAR(160) PRIMARY KEY,
                alias_type VARCHAR(40) NOT NULL,
                raw_identifier VARCHAR(255) NOT NULL,
                person_key VARCHAR(160) NOT NULL,
                display_label VARCHAR(255) NOT NULL,
                display_name_key VARCHAR(160),
                provenance VARCHAR(80) NOT NULL,
                source VARCHAR(50),
                chat_identifier VARCHAR(255),
                created_at TIMESTAMP DEFAULT now(),
                updated_at TIMESTAMP DEFAULT now()
            );
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_contact_identity_aliases_person_key
            ON contact_identity_aliases(person_key);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_contact_identity_aliases_display_name_key
            ON contact_identity_aliases(display_name_key);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_contact_identity_aliases_chat
            ON contact_identity_aliases(chat_identifier);
        """))

        # Memory enrichments: partial index for unconsumed enrichments per conversation
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_enrichments_conv_consumed
            ON memory_enrichments(conversation_id)
            WHERE consumed = false;
        """))

        # Email actions: indexes
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_email_actions_sender_domain ON email_actions(sender_domain);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_email_actions_created ON email_actions(created_at DESC);
        """))

        # Email sender prefs: indexes
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_email_sender_prefs_domain ON email_sender_prefs(sender_domain);
        """))

        # Email unsub queue: indexes
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_email_unsub_queue_domain ON email_unsub_queue(sender_domain);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_email_unsub_queue_status ON email_unsub_queue(status);
        """))

        # Usage events: index for per-provider time-range queries
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_usage_events_provider_created ON usage_events(provider, created_at);
        """))

        # Usage events: add cache token columns (idempotent migration)
        for col in ("cache_creation_tokens", "cache_read_tokens"):
            await conn.execute(text(f"""
                DO $$ BEGIN
                    ALTER TABLE usage_events ADD COLUMN {col} INTEGER DEFAULT 0;
                EXCEPTION WHEN duplicate_column THEN NULL;
                END $$;
            """))

        # Entity system: indexes
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_entities_name ON entities(name);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_entities_type ON entities(entity_type);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_entity_mentions_entity ON entity_mentions(entity_id);
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_entity_mentions_memory ON entity_mentions(memory_id);
        """))

        # Open loops: partial index for active loops
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_open_loops_active ON open_loops(status)
            WHERE status = 'open';
        """))
        for ddl in (
            "ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS dossier_enabled BOOLEAN DEFAULT true",
            "ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS dossier_min_acted_pushes INTEGER DEFAULT 2",
            "ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS dossier_min_inbound_threads INTEGER DEFAULT 3",
            "ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS dossier_window_days INTEGER DEFAULT 7",
            "ALTER TABLE proactive_config ADD COLUMN IF NOT EXISTS relationship_maintenance_enabled BOOLEAN DEFAULT true",
        ):
            await conn.execute(text(ddl))

        # Heartbeat responsiveness (2026-07-07): retry accounting + direct-channel config
        for ddl in (
            "ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS triage_attempts INTEGER DEFAULT 0",
            "ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS inbound_at TIMESTAMP",
            "ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS watch_until TIMESTAMP",
            "ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS acted_at TIMESTAMP",
            "ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS handled_by_owner_at TIMESTAMP",
            "CREATE INDEX IF NOT EXISTS ix_heartbeat_events_status_watch ON heartbeat_events(triage_status, watch_until)",
            "ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS layer3_async_enabled BOOLEAN DEFAULT false",
            "ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS mind_enabled BOOLEAN DEFAULT true",
            "ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS settle_window_seconds INTEGER DEFAULT 240",
            "ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS settle_window_present_seconds INTEGER DEFAULT 480",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS device_id VARCHAR(120)",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS device_name VARCHAR(120)",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS kind VARCHAR(20)",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP",
            "ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_owner_handles TEXT",
            "ALTER TABLE heartbeat_config ADD COLUMN IF NOT EXISTS imessage_event_triggered_triage BOOLEAN DEFAULT true",
            # 2026-09-12: "Snooze 1h" on a notification re-sends the ledger row once.
            "ALTER TABLE push_log ADD COLUMN IF NOT EXISTS snoozed_until TIMESTAMP",
            "ALTER TABLE push_log ADD COLUMN IF NOT EXISTS resent_at TIMESTAMP",
            # 2026-11-09: Edward for iPhone — APNs devices beside the Web Push
            # rows, the owner's per-device mute, and the transport on the ledger.
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS muted BOOLEAN",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS apns_topic VARCHAR(120)",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS apns_env VARCHAR(12)",
            "ALTER TABLE push_log ADD COLUMN IF NOT EXISTS transport VARCHAR(20)",
            # 2026-11-09: Live Activities — the phone's push-to-start token.
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS live_start_token VARCHAR(200)",
            "ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS live_start_token_at TIMESTAMP",
        ):
            await conn.execute(text(ddl))

        # --- noticing (2026-10-11) ---
        # The noticings table itself comes from create_all (NoticingModel);
        # its indexes and the note's dismissal stamp are added here. Additive
        # and idempotent; no memory row is touched.
        for ddl in (
            "CREATE INDEX IF NOT EXISTS idx_noticings_created ON noticings (created_at)",
            "CREATE INDEX IF NOT EXISTS idx_noticings_status_due ON noticings (status, due_at)",
            "CREATE INDEX IF NOT EXISTS idx_noticings_dedupe ON noticings (dedupe_key)",
            "CREATE INDEX IF NOT EXISTS idx_noticings_chat ON noticings (chat_identifier)",
            "CREATE INDEX IF NOT EXISTS idx_noticings_category_surfaced ON noticings (category, surfaced_at)",
            "ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS dismissed_at TIMESTAMP",
            # (2026-12-19): a note that resolved itself, and why.
            "ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMP",
            "ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS resolved_reason VARCHAR(16)",
            "ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS resolution VARCHAR(300)",
            # 2026-10-31: what Edward knows behind a misstatement / answerable.
            "ALTER TABLE noticings ADD COLUMN IF NOT EXISTS knowledge_json TEXT",
            # (2026-12-20): a noticing's chime-in, decided once per chat state.
            "ALTER TABLE noticings ADD COLUMN IF NOT EXISTS reply_state VARCHAR(64)",
            "ALTER TABLE noticings ADD COLUMN IF NOT EXISTS reply_outcome VARCHAR(16)",
            "ALTER TABLE noticings ADD COLUMN IF NOT EXISTS reply_considered_at TIMESTAMP",
        ):
            await conn.execute(text(ddl))

        # --- taint and approvals (2026-09-24) ---
        # Whether a turn read third-party text, and why (taint_service); the
        # pending_approvals table itself comes from create_all.
        for ddl in (
            "ALTER TABLE turn_log ADD COLUMN IF NOT EXISTS tainted BOOLEAN NOT NULL DEFAULT false",
            "ALTER TABLE turn_log ADD COLUMN IF NOT EXISTS taint_reason VARCHAR(80)",
        ):
            await conn.execute(text(ddl))

        # --- mind wake attempts (2026-09-24) ---
        # A failed or timed-out wake counts an attempt on each escalation it
        # was served; the third gives up on it (mind_service).
        for ddl in (
            "ALTER TABLE heartbeat_events ADD COLUMN IF NOT EXISTS mind_attempts INTEGER",
        ):
            await conn.execute(text(ddl))

        # --- provenance (2026-09-24) ---
        # memories.source_ref: where a memory came from (a JSON the
        # how_do_i_know tool reads back). Nullable; old rows say "not recorded".
        for ddl in (
            "ALTER TABLE memories ADD COLUMN IF NOT EXISTS source_ref TEXT",
        ):
            await conn.execute(text(ddl))

        # --- the stage (2026-09-28) ---
        # The host Mac's screen is one scene Edward writes on instead of a 6×4
        # tile grid, plus the lines he says there and the owner's hold on it. The
        # old layout columns stay: a stored layout is converted on read.
        for ddl in (
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS scene TEXT",
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS scene_why VARCHAR(300)",
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS scene_updated_at TIMESTAMP",
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS scene_updated_by VARCHAR(40)",
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS asked_at TIMESTAMP",
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS asked_until TIMESTAMP",
            "ALTER TABLE screen_state ADD COLUMN IF NOT EXISTS lines TEXT",
        ):
            await conn.execute(text(ddl))

        # --- his own loops watch what arrives (2026-11-11) ---
        await conn.execute(text("ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS watch_json TEXT"))
        # --- pursuit spend is counted (2026-12-19) ---
        await conn.execute(text("ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS look_share INTEGER"))
        # --- a watch that keeps matching nothing batches (2026-12-19) ---
        await conn.execute(text("ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS watch_churn_json TEXT"))
        # --- pursuits as goals: sources, counterparties, a ceiling, jobs ---
        for ddl in (
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS sources_json TEXT",
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS counterparties_json TEXT",
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS ceiling_usd DOUBLE PRECISION",
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS terms TEXT",
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS jobs_json TEXT",
            # --- what each owned script job last printed ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS job_runs_json TEXT",
            # --- goals of his own: NULL reads as the owner's ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS owner VARCHAR(16)",
            # --- a hunt's finds, on the owner's page (2026-12-20) ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS finds_json TEXT",
            # --- who closed it, and when the owner last heard ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS closed_by VARCHAR(16)",
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS last_told_at TIMESTAMP",
            # --- a pause with an end ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS resume_at TIMESTAMP",
            # --- the question that waits on the owner ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS waiting_json TEXT",
            # --- how often the owner wants to hear ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS updates TEXT",
            # --- what he does next ---
            "ALTER TABLE pursuits ADD COLUMN IF NOT EXISTS next_step TEXT",
            # --- the pursuit an update is about ---
            "ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS pursuit_id VARCHAR",
            "ALTER TABLE push_log ADD COLUMN IF NOT EXISTS pursuit_id VARCHAR",
            # --- a question is a card (2026-12-21) ---
            "ALTER TABLE edward_notes ADD COLUMN IF NOT EXISTS ask_json TEXT",
            "ALTER TABLE push_log ADD COLUMN IF NOT EXISTS note_id VARCHAR",
            "CREATE INDEX IF NOT EXISTS idx_push_log_note ON push_log (note_id)",
            # --- the wishlist's evidence ---
            "ALTER TABLE wishlist_items ADD COLUMN IF NOT EXISTS evidence_json TEXT",
            "ALTER TABLE wishlist_items ADD COLUMN IF NOT EXISTS roadmap_id VARCHAR(20)",
        ):
            await conn.execute(text(ddl))

        # --- the call tool (2026-12-20) ---
        for col, typ in (("reason", "TEXT"), ("source", "VARCHAR(40)"), ("wake_reason", "VARCHAR(40)"),
                         ("thought_id", "VARCHAR(64)"), ("asked_json", "TEXT"),
                         ("followup_event_id", "VARCHAR(64)"), ("followup_thought_id", "VARCHAR(64)"),
                         ("polled_at", "TIMESTAMP"),
                         # his review and the owner's verdict (2026-12-20)
                         ("goal_met", "BOOLEAN"), ("lesson", "TEXT"), ("reviewed_at", "TIMESTAMP"),
                         ("verdict", "VARCHAR(8)"), ("verdict_at", "TIMESTAMP"),
                         # the pursuit it was for
                         ("pursuit_id", "VARCHAR(36)"),
                         # closing the loop where it was asked (2026-12-21)
                         ("reported_at", "TIMESTAMP"), ("report_via", "VARCHAR(40)"),
                         # somebody rang him (2026-12-21); NULL = he placed it
                         ("direction", "VARCHAR(10)"),
                         # what he looked up while on the line (2026-12-21)
                         ("asks_json", "TEXT")):
            await conn.execute(text(f"ALTER TABLE calls ADD COLUMN IF NOT EXISTS {col} {typ}"))

        # --- the host Mac's presence row has a plain id ---
        await conn.execute(text(
            "UPDATE presence_beacons SET device_id = 'host-mac' WHERE device_id = 'mac-mini-backend' "
            "AND NOT EXISTS (SELECT 1 FROM presence_beacons b WHERE b.device_id = 'host-mac')"))
        await conn.execute(text("DELETE FROM presence_beacons WHERE device_id = 'mac-mini-backend'"))

        # --- where each widget card came from (2026-12-20) ---
        await conn.execute(text("ALTER TABLE widget_cards ADD COLUMN IF NOT EXISTS provenance TEXT"))

        # Skills guardrails (2026-07-05 mass-disable incident): audit every
        # enabled-flag flip at the Postgres level so writers that bypass the
        # app (raw SQL, other roles) are still recorded.
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS skills_audit (
                id SERIAL PRIMARY KEY,
                skill_id TEXT,
                old_enabled BOOLEAN,
                new_enabled BOOLEAN,
                application_name TEXT,
                changed_at TIMESTAMPTZ DEFAULT now()
            );
        """))
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_skills_audit_changed_at ON skills_audit(changed_at);
        """))
        await conn.execute(text("""
            CREATE OR REPLACE FUNCTION skills_enabled_audit_fn() RETURNS trigger AS $fn$
            BEGIN
                INSERT INTO skills_audit (skill_id, old_enabled, new_enabled, application_name)
                VALUES (NEW.id, OLD.enabled, NEW.enabled, current_setting('application_name', true));
                RETURN NEW;
            END
            $fn$ LANGUAGE plpgsql;
        """))
        await conn.execute(text("DROP TRIGGER IF EXISTS skills_enabled_audit ON skills"))
        await conn.execute(text("""
            CREATE TRIGGER skills_enabled_audit
            AFTER UPDATE OF enabled ON skills
            FOR EACH ROW
            WHEN (OLD.enabled IS DISTINCT FROM NEW.enabled)
            EXECUTE FUNCTION skills_enabled_audit_fn();
        """))

        # query_persistent_db write-guard: grants for the low-privilege
        # edward_llm role. The role itself is created out-of-band by an
        # operator (roles are cluster-global and `edward` lacks CREATEROLE);
        # until it exists the persistent-db tool runs in read-only degraded
        # mode.
        role_exists = (await conn.execute(text(
            f"SELECT 1 FROM pg_roles WHERE rolname = '{LLM_DB_ROLE}'"
        ))).scalar()
        if role_exists:
            schema_rows = await conn.execute(text(
                "SELECT schema_name FROM information_schema.schemata "
                "WHERE schema_name LIKE 'edward\\_db\\_%'"
            ))
            for (schema_name,) in schema_rows.fetchall():
                for stmt in llm_role_grant_statements(schema_name):
                    await conn.execute(text(stmt))

    # Create default settings if not exists
    async with async_session() as session:
        from sqlalchemy import select
        result = await session.execute(select(SettingsModel).where(SettingsModel.id == "default"))
        if not result.scalar_one_or_none():
            default_settings = SettingsModel(id="default")
            session.add(default_settings)
            await session.commit()

        # Create default heartbeat config if not exists
        result = await session.execute(select(HeartbeatConfigModel).where(HeartbeatConfigModel.id == "default"))
        if not result.scalar_one_or_none():
            default_config = HeartbeatConfigModel(id="default")
            session.add(default_config)
            await session.commit()

        # Create default proactive config if not exists
        result = await session.execute(select(ProactiveConfigModel).where(ProactiveConfigModel.id == "default"))
        if not result.scalar_one_or_none():
            default_proactive = ProactiveConfigModel(id="default")
            session.add(default_proactive)
            await session.commit()

async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session
