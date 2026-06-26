from langchain_google_genai import ChatGoogleGenerativeAI  # changed
from langchain_core.messages import SystemMessage, HumanMessage
from agent.graph.state import AgentState
from agent.memory.short_term import RedisMemory
from agent.memory.long_term import PostgresMemory
from agent.tracing.langsmith_tracer import trace_node
import json

llm = ChatGoogleGenerativeAI(model="gemini-2.0-flash", temperature=0)  # changed

PLAN_SYSTEM = """You are a planning agent. Given a task and relevant context, produce a numbered list of concrete steps to complete it.

Rules:
- Each step must be atomic and executable
- Mark steps that require external actions (file writes, HTTP calls, code execution) as HIGH_RISK
- Output valid JSON: {"steps": ["step1", ...], "risk_level": "low|medium|high"}
- risk_level is HIGH if any step touches production systems, executes code, or modifies external state
"""

@trace_node("plan")
async def plan_node(state: AgentState) -> dict:
    redis = RedisMemory()
    pg = PostgresMemory()

    recent_context = await redis.get_session_context(state["session_id"])
    long_term = await pg.retrieve_relevant_memory(
        user_id=state["user_id"],
        task=state["task"],
        limit=5
    )

    context_block = f"""
Short-term context:
{recent_context or 'None'}

Long-term memory:
{long_term or 'None'}
"""

    messages = [
        SystemMessage(content=PLAN_SYSTEM),
        HumanMessage(content=f"Task: {state['task']}\n\nContext:\n{context_block}")
    ]

    response = await llm.ainvoke(messages)

    try:
        # Gemini sometimes wraps JSON in markdown fences — strip them
        raw = response.content.strip().removeprefix("```json").removesuffix("```").strip()
        parsed = json.loads(raw)
        steps = parsed["steps"]
        risk_level = parsed.get("risk_level", "low")
    except Exception:
        steps = [response.content]
        risk_level = "low"

    return {
        "plan": steps,
        "current_step_index": 0,
        "risk_level": risk_level,
        "needs_human_approval": risk_level == "high",
        "retrieved_context": context_block,
        "messages": [response],
        "iteration_count": state.get("iteration_count", 0) + 1,
    }