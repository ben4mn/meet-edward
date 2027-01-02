"""His own open promises in one list, and closed in one go."""

from __future__ import annotations

from tests.turns import promise, turn


async def _rows(model_name: str):
    from sqlalchemy import select

    from services import database

    async with database.async_session() as s:
        return list((await s.execute(select(getattr(database, model_name)))).scalars().all())


async def test_all_his_open_promises_in_one_list_and_closed_in_one_go(clean_db):
    from services.toolset.memory import memory_impl

    with turn():
        ids = [await promise(w) for w in ("Send Ellis the photos from Saturday", "Water the plants",
                                          "Find out when the library shuts")]
        owners = await promise("Renew the car's registration", owner="owner")
    listed = await memory_impl(action="search", kind="promises")
    assert all(i in listed for i in ids) and owners not in listed
    assert "3 open" in listed
    said = await memory_impl(action="close", id=", ".join(ids[:2]), outcome="dropped: long past")
    assert "Closed" in said or "closed" in said
    assert sorted(r.status for r in await _rows("CommitmentModel") if r.owner == "edward") == [
        "dropped", "dropped", "open"], "kept as rows, none deleted"
    only = await memory_impl(action="search", kind="promises", query="library")
    assert ids[2] in only and owners not in only
