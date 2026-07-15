"""Retry utilities with exponential backoff, jitter, and smart error classification."""
import time
import asyncio
import functools
import logging
import random
from typing import Callable, TypeVar

from .blocked_page_classifier import classify_blocked_page, is_blocked

logger = logging.getLogger(__name__)
F = TypeVar("F", bound=Callable)


class PermanentError(Exception):
    """Raised when an error is classified as permanent and should not be retried."""
    pass


def is_permanent_error(exc: Exception) -> bool:
    """Determine if an exception represents a permanent failure that should not be retried."""
    if isinstance(exc, (PermanentError, SyntaxError, TypeError, KeyError)):
        return True

    exc_str = str(exc).lower()
    # Check for specific HTTP statuses that are permanent
    for status in ("400", "401", "404", "410", "http_400", "http_401", "http_404", "http_410"):
        if status in exc_str:
            return True

    # Check for explicit non-retryable reasons
    if any(keyword in exc_str for keyword in (
        "out of scope", "invalid url", "placeholder", "color_swatch", "category_not_mapped",
        "response_is_text",
    )):
        return True

    return False


def is_retryable_error(exc: Exception) -> bool:
    """Determine if an exception is transient/retryable (e.g. timeout, rate limit, 5xx)."""
    if is_permanent_error(exc):
        return False
    return True


def retry(max_attempts: int = 3, delay_seconds: float = 2.0, backoff: float = 2.0, jitter: float = 0.15):
    """Decorator: retry a sync function with exponential backoff and jitter."""
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            attempt = 0
            current_delay = delay_seconds
            while attempt < max_attempts:
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    if is_permanent_error(exc):
                        logger.warning("Permanent error in %s: %s. Aborting retries.", func.__name__, exc)
                        raise
                    attempt += 1
                    if attempt >= max_attempts:
                        raise
                    sleep_time = current_delay * (1.0 + random.uniform(-jitter, jitter))
                    sleep_time = max(0.1, sleep_time)
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                        attempt, max_attempts, func.__name__, exc, sleep_time,
                    )
                    time.sleep(sleep_time)
                    current_delay *= backoff
        return wrapper  # type: ignore[return-value]
    return decorator


def async_retry(max_attempts: int = 3, delay_seconds: float = 2.0, backoff: float = 2.0, jitter: float = 0.15):
    """Decorator: retry an async function with exponential backoff and jitter."""
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            attempt = 0
            current_delay = delay_seconds
            while attempt < max_attempts:
                try:
                    return await func(*args, **kwargs)
                except Exception as exc:
                    if is_permanent_error(exc):
                        logger.warning("Permanent error in %s: %s. Aborting retries.", func.__name__, exc)
                        raise
                    attempt += 1
                    if attempt >= max_attempts:
                        raise
                    sleep_time = current_delay * (1.0 + random.uniform(-jitter, jitter))
                    sleep_time = max(0.1, sleep_time)
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                        attempt, max_attempts, func.__name__, exc, sleep_time,
                    )
                    await asyncio.sleep(sleep_time)
                    current_delay *= backoff
        return wrapper
    return decorator
