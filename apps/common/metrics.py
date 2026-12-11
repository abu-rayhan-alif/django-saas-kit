"""Prometheus HTTP metrics (prometheus_client).

Mounted at ``GET /metrics/`` (unauthenticated). Request counts and latency
are updated by ``PrometheusMiddleware`` when ``PROMETHEUS_ENABLED`` is True.
"""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

# Normalize paths to limit metric cardinality (UUIDs → placeholder).
_PATH_UUID = __import__("re").compile(
    r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    __import__("re").IGNORECASE,
)

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)


def normalize_path(path: str) -> str:
    if not path:
        return "/"
    normalized = _PATH_UUID.sub("/{id}", path)
    if len(normalized) > 128:
        return normalized[:128]
    return normalized


def metrics_payload() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST