"""Gemini API error classification and secret redaction for Jarvis V12 Public Demo."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


def redact_secrets(text: Any) -> str:
    """Scrub API keys or bearer tokens from logs and error messages."""
    s = str(text if text is not None else "")
    s = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED_KEY]", s)
    s = re.sub(r"(?i)([?&](?:key|api_key|apikey|access_token)=)[^&\s\"']+", r"\1[REDACTED]", s)
    s = re.sub(r"(?i)(x-goog-api-key[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+", r"\1[REDACTED]", s)
    s = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{16,}", r"\1[REDACTED]", s)
    return s


@dataclass(frozen=True)
class ClassifiedError:
    cls: str
    retryable: bool
    try_next_model: bool
    message: str


def classify_live_error(err: Any) -> ClassifiedError:
    """Classify a Gemini Live or REST API error safely with secret redaction."""
    raw = redact_secrets(getattr(err, "message", None) or str(err))
    code = 0
    for attr in ("code", "status_code", "status"):
        v = getattr(err, attr, None)
        try:
            if v is not None and int(v) > 0:
                code = int(v)
                break
        except (TypeError, ValueError):
            continue
    t = raw.lower()

    def mk(cls: str, retryable: bool, try_next: bool, msg: str) -> ClassifiedError:
        return ClassifiedError(cls=cls, retryable=retryable, try_next_model=try_next, message=redact_secrets(msg))

    if re.search(r"no_api_key|api key (is )?(missing|required)", t):
        return mk("no_api_key", False, False, "No Gemini API key is configured. Add it in Settings.")
    if code == 401 or re.search(r"api key not valid|invalid api key|api_key_invalid|unauthenticated|key expired|key_invalid", t):
        return mk("invalid_api_key", False, False, "Google rejected the API key (invalid, expired, or restricted). Check Settings.")
    if code == 429 or re.search(r"resource_exhausted|quota|rate limit|too many requests", t):
        return mk("quota_or_rate_limit", True, False, "Gemini quota or rate limit was reached. Please wait and try again.")
    if code == 404 or re.search(r"(model|models/[^ ]*) (is )?(not found|not supported)|not found for api version|unsupported model|is not found", t):
        return mk("model_not_found", False, True, "This Gemini model is not available for your key or region.")
    if code == 403 or re.search(r"permission_denied|permission denied|not allowed|billing|region|location is not supported", t):
        return mk("permission_denied", False, False, "Google denied access (permission, billing, or region).")
    if code in (1007, 1008) or re.search(r"invalid argument|unsupported|not supported for|bidigeneratecontent", t):
        return mk("unsupported_config", False, True, "Gemini rejected the session configuration for this model.")
    if re.search(r"timeout|timed out|etimedout", t):
        return mk("timeout", True, False, "Timed out communicating with Gemini.")
    if re.search(r"enotfound|econnrefused|econnreset|getaddrinfo|connection (refused|reset|closed)|network|socket|ssl|certificate|name resolution|unreachable|fetch failed", t):
        return mk("network", True, False, "Network problem reaching Google (offline, proxy, firewall, or SSL).")
    if re.search(r"session.*(limit|duration|expired)|go_away|goaway|15 minutes", t):
        return mk("session_limit", False, False, "The Live session reached Google's duration limit; start a new one.")
    return mk("unknown", False, False, raw[:220] or "Unknown Gemini error.")
