"""Retry utilities with exponential backoff, jitter, and smart error classification.

Enhanced features (all backward-compatible — new kwargs are optional):
* ``retry_on_http_codes`` — retry when exception message contains listed HTTP codes
* ``retry_on_captcha`` / ``retry_on_blocked`` — retry on bot-detection events
* ``on_retry_callback`` — hook called before each retry (e.g. rotate browser)
* ``max_delay_seconds`` — cap on exponential backoff growth
"""
import time
import asyncio
import functools
import logging
import random
from typing import Callable, Optional, TypeVar

from .blocked_page_classifier import classify_blocked_page, is_blocked, BLOCKED_CAPTCHA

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


def _should_retry_for_http_code(exc: Exception, codes: list[int]) -> bool:
    """Check if the exception message contains any of the given HTTP status codes."""
    if not codes:
        return False
    exc_str = str(exc)
    for code in codes:
        if str(code) in exc_str or f"HTTP_{code}" in exc_str:
            return True
    return False


def _should_retry_for_blocked(exc: Exception, *, captcha: bool, blocked: bool) -> bool:
    """Check if the exception represents a captcha or blocked-page event."""
    exc_str = str(exc).lower()

    if captcha and any(kw in exc_str for kw in (
        "captcha", "recaptcha", "hcaptcha", "turnstile",
        BLOCKED_CAPTCHA,
    )):
        return True

    if blocked and any(kw in exc_str for kw in (
        "blocked", "access_denied", "rate_limited", "ip_blocked",
        "cloudflare", "akamai", "perimeterx",
    )):
        return True

    return False


def retry(
    max_attempts: int = 3,
    delay_seconds: float = 2.0,
    backoff: float = 2.0,
    jitter: float = 0.15,
    # --- Enhanced parameters (all optional, backward-compatible) ---
    retry_on_http_codes: Optional[list[int]] = None,
    retry_on_captcha: bool = False,
    retry_on_blocked: bool = False,
    on_retry_callback: Optional[Callable] = None,
    max_delay_seconds: Optional[float] = None,
):
    """Decorator: retry a sync function with exponential backoff and jitter.

    Parameters
    ----------
    max_attempts:
        Maximum number of attempts before giving up.
    delay_seconds:
        Initial delay between retries.
    backoff:
        Multiplier applied to delay after each retry.
    jitter:
        Random jitter factor (±jitter * delay).
    retry_on_http_codes:
        List of HTTP status codes that trigger a retry (e.g. [429, 502, 503]).
    retry_on_captcha:
        Retry when the exception indicates a CAPTCHA challenge.
    retry_on_blocked:
        Retry when the exception indicates the page was blocked.
    on_retry_callback:
        Callable invoked before each retry with ``(attempt, exception)`` args.
        Use for side-effects like rotating browser contexts.
    max_delay_seconds:
        Maximum delay cap (prevents unbounded exponential growth).
    """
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

                    # Enhanced: check if this specific error type should be retried
                    should_retry = is_retryable_error(exc)
                    if retry_on_http_codes and _should_retry_for_http_code(exc, retry_on_http_codes):
                        should_retry = True
                    if (retry_on_captcha or retry_on_blocked) and _should_retry_for_blocked(
                        exc, captcha=retry_on_captcha, blocked=retry_on_blocked
                    ):
                        should_retry = True

                    attempt += 1
                    if attempt >= max_attempts or not should_retry:
                        raise

                    # Enhanced: invoke retry callback (e.g. rotate browser)
                    if on_retry_callback:
                        try:
                            on_retry_callback(attempt, exc)
                        except Exception as cb_err:
                            logger.warning("Retry callback failed: %s", cb_err)

                    sleep_time = current_delay * (1.0 + random.uniform(-jitter, jitter))
                    sleep_time = max(0.1, sleep_time)
                    if max_delay_seconds is not None:
                        sleep_time = min(sleep_time, max_delay_seconds)
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                        attempt, max_attempts, func.__name__, exc, sleep_time,
                    )
                    time.sleep(sleep_time)
                    current_delay *= backoff
        return wrapper  # type: ignore[return-value]
    return decorator


def async_retry(
    max_attempts: int = 3,
    delay_seconds: float = 2.0,
    backoff: float = 2.0,
    jitter: float = 0.15,
    # --- Enhanced parameters (all optional, backward-compatible) ---
    retry_on_http_codes: Optional[list[int]] = None,
    retry_on_captcha: bool = False,
    retry_on_blocked: bool = False,
    on_retry_callback: Optional[Callable] = None,
    max_delay_seconds: Optional[float] = None,
):
    """Decorator: retry an async function with exponential backoff and jitter.

    Same parameters as ``retry()`` but for async functions.
    The ``on_retry_callback`` may be either sync or async.
    """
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

                    should_retry = is_retryable_error(exc)
                    if retry_on_http_codes and _should_retry_for_http_code(exc, retry_on_http_codes):
                        should_retry = True
                    if (retry_on_captcha or retry_on_blocked) and _should_retry_for_blocked(
                        exc, captcha=retry_on_captcha, blocked=retry_on_blocked
                    ):
                        should_retry = True

                    attempt += 1
                    if attempt >= max_attempts or not should_retry:
                        raise

                    # Invoke retry callback (supports both sync and async)
                    if on_retry_callback:
                        try:
                            result = on_retry_callback(attempt, exc)
                            if asyncio.iscoroutine(result):
                                await result
                        except Exception as cb_err:
                            logger.warning("Retry callback failed: %s", cb_err)

                    sleep_time = current_delay * (1.0 + random.uniform(-jitter, jitter))
                    sleep_time = max(0.1, sleep_time)
                    if max_delay_seconds is not None:
                        sleep_time = min(sleep_time, max_delay_seconds)
                    logger.warning(
                        "Attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                        attempt, max_attempts, func.__name__, exc, sleep_time,
                    )
                    await asyncio.sleep(sleep_time)
                    current_delay *= backoff
        return wrapper
    return decorator
