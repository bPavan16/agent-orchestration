from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from redis.asyncio import ConnectionPool
import os


def create_redis_checkpointer() -> AsyncRedisSaver:
    """
    Production Redis checkpointer.
    - Persists LangGraph thread state across restarts
    - Supports concurrent workers (no in-process memory sharing)
    - Enables time-travel debugging via LangGraph Studio
    """
    pool = ConnectionPool.from_url(
        os.environ["REDIS_URL"],
        max_connections=20,
        decode_responses=False,  # checkpointer needs bytes
    )
    return AsyncRedisSaver(pool)


async def setup_checkpointer(checkpointer: AsyncRedisSaver) -> AsyncRedisSaver:
    """Must call once on startup to create Redis index structures."""
    await checkpointer.asetup()
    return checkpointer