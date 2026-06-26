import functools
import time
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree
from agent.observability.metrics import GRAPH_NODE_LATENCY
import structlog

log = structlog.get_logger()


def trace_node(node_name: str):
    """
    Decorator for LangGraph nodes:
    - LangSmith trace span per node
    - Prometheus latency histogram
    - Structured log on entry/exit
    """
    def decorator(fn):
        @functools.wraps(fn)
        @traceable(name=f"node:{node_name}", run_type="chain")
        async def wrapper(state, *args, **kwargs):
            run = get_current_run_tree()
            if run:
                run.add_metadata({
                    "session_id": state.get("session_id"),
                    "user_id": state.get("user_id"),
                    "iteration": state.get("iteration_count"),
                    "risk_level": state.get("risk_level"),
                    "step_index": state.get("current_step_index"),
                    "task": state.get("task", "")[:200],
                })

            log.info("node_start", node=node_name, session=state.get("session_id"))
            start = time.perf_counter()

            try:
                result = await fn(state, *args, **kwargs)
                return result
            except Exception as e:
                log.error("node_error", node=node_name, error=str(e), session=state.get("session_id"))
                if run:
                    run.add_metadata({"error": str(e)})
                raise
            finally:
                elapsed = time.perf_counter() - start
                GRAPH_NODE_LATENCY.labels(node=node_name).observe(elapsed)
                log.info("node_end", node=node_name, duration_ms=round(elapsed * 1000, 2))

        return wrapper
    return decorator