from langchain_google_genai import ChatGoogleGenerativeAI  # changed
from langchain_core.messages import SystemMessage, HumanMessage
from agent.graph.state import AgentState
from agent.memory.short_term import RedisMemory
from agent.memory.long_term import PostgresMemory
from agent.tracing.langsmith_tracer import trace_node
import json

llm = ChatGoogleGenerativeAI(model="gemini-2.0-flash", temperature=0)  # changed

REFLECT_SYSTEM = """You are a reflection agent. Evaluate whether the task is complete and what to do next.

Output JSON:
{
  "is_complete": true|false,
  "reflection": "what happened and why",
  "next_action": "done|replan|continue",
  "failure_reason": "..." 
}
"""

@trace_node("reflect")
async def reflect_node(state: AgentState) -> dict:
    redis = RedisMemory()
    pg = PostgresMemory()

    messages = [
        SystemMessage(content=REFLECT_SYSTEM),
        HumanMessage(content=f"""
Task: {state['task']}

Plan:
{json.dumps(state['plan'], indent=2)}

Tool results:
{json.dumps(state['tool_results'], indent=2)}

Steps completed: {state['current_step_index']} / {len(state['plan'])}
""")
    ]

    response = await llm.ainvoke(messages)

    try:
        raw = response.content.strip().removeprefix("```json").removesuffix("```").strip()
        parsed = json.loads(raw)
        is_complete = parsed.get("is_complete", False)
        reflection = parsed.get("reflection", response.content)
        next_action = parsed.get("next_action", "continue")
    except Exception:
        is_complete = False
        reflection = response.content
        next_action = "continue"

    await pg.save_episode(
        user_id=state["user_id"],
        session_id=state["session_id"],
        task=state["task"],
        plan=state["plan"],
        tool_results=state["tool_results"],
        reflection=reflection,
        is_complete=is_complete,
    )

    if is_complete:
        await redis.clear_session(state["session_id"])

    return {
        "reflection": reflection,
        "is_task_complete": is_complete,
        "messages": [response],
        "plan": [] if next_action == "replan" else state["plan"],
    }