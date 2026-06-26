from prometheus_client import Counter, Histogram, Gauge, CollectorRegistry

# Use default registry (prometheus_fastapi_instrumentator handles exposition)

TOOL_CALLS = Counter(
    "agent_tool_calls_total",
    "Total tool invocations",
    ["tool", "user"],
)

TOOL_ERRORS = Counter(
    "agent_tool_errors_total",
    "Tool invocation errors",
    ["tool", "user"],
)

TOOL_LATENCY = Histogram(
    "agent_tool_latency_seconds",
    "Tool execution latency",
    ["tool"],
    buckets=[0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0],
)

AGENT_ITERATIONS = Counter(
    "agent_iterations_total",
    "Total plan->act->reflect cycles",
    ["user", "status"],   # status: complete | max_iter_exceeded | cancelled
)

HITL_APPROVALS = Counter(
    "agent_hitl_approvals_total",
    "Human-approved high-risk actions",
)

HITL_REJECTIONS = Counter(
    "agent_hitl_rejections_total",
    "Human-rejected high-risk actions",
)

HITL_PENDING = Gauge(
    "agent_hitl_pending",
    "Number of threads currently awaiting human approval",
)

ACTIVE_SESSIONS = Gauge(
    "agent_active_sessions",
    "Number of currently active agent sessions",
)

GRAPH_NODE_LATENCY = Histogram(
    "agent_node_latency_seconds",
    "LangGraph node execution latency",
    ["node"],
    buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0, 60.0],
)