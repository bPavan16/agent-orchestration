from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from agent.graph.builder import build_graph
from agent.observability.metrics import HITL_APPROVALS, HITL_REJECTIONS
from agent.observability.middleware import setup_metrics
import structlog
import hmac
import hashlib
import os

log = structlog.get_logger()

app = FastAPI(title="Agent HITL Webhook", version="1.0.0")

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
setup_metrics(app)

# Shared graph instance (initialized at startup)
_graph = None


@app.on_event("startup")
async def startup():
    global _graph
    _graph = await build_graph()
    log.info("HITL webhook server ready")


# ── Request / Response models ───────────────────────────────────────────────

class HITLDecision(BaseModel):
    thread_id: str          # LangGraph thread_id to resume
    session_id: str
    approved: bool
    reason: str = ""
    reviewer_id: str        # who approved/rejected (audit trail)


class HITLStatus(BaseModel):
    thread_id: str
    status: str             # "pending" | "approved" | "rejected" | "not_found"
    interrupt_payload: dict | None = None


# ── Webhook signature verification ──────────────────────────────────────────

WEBHOOK_SECRET = os.environ.get("HITL_WEBHOOK_SECRET", "")


def verify_signature(
    payload: bytes,
    x_signature: str = Header(default=""),
) -> None:
    if not WEBHOOK_SECRET:
        return  # skip in dev
    expected = hmac.new(
        WEBHOOK_SECRET.encode(),
        payload,
        hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(f"sha256={expected}", x_signature):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")


# ── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/hitl/pending/{thread_id}", response_model=HITLStatus)
async def get_pending(thread_id: str):
    """
    Check if a thread is paused at a HITL interrupt.
    Used by reviewer UIs to fetch the pending plan.
    """
    config = {"configurable": {"thread_id": thread_id}}
    state = await _graph.aget_state(config)

    if state is None:
        return HITLStatus(thread_id=thread_id, status="not_found")

    # LangGraph stores interrupt payloads in state.tasks
    interrupts = [t for t in (state.tasks or []) if t.interrupts]
    if not interrupts:
        return HITLStatus(thread_id=thread_id, status="running")

    interrupt_data = interrupts[0].interrupts[0].value
    return HITLStatus(
        thread_id=thread_id,
        status="pending",
        interrupt_payload=interrupt_data,
    )


@app.post("/hitl/decide")
async def submit_decision(decision: HITLDecision):
    """
    Resume a paused graph thread with human approval or rejection.
    Called by Slack bot, internal dashboard, or any reviewer tool.
    """
    config = {"configurable": {"thread_id": decision.thread_id}}

    log.info(
        "hitl_decision",
        thread_id=decision.thread_id,
        approved=decision.approved,
        reviewer=decision.reviewer_id,
        reason=decision.reason,
    )

    # Inject human decision into graph state
    await _graph.aupdate_state(
        config,
        {
            "approved": decision.approved,
            "reason": decision.reason,
        },
        as_node="await_human",
    )

    # Resume graph execution
    final_state = None
    async for event in _graph.astream(None, config=config):
        for node_name, output in event.items():
            log.info("graph_resumed", node=node_name, thread_id=decision.thread_id)
        final_state = event

    if decision.approved:
        HITL_APPROVALS.inc()
    else:
        HITL_REJECTIONS.inc()

    return {
        "thread_id": decision.thread_id,
        "resumed": True,
        "approved": decision.approved,
        "reviewer_id": decision.reviewer_id,
    }


def start_server():
    import uvicorn
    uvicorn.run(
        "agent.hitl.webhook:app",
        host="0.0.0.0",
        port=int(os.environ.get("HITL_PORT", 8080)),
        reload=os.environ.get("ENV", "production") == "development",
        log_config=None,  # use structlog
    )