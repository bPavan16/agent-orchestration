import asyncpg
import json
import os
from datetime import datetime


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS agent_episodes (
    id SERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    task TEXT NOT NULL,
    plan JSONB NOT NULL,
    tool_results JSONB NOT NULL,
    reflection TEXT,
    is_complete BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_episodes_user ON agent_episodes(user_id);
CREATE INDEX IF NOT EXISTS idx_episodes_task ON agent_episodes USING GIN (to_tsvector('english', task));
"""


class PostgresMemory:
    def __init__(self):
        self.dsn = os.environ["POSTGRES_URL"]

    async def _conn(self):
        return await asyncpg.connect(self.dsn)

    async def init_schema(self):
        conn = await self._conn()
        await conn.execute(CREATE_TABLE)
        await conn.close()

    async def save_episode(
        self,
        user_id: str,
        session_id: str,
        task: str,
        plan: list,
        tool_results: list,
        reflection: str,
        is_complete: bool,
    ):
        conn = await self._conn()
        await conn.execute(
            """
            INSERT INTO agent_episodes (user_id, session_id, task, plan, tool_results, reflection, is_complete)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            """,
            user_id, session_id, task,
            json.dumps(plan),
            json.dumps(tool_results),
            reflection,
            is_complete,
        )
        await conn.close()

    async def retrieve_relevant_memory(
        self, user_id: str, task: str, limit: int = 5
    ) -> str:
        """Full-text search over past tasks for this user."""
        conn = await self._conn()
        rows = await conn.fetch(
            """
            SELECT task, reflection, is_complete, created_at
            FROM agent_episodes
            WHERE user_id = $1
              AND to_tsvector('english', task) @@ plainto_tsquery('english', $2)
            ORDER BY created_at DESC
            LIMIT $3
            """,
            user_id, task, limit
        )
        await conn.close()

        if not rows:
            return ""

        lines = []
        for r in rows:
            status = "✓" if r["is_complete"] else "✗"
            lines.append(
                f"[{status}] {r['created_at'].date()} | Task: {r['task']} | Reflection: {r['reflection']}"
            )
        return "\n".join(lines)