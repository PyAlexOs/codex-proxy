"""Shared constants for upstream requests and log/error truncation."""

from typing import Final

_UPSTREAM_TIMEOUT_SECONDS: Final = 120
_MAX_UPSTREAM_ATTEMPTS: Final = 2

# Truncation limits for log lines and surfaced error detail — upstream bodies and
# SSE payloads can be large, so we cap what we log or echo back to callers.
_REQUEST_BODY_LOG_LIMIT: Final = 5000
_ERROR_TEXT_LOG_LIMIT: Final = 1000
_ERROR_DETAIL_LIMIT: Final = 500
_EVENT_DATA_LOG_LIMIT: Final = 1000
_SSE_DATA_LOG_LIMIT: Final = 200
_RETRIABLE_UPSTREAM_ERROR_CODES: Final = {18, 35, 52, 55, 56, 92}
_RETRIABLE_UPSTREAM_EVENT_MARKERS: Final = (
    "serviceunavailable",
    "service_unavailable",
    "api_connection_error",
    "connection error",
    "temporarily unavailable",
    "please retry",
    "an error occurred while processing your request",
)
