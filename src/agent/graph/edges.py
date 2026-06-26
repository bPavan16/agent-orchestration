from graph.state import AgentState


def route_after_plan(state: AgentState) -> str:
    """After planning: check if human approval needed."""
    if state.get("needs_human_approval") and state.get("risk_level") == "high":
        return "await_human"
    return "act"


def route_after_act(state: AgentState) -> str:
    """After acting: check if all steps done."""
    plan = state.get("plan", [])
    idx = state.get("current_step_index", 0)
    if idx >= len(plan):
        return "reflect"
    return "act"  # continue executing steps


def route_after_reflect(state: AgentState) -> str:
    """After reflecting: done, replan, or guard against infinite loops."""
    if state.get("is_task_complete"):
        return "end"
    if state.get("iteration_count", 0) >= state.get("max_iterations", 5):
        return "end"
    if not state.get("plan"):  # plan was cleared for replanning
        return "plan"
    return "end"