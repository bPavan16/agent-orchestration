from typing import Annotated, Any, Literal
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    # Conversation messages (append-only via reducer)
    messages: Annotated[list[BaseMessage], add_messages]

    # Current execution cycle
    session_id: str
    user_id: str
    task: str

    # Plan node output
    plan: list[str]               # ordered steps
    current_step_index: int

    # Act node output
    tool_calls: list[dict]        # history of tool calls this cycle
    tool_results: list[dict]

    # Reflect node output
    reflection: str
    is_task_complete: bool
    needs_human_approval: bool    # trigger HITL
    risk_level: Literal["low", "medium", "high"]

    # Iteration guard
    iteration_count: int
    max_iterations: int

    # Memory refs
    retrieved_context: str        # injected from Redis/Postgres
    error: str | None