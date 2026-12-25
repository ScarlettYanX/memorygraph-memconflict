import re

# Deterministic parse/format/validation failures: no retry, no split.
# Context overflow / output truncation: split in half, never retry unchanged.
# Network / 5xx / timeout: retry unchanged up to 2 times with backoff.
_RETRY_TERMS = ("transport_error", "timeout", "timed out", "urlerror",
                "connectionreset", "connection refused", "remotedisconnected",
                "brokenpipe")
_SPLIT_TERMS = ("max_output_tokens", "context length", "context_length",
                "maximum context", "http 413")


def route(reason):
    message = str(reason).lower()
    if any(term in message for term in _SPLIT_TERMS):
        return "split"
    if re.search(r"http 5\d\d\b", message) or any(term in message for term in _RETRY_TERMS):
        return "retry"
    return "skip"
