import httpx
from agent.tools.schemas import HTTPRequestInput
import structlog
import os
import ipaddress
import socket
from urllib.parse import urlparse

log = structlog.get_logger()

# Block internal/private network ranges — prevents SSRF attacks
BLOCKED_HOSTS = {
    "localhost",
    "metadata.google.internal",        # GCP metadata
    "169.254.169.254",                  # AWS/Azure metadata
    "100.100.100.200",                  # Alibaba metadata
}

TIMEOUT_MAX = int(os.environ.get("HTTP_TOOL_MAX_TIMEOUT", "30"))
RESPONSE_SIZE_LIMIT = 5 * 1024 * 1024  # 5MB


def _assert_safe_url(url: str) -> None:
    """
    Block SSRF vectors:
    - Private IP ranges (10.x, 172.16.x, 192.168.x, 127.x)
    - Cloud metadata endpoints
    - Non-http(s) schemes
    """
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Scheme '{parsed.scheme}' not allowed. Only http/https.")

    hostname = parsed.hostname or ""

    if hostname in BLOCKED_HOSTS:
        raise ValueError(f"Host '{hostname}' is blocked.")

    # Resolve to IP and check if private
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(hostname))
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"Requests to private/internal IPs are blocked (resolved: {ip})")
    except socket.gaierror:
        raise ValueError(f"Could not resolve hostname: '{hostname}'")


async def http_request(
    url: str,
    method: str = "GET",
    headers: dict | None = None,
    body: dict | None = None,
    timeout_seconds: int = 10,
    _auth_token: str | None = None,  # injected by registry if configured
) -> dict:
    """
    Make an HTTP request to an external URL.
    - SSRF protection: blocks private IP ranges and metadata endpoints
    - Response size capped at 5MB
    - Auth token injected from user context if available
    """
    _assert_safe_url(url)

    headers = headers or {}
    timeout_seconds = min(timeout_seconds, TIMEOUT_MAX)

    # Inject bearer token if provided by registry OAuth injection
    if _auth_token:
        headers["Authorization"] = f"Bearer {_auth_token}"

    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        follow_redirects=True,
        max_redirects=3,
    ) as client:
        request_kwargs: dict = {
            "url": url,
            "headers": headers,
        }
        if body and method in ("POST", "PUT", "PATCH"):
            request_kwargs["json"] = body

        response = await client.request(method, **request_kwargs)

    # Cap response body size
    content = response.text
    truncated = False
    if len(content.encode()) > RESPONSE_SIZE_LIMIT:
        content = content[: RESPONSE_SIZE_LIMIT // 2]
        truncated = True

    log.info(
        "http_request_complete",
        url=url,
        method=method,
        status=response.status_code,
        truncated=truncated,
    )

    return {
        "success": response.is_success,
        "status_code": response.status_code,
        "headers": dict(response.headers),
        "body": content,
        "truncated": truncated,
        "url": str(response.url),  # final URL after redirects
    }