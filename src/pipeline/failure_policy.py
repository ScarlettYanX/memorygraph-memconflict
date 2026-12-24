import re

def route(reason):
    message = str(reason).lower()
    if any(term in message for term in ("max_output_tokens", "context length", "context_length", "maximum context", "http 413")):
        return "split"
    if re.search(r"http 5\d\d\b", message) or any(term in message for term in ("transport_error","timeout", "timed out", "urlerror", "connectionreset", "connection refused", "remotedisconnected", "brokenpipe")):
        return "retry"
    return "skip"
