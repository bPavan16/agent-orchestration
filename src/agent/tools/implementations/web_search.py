import os
import httpx
from agent.tools.schemas import WebSearchInput
import structlog

log = structlog.get_logger()

SEARCH_URL = "https://www.googleapis.com/customsearch/v1"


async def web_search(query: str, max_results: int = 5, _auth_token: str | None = None) -> dict:
    """
    Google Custom Search API.
    Requires: GOOGLE_CSE_API_KEY and GOOGLE_CSE_ID in env.

    Fallback: if neither is set, uses DuckDuckGo instant answer API (no key needed,
    limited results — fine for dev).
    """
    api_key = os.environ.get("GOOGLE_CSE_API_KEY")
    cse_id = os.environ.get("GOOGLE_CSE_ID")

    if api_key and cse_id:
        return await _google_search(query, max_results, api_key, cse_id)
    else:
        log.warning("web_search_fallback", reason="GOOGLE_CSE_API_KEY or GOOGLE_CSE_ID not set")
        return await _ddg_search(query, max_results)


async def _google_search(query: str, max_results: int, api_key: str, cse_id: str) -> dict:
    params = {
        "key": api_key,
        "cx": cse_id,
        "q": query,
        "num": min(max_results, 10),  # Google CSE max is 10
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(SEARCH_URL, params=params)
        resp.raise_for_status()
        data = resp.json()

    items = data.get("items", [])
    results = [
        {
            "title": item.get("title"),
            "url": item.get("link"),
            "snippet": item.get("snippet"),
        }
        for item in items[:max_results]
    ]

    log.info("web_search_complete", engine="google", query=query, result_count=len(results))
    return {"query": query, "results": results, "engine": "google"}


async def _ddg_search(query: str, max_results: int) -> dict:
    """
    DuckDuckGo Instant Answer API — no key needed.
    Returns limited results; use only as dev fallback.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
        )
        resp.raise_for_status()
        data = resp.json()

    results = []

    # Abstract (top answer)
    if data.get("AbstractText"):
        results.append({
            "title": data.get("Heading", query),
            "url": data.get("AbstractURL", ""),
            "snippet": data["AbstractText"],
        })

    # Related topics
    for topic in data.get("RelatedTopics", [])[:max_results - 1]:
        if isinstance(topic, dict) and topic.get("Text"):
            results.append({
                "title": topic.get("Text", "")[:60],
                "url": topic.get("FirstURL", ""),
                "snippet": topic.get("Text", ""),
            })

    log.info("web_search_complete", engine="ddg", query=query, result_count=len(results))
    return {"query": query, "results": results, "engine": "duckduckgo_instant"}