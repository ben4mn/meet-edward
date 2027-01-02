"""One turn, as the loops open it, for tests that call a tool's body."""

from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def turn(message="", *, source="chat", conversation_id="conv-turn", owner_asked=True):
    """The ledger's record, its thread and its policy."""
    from services import turn_ledger
    from services.graph.tools import set_current_conversation_id
    from services.toolset import policy as P

    set_current_conversation_id(conversation_id)
    rec = turn_ledger.begin_turn(conversation_id=conversation_id, source=source, model=None, message=message)
    try:
        with P.policy_scope(P.TurnPolicy(source=source, owner_asked=owner_asked, may_reach_people=True,
                                         may_push=True)):
            yield rec
    finally:
        turn_ledger.end_turn(rec, "completed")


async def promise(what, owner="edward", **ref):
    from services.commitment_service import create_commitment
    from services.provenance_service import parse_source_ref, turn_source_ref

    return await create_commitment(what, owner=owner,
                                   source_ref={**parse_source_ref(turn_source_ref("extraction")), **ref})
