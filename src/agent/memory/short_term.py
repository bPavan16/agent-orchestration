import redis.asyncio as aioredis
import json
import os
from datetime import timedelta


class RedisMemory:
    TTL = timedelta(hours=2)  # session context expires after 2h

    def __init__(self):
        self.client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)

    async def get_session_context(self, session_id: str) -> str | None:
        raw = await self.client.get(f"session:{session_id}:context")
        return raw

    async def append_step_result(
        self, session_id: str, step: str, tool: str, result: dict
    ):
        key = f"session:{session_id}:steps"
        entry = json.dumps({"step": step, "tool": tool, "result": result})
        await self.client.rpush(key, entry)
        await self.client.expire(key, int(self.TTL.total_seconds()))

    async def get_all_step_results(self, session_id: str) -> list[dict]:
        key = f"session:{session_id}:steps"
        raw_list = await self.client.lrange(key, 0, -1)
        return [json.loads(r) for r in raw_list]

    async def set_session_context(self, session_id: str, context: str):
        await self.client.set(
            f"session:{session_id}:context",
            context,
            ex=int(self.TTL.total_seconds())
        )

    async def clear_session(self, session_id: str):
        keys = await self.client.keys(f"session:{session_id}:*")
        if keys:
            await self.client.delete(*keys)