# Agent Orchestration System

A production-grade LangGraph agent with Plan -> Act -> Reflect cycles, Redis checkpointing, human-in-the-loop approval, local Docker sandboxing, and full observability.

---

## Architecture

```
                     ┌──────────────────────────────────┐
                     │        FastAPI HITL Server       │
                     │  POST /hitl/decide               │
                     │  GET  /hitl/pending/{thread_id}  │
                     │  GET  /metrics  (Prometheus)     │
                     └──────────────┬──────────────────┘
                                    │ aupdate_state()
                     ┌──────────────▼──────────────────┐
                     │       Redis (2 roles)            │
                     │  1. AsyncRedisSaver (checkpoints)│ ◀── LangGraph thread state
                     │  2. Session STM + rate limits    │ ◀── ToolRateLimiter
                     └──────────────┬──────────────────┘
                                    │
                     ┌──────────────▼──────────────────┐
                     │      LangGraph (Plan/Act/Reflect)│
                     │  interrupt() at await_human      │
                     │  Resumes on webhook POST         │
                     └──────────────┬──────────────────┘
                                    │
              ┌─────────────────────┼──────────────────────┐
              │                     │                      │
   ┌──────────▼──────┐  ┌──────────▼────────┐  ┌─────────▼──────────┐
   │   E2B Sandbox   │  │  Postgres (LTM)    │  │  LangSmith         │
   │  code execution │  │  episode memory    │  │  full trace/replay  │
   └─────────────────┘  └───────────────────┘  └────────────────────┘
                                    │
                     ┌──────────────▼──────────────────┐
                     │    Prometheus + Grafana          │
                     │  tool_calls, latency, HITL rate  │
                     │  active_sessions, node timing    │
                     └─────────────────────────────────┘

```

## LangGraph agent loop:

```
┌─────────────────────────────────────────────────────────────────┐
│                      LangGraph Agent Graph                      │
│                                                                 │
│   ┌──────────┐       ┌──────────┐       ┌──────────────────┐   │
│   │  PLAN    │──────▶│   ACT    │──────▶│    REFLECT       │   │
│   │          │       │          │       │                  │   │
│   │ Gemini   │       │ Gemini + │       │ Gemini           │   │
│   │ 2.0 Flash│       │ Tools    │       │ 2.0 Flash        │   │
│   └──────────┘       └──────────┘       └──────────────────┘   │
│        │                                         │             │
│        ▼                                         ▼             │
│   ┌─────────────────────┐              ┌──────────────────┐    │
│   │  await_human (HITL) │              │  Replan / End    │    │
│   │  interrupt() pauses │              │                  │    │
│   │  resumed via webhook│              └──────────────────┘    │
│   └─────────────────────┘                                      │
└─────────────────────────────────────────────────────────────────┘
          │                  │                    │
          ▼                  ▼                    ▼
    Redis (2 roles)    Postgres (LTM)       LangSmith
    ├─ Checkpointer    Episode memory       Trace every
    └─ STM + rate      Full-text search     node decision
       limits          over past tasks
          │
    MCP Tool Registry
    ├─ web_search      (Google CSE / DuckDuckGo fallback)
    ├─ read_file       (path-sandboxed)
    ├─ write_file      (path-sandboxed)
    ├─ http_request    (SSRF-protected)
    └─ execute_code    (local Docker sandbox)
```

---

## Features

- **Plan -> Act -> Reflect** agent loop with iteration guard and replanning
- **Gemini 2.0 Flash** as the LLM across all nodes
- **Human-in-the-loop** checkpoint for high-risk actions via FastAPI webhook
- **Redis checkpointer** (`langgraph-redis`) — graph state survives restarts, supports multiple workers
- **Redis short-term memory** — per-session step results with TTL
- **Postgres long-term memory** — full-text searchable episode history per user
- **MCP-compatible tool registry** — typed Pydantic schemas, OAuth token injection, per-user rate limiting
- **Local Docker sandbox** for code execution — no cloud dependency, network disabled, read-only filesystem
- **Prometheus + Grafana** observability — tool latency, HITL rates, active sessions, node timing
- **LangSmith tracing** — per-node spans with metadata
- **Structured logging** via `structlog`
- **`uv`** for dependency management and packaging

---

## Project Structure

```
agent-orchestration/
├── pyproject.toml
├── uv.lock
├── .env
├── .python-version
├── pyrightconfig.json
├── prometheus.yml
├── docker-compose.yml
├── Dockerfile
│
├── src/
│   └── agent/
│       ├── graph/
│       │   ├── state.py               # AgentState TypedDict
│       │   ├── builder.py             # Graph assembly + HITL node
│       │   ├── edges.py               # Conditional routing functions
│       │   └── nodes/
│       │       ├── plan.py            # Plan node
│       │       ├── act.py             # Act node
│       │       └── reflect.py         # Reflect node
│       │
│       ├── tools/
│       │   ├── registry.py            # MCP tool registry
│       │   ├── schemas.py             # Pydantic input schemas
│       │   ├── rate_limiter.py        # Per-user Redis sliding window
│       │   └── implementations/
│       │       ├── web_search.py      # Google CSE / DuckDuckGo
│       │       ├── file_ops.py        # Path-sandboxed file read/write
│       │       ├── http_request.py    # SSRF-protected HTTP client
│       │       └── code_exec.py       # Local Docker sandbox
│       │
│       ├── memory/
│       │   ├── short_term.py          # Redis session memory
│       │   └── long_term.py           # Postgres episode memory
│       │
│       ├── checkpoints/
│       │   └── redis_checkpointer.py  # AsyncRedisSaver setup
│       │
│       ├── hitl/
│       │   └── webhook.py             # FastAPI HITL server
│       │
│       ├── observability/
│       │   ├── metrics.py             # Prometheus counters/histograms
│       │   └── middleware.py          # FastAPI instrumentation
│       │
│       ├── tracing/
│       │   └── langsmith_tracer.py    # @trace_node decorator
│       │
│       └── main.py
│
└── scripts/
    └── init_db.py
```

---

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) — `curl -LsSf https://astral.sh/uv/install.sh | sh`
- Docker Desktop or `dockerd` running locally
- Redis 7+
- Postgres 16+

---

## Setup

### 1. Clone and install

```bash
git clone https://github.com/bPavan16/agent-orchestration
cd agent-orchestration

uv sync
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env`:

```env
# LLM
GOOGLE_API_KEY=AIza...

# Memory
REDIS_URL=redis://localhost:6379
POSTGRES_URL=postgresql://agent:agent_pass@localhost:5432/agent_db

# Tracing
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=ls__...
LANGCHAIN_PROJECT=agent-orchestration

# Web search (omit both to fall back to DuckDuckGo)
GOOGLE_CSE_API_KEY=AIza...
GOOGLE_CSE_ID=your_cse_id

# File sandbox
AGENT_WORKSPACE=/tmp/agent_workspace

# HITL server
HITL_PORT=8080
HITL_WEBHOOK_SECRET=your_secret_here

# Docker sandbox resource limits (optional overrides)
SANDBOX_MEM_LIMIT=128m
SANDBOX_CPU_QUOTA=50000
SANDBOX_PIDS_LIMIT=32
```

### 3. Start infrastructure

```bash
docker compose up redis postgres prometheus grafana -d
```

### 4. Init Postgres schema

```bash
uv run python scripts/init_db.py
```

### 5. Pre-pull sandbox images

```bash
docker pull python:3.12-slim
docker pull node:22-slim
```

---

## Running

### Run the agent (CLI)

```bash
uv run agent "Search for recent papers on LLM memory architectures and write a summary to /tmp/agent_workspace/summary.md"
```

### Start the HITL webhook server

```bash
uv run agent-server
```

Server starts at `http://localhost:8080`.

### Run everything via Docker Compose

```bash
docker compose up --build
```

---

## Human-in-the-Loop (HITL)

When the agent produces a **high-risk plan** (file writes, code execution, HTTP calls), the graph pauses and waits for human approval before executing.

### Check what's pending

```bash
curl http://localhost:8080/hitl/pending/{thread_id}
```

Response:
```json
{
  "thread_id": "abc-123",
  "status": "pending",
  "interrupt_payload": {
    "task": "Deploy updated service to production",
    "plan": ["Build Docker image", "Push to registry", "kubectl apply"],
    "risk_level": "high"
  }
}
```

### Approve

```bash
curl -X POST http://localhost:8080/hitl/decide \
  -H "Content-Type: application/json" \
  -d '{
    "thread_id": "abc-123",
    "session_id": "xyz-789",
    "approved": true,
    "reviewer_id": "pavan",
    "reason": "Verified plan looks correct"
  }'
```

### Reject

```bash
curl -X POST http://localhost:8080/hitl/decide \
  -H "Content-Type: application/json" \
  -d '{
    "thread_id": "abc-123",
    "session_id": "xyz-789",
    "approved": false,
    "reviewer_id": "pavan",
    "reason": "Production deploy needs change window approval first"
  }'
```

---

## Tools

| Tool | Description | Risk | Rate Limit |
|---|---|---|---|
| `web_search` | Google CSE or DuckDuckGo fallback | Low | 60/min |
| `read_file` | Read files within `AGENT_WORKSPACE` | Low | 60/min |
| `write_file` | Write files within `AGENT_WORKSPACE` | **High** | 20/min |
| `http_request` | SSRF-protected external HTTP | **High** | 30/min |
| `execute_code` | Python/JS in local Docker sandbox | **High** | 10/min |

Rate limits are per `(user_id, tool)` using a Redis sliding window. All limits are configurable in `tools/rate_limiter.py`.

---

## Observability

### Prometheus metrics

| Metric | Type | Labels |
|---|---|---|
| `agent_tool_calls_total` | Counter | `tool`, `user` |
| `agent_tool_errors_total` | Counter | `tool`, `user` |
| `agent_tool_latency_seconds` | Histogram | `tool` |
| `agent_node_latency_seconds` | Histogram | `node` |
| `agent_iterations_total` | Counter | `user`, `status` |
| `agent_hitl_approvals_total` | Counter | — |
| `agent_hitl_rejections_total` | Counter | — |
| `agent_hitl_pending` | Gauge | — |
| `agent_active_sessions` | Gauge | — |

### Dashboards

- **Prometheus:** `http://localhost:9090`
- **Grafana:** `http://localhost:3000` (admin / admin)
- **LangSmith:** `https://smith.langchain.com` — full trace replay per session

### Metrics endpoint

```bash
curl http://localhost:8080/metrics
```

---

## Memory

### Short-term (Redis)

Scoped per session, 2-hour TTL. Stores step results as each tool call completes. Cleared automatically when a task is marked complete.

### Long-term (Postgres)

Every completed reflect cycle writes an episode record:

```
user_id | session_id | task | plan | tool_results | reflection | is_complete | created_at
```

Future sessions retrieve relevant past episodes via Postgres full-text search over the `task` field, giving the agent context from prior work.

---

## Development

### Add a new tool

1. Add input schema to `tools/schemas.py`
2. Implement async function in `tools/implementations/your_tool.py`
3. Register in `tools/registry.py`:

```python
self.register("your_tool", your_fn, YourToolInput, "Description — HIGH RISK if applicable")
```

4. Add rate limit entry in `tools/rate_limiter.py` if non-default.

### Linting and type checking

```bash
uv run ruff check src/
uv run ruff format src/
uv run mypy src/
```

### Tests

```bash
uv run pytest
uv run pytest --cov=src/agent --cov-report=term-missing
```

---

## Production Hardening Checklist

- [ ] Replace `MemorySaver` with `AsyncRedisSaver` — already done
- [ ] Set `HITL_WEBHOOK_SECRET` and verify signatures on every `/hitl/decide` POST
- [ ] Run Docker sandbox with gVisor (`runtime: runsc`) for kernel-level isolation
- [ ] Mount Docker socket read-only or use Docker-in-Docker sidecar
- [ ] Add Postgres connection pooling (PgBouncer) for high concurrency
- [ ] Set `LANGCHAIN_TRACING_V2=true` and rotate LangSmith API key periodically
- [ ] Add alerting rules in Grafana for `agent_tool_errors_total` and `agent_hitl_pending`
- [ ] Rotate `GOOGLE_API_KEY` via Secret Manager (GCP/AWS) rather than `.env`
- [ ] Set `max_iterations` per user tier to control LLM cost

---

## Tech Stack

| Layer | Technology |
|---|---|
| Agent framework | LangGraph 0.2+ |
| LLM | Gemini 2.0 Flash (`langchain-google-genai`) |
| Checkpointing | `langgraph-redis` AsyncRedisSaver |
| Short-term memory | Redis 7 |
| Long-term memory | Postgres 16 (asyncpg) |
| Code sandbox | Local Docker (aiodocker) |
| API server | FastAPI + Uvicorn |
| Observability | Prometheus + Grafana + LangSmith |
| Logging | structlog |
| Package manager | uv |
| Linting / formatting | Ruff |
| Type checking | mypy (strict) |

---

<div id="footer" align="center">
  <p>made with ❤️ by bPavan16</p>
</div>

