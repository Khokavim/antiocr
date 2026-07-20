import asyncio

import pytest

from app.store import MemoryStore, RoundAlreadyStreamed, RoundMissing


def test_round_claim_and_consumption_are_single_use():
    async def scenario():
        store = MemoryStore()
        state = {"stream_claimed": False, "started_at_ms": None, "deadline_ms": None}
        await store.create_round("round-1", state, 30)
        claimed = await store.claim_round("round-1", 30)
        assert claimed["stream_claimed"] is True
        with pytest.raises(RoundAlreadyStreamed):
            await store.claim_round("round-1", 30)
        started = await store.start_round("round-1", 12_000, 30)
        assert started["deadline_ms"] - started["started_at_ms"] == 12_000
        await store.consume_round("round-1")
        with pytest.raises(RoundMissing):
            await store.consume_round("round-1")

    asyncio.run(scenario())
