"""Error types, and ONE place that decides what to do about an error: retry, skip, or stop.

transient = might work if we wait and try again (network blip, rate limit, Ollama busy)
permanent = trying again will not help for THIS email (bad output, email deleted)
fatal     = stop the whole run (Google sign-in broken, Ollama/Google unreachable for a while)
"""
import httpx
import ollama
from google.auth.exceptions import RefreshError
from google.auth.exceptions import TransportError as GoogleTransportError
from googleapiclient.errors import HttpError


class FatalError(Exception):
    """Stop the whole run: continuing would only repeat the same failure for every email."""


class AgentFailed(Exception):
    """An agent ran, but its answer was unusable (e.g. the model never returned valid JSON)."""


def classify_error(error: Exception) -> str:
    """Return 'transient', 'permanent' or 'fatal'."""
    if isinstance(error, (FatalError, RefreshError)):
        return "fatal"
    if isinstance(error, HttpError):
        status = int(error.resp.status)
        if status == 401:
            return "fatal"                       # sign-in expired or revoked
        if status == 403:                        # quota/rate-limit is temporary, anything else is not
            # Google puts the reason in the response body ("rateLimitExceeded", "userRateLimitExceeded"...)
            text = f"{error} {(error.content or b'').decode('utf-8', 'ignore')}".lower().replace(" ", "")
            return "transient" if "ratelimit" in text or "quota" in text else "fatal"
        if status in (408, 429) or status >= 500:
            return "transient"
        return "permanent"                       # 404 (email deleted), 400 (bad request), ...
    if isinstance(error, ollama.ResponseError):
        return "transient" if error.status_code >= 500 else "permanent"
    if isinstance(error, (ConnectionError, TimeoutError, httpx.TransportError, GoogleTransportError)):
        return "transient"
    return "permanent"
