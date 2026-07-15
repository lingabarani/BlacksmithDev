"""Retry utilities with exponential backoff and blocked-page awareness."""
import time
import asyncio
import functools
import logging
from typing import Callable, TypeVar

from .blocked_page_classifier import classify_blocked_page, is_blocked

logger = logging.getLogger(__name__)
F = TypeVar("F", bound=Callable)


def retry(max_attempts: int = 3, delay_seconds: float = 2.0, backoff: float = 2.0):
    """Decorator: retry a sync function with exponential backoff."""
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            attempt = 0
            current_delay = delay_seconds
            while attempt < max_attempts:
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    attempt += 1
                    if attempt >= max_attempts:
                        raise
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                        attempt, max_attempts, func.__name__, exc, current_delay,
                    )
                    time.sleep(current_delay)
                    current_delay *= backoff
        return wrapper  # type: ignore[return-value]
    return decorator


def async_retry(max_attempts: int = 3, delay_seconds: float = 2.0, backoff: float = 2.0):
    """Decorator: retry an async function with exponential backoff."""
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            attempt = 0
            current_delay = delay_seconds
            while attempt < max_attempts:
                try:
                    return await func(*args, **kwargs)
                except Exception as exc:
                    attempt += 1
                    if attempt >= max_attempts:
                        raise
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                        attempt, max_attempts, func.__name__, exc, current_delay,
                    )
                    await asyncio.sleep(current_delay)
                    current_delay *= backoff
        return wrapper
    return decorator
