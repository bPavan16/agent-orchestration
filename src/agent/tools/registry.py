from langchain_core.tools import StructuredTool
from agent.tools.schemas import (
    WebSearchInput, FileReadInput, FileWriteInput,
    CodeExecutionInput, HTTPRequestInput
)
from agent.tools.rate_limiter import ToolRateLimiter
from agent.tools.implementations.web_search import web_search
from agent.tools.implementations.file_ops import read_file, write_file
from agent.tools.implementations.code_exec import execute_code
from agent.tools.implementations.http_request import http_request
from agent.observability.metrics import TOOL_CALLS, TOOL_ERRORS, TOOL_LATENCY
import structlog
import time
import functools

log = structlog.get_logger()


class MCPToolRegistry:
    """
    Central tool registry with:
    - Typed Pydantic schemas (MCP-compatible JSON schema export)
    - Per-user rate limiting
    - OAuth token injection per tool
    - Prometheus instrumentation
    - Structured error logging
    """

    # Tools that accept an auth token injected from user context
    OAUTH_TOOLS = {"http_request", "web_search"}

    def __init__(self, user_id: str = "anonymous", auth_tokens: dict[str, str] | None = None):
        self.user_id = user_id
        self.auth_tokens = auth_tokens or {}  # tool_name -> bearer token
        self.rate_limiter = ToolRateLimiter()
        self._tools: dict[str, StructuredTool] = {}
        self._register_defaults()

    def _wrap_with_middleware(self, name: str, fn):
        """Wraps tool fn with rate limiting, auth injection, metrics, logging."""
        @functools.wraps(fn)
        async def wrapped(**kwargs):
            # 1. Rate limit check
            await self.rate_limiter.check_and_increment(self.user_id, name)

            # 2. OAuth token injection
            if name in self.OAUTH_TOOLS and name in self.auth_tokens:
                kwargs["_auth_token"] = self.auth_tokens[name]

            # 3. Metrics + execution
            TOOL_CALLS.labels(tool=name, user=self.user_id).inc()
            start = time.perf_counter()

            try:
                result = await fn(**kwargs)
                return result
            except Exception as e:
                TOOL_ERRORS.labels(tool=name, user=self.user_id).inc()
                log.error("tool_error", tool=name, user=self.user_id, error=str(e))
                raise
            finally:
                elapsed = time.perf_counter() - start
                TOOL_LATENCY.labels(tool=name).observe(elapsed)
                log.info("tool_call", tool=name, user=self.user_id, duration_ms=round(elapsed * 1000, 2))

        return wrapped

    def _register_defaults(self):
        self.register("web_search",   web_search,    WebSearchInput,    "Search the web for information")
        self.register("read_file",    read_file,     FileReadInput,     "Read contents of a file from disk")
        self.register("write_file",   write_file,    FileWriteInput,    "Write or append content to a file — HIGH RISK")
        self.register("execute_code", execute_code,  CodeExecutionInput,"Execute code in an isolated E2B sandbox — HIGH RISK")
        self.register("http_request", http_request,  HTTPRequestInput,  "Make an HTTP request to an external URL — HIGH RISK")

    def register(self, name: str, fn, schema: type, description: str):
        wrapped = self._wrap_with_middleware(name, fn)
        tool = StructuredTool.from_function(
            coroutine=wrapped,
            name=name,
            description=description,
            args_schema=schema,
        )
        self._tools[name] = tool

    def get_tool(self, name: str) -> StructuredTool | None:
        return self._tools.get(name)

    def get_langchain_tools(self) -> list[StructuredTool]:
        return list(self._tools.values())

    def export_mcp_schema(self) -> list[dict]:
        """Export all tools as MCP-compatible JSON schema manifest."""
        return [
            {
                "name": name,
                "description": t.description,
                "inputSchema": {
                    "type": "object",
                    **t.args_schema.model_json_schema(),
                },
            }
            for name, t in self._tools.items()
        ]