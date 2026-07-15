"""Request pacing and rate-limiting utilities.

Implements per-domain throttling, random delays, and exponential backoff
for blocked/rate-limited responses.
"""
import asyncio
import random
import time
from typing import Optional

_last_domain_access: dict[str, float] = {}


def _domain_from_url(url: str) -> Optional[str]:
    """Extract hostname from URL."""
    try:
        from urllib.parse import urlparse
        return urlparse(url).hostname
    except Exception:
        return None


async def pace_request(
    url: str,
    min_delay_ms: int = 1200,
    max_delay_ms: int = 2500,
    same_domain_delay_ms: int = 2500,
) -> None:
    """Apply pacing delay before making a request.

    Adds a random delay plus enforces minimum spacing between
    requests to the same domain.
    """
    if min_delay_ms > 0 or max_delay_ms > 0:
        delay_s = random.uniform(min_delay_ms / 1000.0, max(min_delay_ms, max_delay_ms) / 1000.0)
        await asyncio.sleep(delay_s)

    domain = _domain_from_url(url)
    if not domain:
        return

    now = time.time()
    last_access = _last_domain_access.get(domain, 0)
    wait_s = max(0, last_access + (same_domain_delay_ms / 1000.0) - now)
    if wait_s > 0:
        await asyncio.sleep(wait_s)
    _last_domain_access[domain] = time.time()


async def random_delay(min_ms: int = 750, max_ms: int = 2500) -> None:
    """Sleep for a random duration between min_ms and max_ms."""
    delay_s = random.uniform(min_ms / 1000.0, max_ms / 1000.0)
    await asyncio.sleep(delay_s)


async def backoff_for_blocked(
    status: str,
    retry_count: int,
    rate_limit_backoff_ms: int = 8000,
    access_denied_backoff_ms: int = 5000,
    empty_response_backoff_ms: int = 3000,
) -> None:
    """Apply exponential backoff based on blocked page status."""
    if status == "rate_limited":
        base = rate_limit_backoff_ms
    elif status == "access_denied":
        base = access_denied_backoff_ms
    elif status == "empty_response":
        base = empty_response_backoff_ms
    else:
        return

    exponent = min(max(retry_count, 0), 4)
    jitter = random.randint(0, max(500, base))
    total_ms = base * (2 ** exponent) + jitter
    await asyncio.sleep(total_ms / 1000.0)


def reset_pacing() -> None:
    """Reset all pacing state (useful between test runs)."""
    _last_domain_access.clear()
