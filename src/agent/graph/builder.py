from langgraph.graph import StateGraph, END
from agent.checkpoints.redis_checkpointer import create_redis_checkpointer, setup_checkpointer
from agent.graph.state import AgentState
from agent.graph.nodes.plan import plan_node
from agent.graph.nodes.act import act_node
from agent.graph.nodes.reflect import reflect_node
from agent.graph.edges import route_after_plan, route_after_act, route_after_reflect
from langgraph.types import interrupt


async def human_approval_node(state: AgentState) -> dict:
    """
    HITL checkpoint node.
    Graph pauses here; resumes only after /hitl/approve or /hitl/reject webhook call.
    interrupt() serializes payload into Redis via checkpointer automatically.
    """
    user_decision = interrupt({
        "session_id": state["session_id"],
        "task": state["task"],
        "plan": state["plan"],
        "risk_level": state["risk_level"],
        "message": "High-risk plan requires human approval before execution.",
    })

    if user_decision.get("approved"):
        return {"needs_human_approval": False}

    return {
        "is_task_complete": True,
        "reflection": f"Task rejected by human reviewer. Reason: {user_decision.get('reason', 'none given')}",
    }


async def build_graph():
    """Build and return compiled LangGraph with Redis checkpointer."""
    checkpointer = create_redis_checkpointer()
    await setup_checkpointer(checkpointer)

    builder = StateGraph(AgentState)

    builder.add_node("plan", plan_node)
    builder.add_node("act", act_node)
    builder.add_node("reflect", reflect_node)
    builder.add_node("await_human", human_approval_node)

    builder.set_entry_point("plan")

    builder.add_conditional_edges("plan", route_after_plan, {
        "await_human": "await_human",
        "act": "act",
    })

    builder.add_edge("await_human", "act")

    builder.add_conditional_edges("act", route_after_act, {
        "act": "act",
        "reflect": "reflect",
    })

    builder.add_conditional_edges("reflect", route_after_reflect, {
        "plan": "plan",
        "end": END,
    })

    return builder.compile(
        checkpointer=checkpointer,
        interrupt_before=["await_human"],
    )