import asyncio
import json
import time
from abc import ABC, abstractmethod
from typing import Any

from redis.asyncio import Redis


class RoundMissing(Exception):
    pass


class RoundNotStarted(Exception):
    pass


class RoundAlreadyStreamed(Exception):
    pass


class StateStore(ABC):
    @abstractmethod
    async def create_round(
        self, round_id: str, state: dict[str, Any], ttl: int
    ) -> None: ...

    @abstractmethod
    async def get_round(self, round_id: str) -> dict[str, Any]: ...

    @abstractmethod
    async def claim_round(self, round_id: str, ttl: int) -> dict[str, Any]: ...

    @abstractmethod
    async def start_round(
        self, round_id: str, duration_ms: int, ttl: int
    ) -> dict[str, Any]: ...

    @abstractmethod
    async def consume_round(self, round_id: str) -> dict[str, Any]: ...

    @abstractmethod
    async def allow(self, key: str, limit: int, window_seconds: int) -> bool: ...

    @abstractmethod
    async def close(self) -> None: ...


class MemoryStore(StateStore):
    """Single-process development/test store. Never use it across workers."""

    def __init__(self) -> None:
        self._rounds: dict[str, tuple[dict[str, Any], float]] = {}
        self._limits: dict[str, tuple[int, float]] = {}
        self._lock = asyncio.Lock()

    async def create_round(
        self, round_id: str, state: dict[str, Any], ttl: int
    ) -> None:
        async with self._lock:
            self._rounds[round_id] = (state.copy(), time.time() + ttl)

    async def get_round(self, round_id: str) -> dict[str, Any]:
        async with self._lock:
            entry = self._rounds.get(round_id)
            if not entry or entry[1] < time.time():
                self._rounds.pop(round_id, None)
                raise RoundMissing
            return entry[0].copy()

    async def claim_round(self, round_id: str, ttl: int) -> dict[str, Any]:
        async with self._lock:
            entry = self._rounds.get(round_id)
            if not entry or entry[1] < time.time():
                self._rounds.pop(round_id, None)
                raise RoundMissing
            state = entry[0]
            if state.get("stream_claimed"):
                raise RoundAlreadyStreamed
            state["stream_claimed"] = True
            self._rounds[round_id] = (state, time.time() + ttl)
            return state.copy()

    async def start_round(
        self, round_id: str, duration_ms: int, ttl: int
    ) -> dict[str, Any]:
        async with self._lock:
            entry = self._rounds.get(round_id)
            if not entry or entry[1] < time.time():
                self._rounds.pop(round_id, None)
                raise RoundMissing
            state = entry[0]
            if state.get("started_at_ms") is None:
                now_ms = int(time.time() * 1000)
                state["started_at_ms"] = now_ms
                state["deadline_ms"] = now_ms + duration_ms
            self._rounds[round_id] = (state, time.time() + ttl)
            return state.copy()

    async def consume_round(self, round_id: str) -> dict[str, Any]:
        async with self._lock:
            entry = self._rounds.get(round_id)
            if not entry or entry[1] < time.time():
                self._rounds.pop(round_id, None)
                raise RoundMissing
            if entry[0].get("started_at_ms") is None:
                raise RoundNotStarted
            self._rounds.pop(round_id, None)
            return entry[0].copy()

    async def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        async with self._lock:
            now = time.time()
            count, expires = self._limits.get(key, (0, now + window_seconds))
            if expires <= now:
                count, expires = 0, now + window_seconds
            count += 1
            self._limits[key] = (count, expires)
            return count <= limit

    async def close(self) -> None:
        return None


START_SCRIPT = """
local raw = redis.call('GET', KEYS[1])
if not raw then return nil end
local state = cjson.decode(raw)
if state['started_at_ms'] == cjson.null or state['started_at_ms'] == nil then
  state['started_at_ms'] = tonumber(ARGV[1])
  state['deadline_ms'] = tonumber(ARGV[1]) + tonumber(ARGV[2])
end
local updated = cjson.encode(state)
redis.call('SET', KEYS[1], updated, 'EX', tonumber(ARGV[3]))
return updated
"""

CLAIM_SCRIPT = """
local raw = redis.call('GET', KEYS[1])
if not raw then return nil end
local state = cjson.decode(raw)
if state['stream_claimed'] == true then return '__CLAIMED__' end
state['stream_claimed'] = true
local updated = cjson.encode(state)
redis.call('SET', KEYS[1], updated, 'EX', tonumber(ARGV[1]))
return updated
"""

CONSUME_SCRIPT = """
local raw = redis.call('GET', KEYS[1])
if not raw then return nil end
local state = cjson.decode(raw)
if state['started_at_ms'] == cjson.null or state['started_at_ms'] == nil then return '__NOT_STARTED__' end
redis.call('DEL', KEYS[1])
return raw
"""

RATE_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1])) end
return count
"""


class RedisStore(StateStore):
    def __init__(self, url: str) -> None:
        self.redis = Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=3
        )

    async def ping(self) -> None:
        await self.redis.ping()

    def _round_key(self, round_id: str) -> str:
        return f"trivia:round:{round_id}"

    async def create_round(
        self, round_id: str, state: dict[str, Any], ttl: int
    ) -> None:
        await self.redis.set(
            self._round_key(round_id), json.dumps(state, separators=(",", ":")), ex=ttl
        )

    async def get_round(self, round_id: str) -> dict[str, Any]:
        raw = await self.redis.get(self._round_key(round_id))
        if raw is None:
            raise RoundMissing
        return json.loads(raw)

    async def claim_round(self, round_id: str, ttl: int) -> dict[str, Any]:
        raw = await self.redis.eval(CLAIM_SCRIPT, 1, self._round_key(round_id), ttl)
        if raw is None:
            raise RoundMissing
        if raw == "__CLAIMED__":
            raise RoundAlreadyStreamed
        return json.loads(raw)

    async def start_round(
        self, round_id: str, duration_ms: int, ttl: int
    ) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        raw = await self.redis.eval(
            START_SCRIPT, 1, self._round_key(round_id), now_ms, duration_ms, ttl
        )
        if raw is None:
            raise RoundMissing
        return json.loads(raw)

    async def consume_round(self, round_id: str) -> dict[str, Any]:
        raw = await self.redis.eval(CONSUME_SCRIPT, 1, self._round_key(round_id))
        if raw is None:
            raise RoundMissing
        if raw == "__NOT_STARTED__":
            raise RoundNotStarted
        return json.loads(raw)

    async def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        count = await self.redis.eval(
            RATE_SCRIPT, 1, f"trivia:limit:{key}", window_seconds
        )
        return int(count) <= limit

    async def close(self) -> None:
        await self.redis.aclose()
