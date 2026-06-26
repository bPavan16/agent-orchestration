from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_client import make_asgi_app
from starlette.routing import Mount


def setup_metrics(app: FastAPI) -> None:
    """
    Attach Prometheus metrics to FastAPI:
    - /metrics endpoint for Prometheus scrape
    - Auto-instruments all HTTP routes (latency, status codes, request sizes)
    """
    Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        excluded_handlers=["/health", "/metrics"],
    ).instrument(app).expose(app, endpoint="/metrics")