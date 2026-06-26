import redis.asyncio as aioredis
import time
import os
from fastapi import HTTPException


class ToolRateLimiter:
    """
    Sliding window rate limiter per (user_id, tool_name).
    Uses Redis sorted sets: O(log N) per check.

    Limits (configurable via env):
      - Default: 60 calls/min per tool per user
      - Code execution: 10 calls/min (expensive + risky)
      - HTTP requests: 30 calls/min
    """

    LIMITS: dict[str, tuple[int, int]] = {
        # tool_name: (max_calls, window_seconds)
        "default":       (60,  60),
        "execute_code":  (10,  60),
        "http_request":  (30,  60),
        "write_file":    (20,  60),
    }

    def __init__(self):
        self.client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)

    def _get_limit(self, tool_name: str) -> tuple[int, int]:
        return self.LIMITS.get(tool_name, self.LIMITS["default"])

    async def check_and_increment(self, user_id: str, tool_name: str) -> dict:
        max_calls, window = self._get_limit(tool_name)
        key = f"ratelimit:{user_id}:{tool_name}"
        now = time.time()
        window_start = now - window

        pipe = self.client.pipeline()
        # Remove expired entries
        pipe.zremrangebyscore(key, 0, window_start)
        # Count remaining
        pipe.zcard(key)
        # Add current call
        pipe.zadd(key, {str(now): now})
        # Set expiry
        pipe.expire(key, window + 10)
        results = await pipe.execute()

        current_count = results[1]  # before adding current

        if current_count >= max_calls:
            raise HTTPException(
                status_code=429,
                detail={
                    "error": "rate_limit_exceeded",
                    "tool": tool_name,
                    "limit": max_calls,
                    "window_seconds": window,
                    "retry_after": int(window_start + window - now) + 1,
                }
            )

        return {
            "allowed": True,
            "remaining": max_calls - current_count - 1,
            "limit": max_calls,
        }