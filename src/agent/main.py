import asyncio
import uuid
import os
import structlog
from dotenv import load_dotenv

load_dotenv()

from agent.graph.builder import build_graph
from agent.memory.long_term import PostgresMemory
from agent.observability.metrics import AGENT_ITERATIONS, ACTIVE_SESSIONS

log = structlog.get_logger()


async def run_agent(
    task: str,
    user_id: str = "default",
    auth_tokens: dict[str, str] | None = None,
    max_iterations: int = 5,
) -> dict:
    pg = PostgresMemory()
    await pg.init_schema()

    graph = await build_graph()
    session_id = str(uuid.uuid4())
    thread_id = str(uuid.uuid4())

    initial_state = {
        "messages": [],
        "session_id": session_id,
        "user_id": user_id,
        "task": task,
        "plan": [],
        "current_step_index": 0,
        "tool_calls": [],
        "tool_results": [],
        "reflection": "",
        "is_task_complete": False,
        "needs_human_approval": False,
        "risk_level": "low",
        "iteration_count": 0,
        "max_iterations": max_iterations,
        "retrieved_context": "",
        "error": None,
    }

    config = {"configurable": {"thread_id": thread_id}}

    log.info("agent_start", session_id=session_id, user_id=user_id, task=task[:100])
    ACTIVE_SESSIONS.inc()

    try:
        async for event in graph.astream(initial_state, config=config):
            for node_name, output in event.items():
                log.debug("node_output", node=node_name, keys=list(output.keys()) if isinstance(output, dict) else [])

            if "__interrupt__" in event:
                interrupt_data = event["__interrupt__"][0].value
                log.info(
                    "hitl_interrupt",
                    thread_id=thread_id,
                    session_id=session_id,
                    risk_level=interrupt_data.get("risk_level"),
                )
                # In production: send Slack/PagerDuty/email notification here
                # Graph is paused in Redis — resume via POST /hitl/decide
                return {
                    "status": "awaiting_human_approval",
                    "thread_id": thread_id,
                    "session_id": session_id,
                    "interrupt_payload": interrupt_data,
                    "resume_endpoint": "POST /hitl/decide",
                }

        final_state = await graph.aget_state(config)
        is_complete = final_state.values.get("is_task_complete", False)
        AGENT_ITERATIONS.labels(
            user=user_id,
            status="complete" if is_complete else "max_iter_exceeded"
        ).inc()

        log.info("agent_complete", session_id=session_id, is_complete=is_complete)
        return {
            "status": "complete" if is_complete else "max_iterations_reached",
            "thread_id": thread_id,
            "session_id": session_id,
            "reflection": final_state.values.get("reflection", ""),
            "is_task_complete": is_complete,
        }

    except Exception as e:
        log.error("agent_error", session_id=session_id, error=str(e))
        raise
    finally:
        ACTIVE_SESSIONS.dec()


def cli():
    import sys
    task = " ".join(sys.argv[1:]) or "Search for recent AI agent papers and summarize them"
    asyncio.run(run_agent(task=task, user_id="cli-user"))