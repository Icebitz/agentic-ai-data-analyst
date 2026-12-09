from __future__ import annotations

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter


def bounded_retry(*exc_types: type[BaseException], attempts: int = 3, max_wait: float = 8.0):
    """Retry transient failures with bounded exponential backoff + jitter."""
    return retry(
        retry=retry_if_exception_type(exc_types),
        stop=stop_after_attempt(attempts),
        wait=wait_exponential_jitter(multiplier=0.5, max=max_wait),
        reraise=True,
    )
