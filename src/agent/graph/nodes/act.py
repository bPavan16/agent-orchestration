from langchain_google_genai import ChatGoogleGenerativeAI  # changed
from langchain_core.messages import SystemMessage, HumanMessage
from agent.graph.state import AgentState
from agent.tools.registry import MCPToolRegistry
from agent.memory.short_term import RedisMemory
from agent.tracing.langsmith_tracer import trace_node
import json

llm = ChatGoogleGenerativeAI(model="gemini-2.0-flash", temperature=0)  # changed

ACT_SYSTEM = """You are an execution agent. Execute the current step using the available tools.
- Call exactly the right tool for the step
- Do not hallucinate tool names or parameters
- If the step cannot be done with available tools, respond with {"error": "no_tool_available", "step": "<step>"}
"""

@trace_node("act")
async def act_node(state: AgentState) -> dict:
    registry = MCPToolRegistry(user_id=state["user_id"])
    redis = RedisMemory()

    tools = registry.get_langchain_tools()
    llm_with_tools = llm.bind_tools(tools)  # Gemini supports bind_tools identically

    current_step = state["plan"][state["current_step_index"]]

    messages = [
        SystemMessage(content=ACT_SYSTEM),
        HumanMessage(content=f"Execute this step: {current_step}\n\nFull plan for context:\n{json.dumps(state['plan'], indent=2)}")
    ]

    response = await llm_with_tools.ainvoke(messages)

    tool_calls_made = []
    tool_results = []

    if response.tool_calls:
        for tc in response.tool_calls:
            tool = registry.get_tool(tc["name"])
            if tool is None:
                result = {"error": f"Tool {tc['name']} not found"}
            else:
                try:
                    result = await tool.arun(tc["args"])
                except Exception as e:
                    result = {"error": str(e)}

            tool_calls_made.append({"tool": tc["name"], "args": tc["args"], "step": current_step})
            tool_results.append({"tool": tc["name"], "result": result, "step": current_step})

            await redis.append_step_result(
                session_id=state["session_id"],
                step=current_step,
                tool=tc["name"],
                result=result,
            )

    return {
        "tool_calls": state.get("tool_calls", []) + tool_calls_made,
        "tool_results": state.get("tool_results", []) + tool_results,
        "current_step_index": state["current_step_index"] + 1,
        "messages": [response],
        "error": None,
    }