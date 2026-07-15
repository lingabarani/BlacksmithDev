"""Blocked page classifier.

Detects when a portal has blocked the scraper via CAPTCHA, rate limiting,
IP blocking, or other anti-bot measures.
"""
import re
from typing import Optional

from .portal_config import PortalConfig

# Status values returned by classifier
BLOCKED_NONE = "none"
BLOCKED_CAPTCHA = "captcha"
BLOCKED_RATE_LIMITED = "rate_limited"
BLOCKED_ACCESS_DENIED = "access_denied"
BLOCKED_EMPTY_RESPONSE = "empty_response"
BLOCKED_IP_BLOCKED = "ip_blocked"

_CAPTCHA_PATTERNS = re.compile(
    r"(captcha|recaptcha|hcaptcha|cloudflare|challenge|"
    r"verify you are human|prove you're not a robot|"
    r"please complete the security check|"
    r"checking your browser|just a moment|"
    r"one more step|attention required)",
    re.IGNORECASE,
)

_RATE_LIMIT_PATTERNS = re.compile(
    r"(rate limit|too many requests|throttled|"
    r"slow down|try again later|429)",
    re.IGNORECASE,
)

_ACCESS_DENIED_PATTERNS = re.compile(
    r"(access denied|forbidden|403|"
    r"you don't have permission|not authorized|"
    r"blocked|akamai|edgesuite|"
    r"automated access|bot detected)",
    re.IGNORECASE,
)


def classify_blocked_page(
    http_status: int = 0,
    body_snippet: str = "",
    final_url: str = "",
    portal: Optional[PortalConfig] = None,
) -> str:
    """Classify a response as blocked or not.

    Args:
        http_status: HTTP response status code.
        body_snippet: First ~500 chars of response body or error message.
        final_url: The URL after any redirects.
        portal: Portal config for custom blocked indicators.

    Returns:
        One of: "none", "captcha", "rate_limited", "access_denied",
        "empty_response", "ip_blocked".
    """
    # Check HTTP status first
    if http_status == 429:
        return BLOCKED_RATE_LIMITED
    if http_status == 403:
        return BLOCKED_ACCESS_DENIED
    if http_status == 503:
        # 503 can be captcha challenge or rate limit
        if _CAPTCHA_PATTERNS.search(body_snippet):
            return BLOCKED_CAPTCHA
        return BLOCKED_RATE_LIMITED

    # Empty response
    if http_status == 200 and not body_snippet.strip():
        return BLOCKED_EMPTY_RESPONSE

    # Check body content
    combined = f"{body_snippet} {final_url}"

    if _CAPTCHA_PATTERNS.search(combined):
        return BLOCKED_CAPTCHA
    if _RATE_LIMIT_PATTERNS.search(combined):
        return BLOCKED_RATE_LIMITED
    if _ACCESS_DENIED_PATTERNS.search(combined):
        return BLOCKED_ACCESS_DENIED

    # Check portal-specific indicators
    if portal and portal.blocked_page_indicators:
        lower_combined = combined.lower()
        for indicator in portal.blocked_page_indicators:
            if indicator.lower() in lower_combined:
                return BLOCKED_ACCESS_DENIED

    return BLOCKED_NONE


def is_blocked(status: str) -> bool:
    """Check if a classification result indicates the page was blocked."""
    return status != BLOCKED_NONE


def should_retry_after_block(status: str) -> bool:
    """Check if the scraper should retry after this type of block."""
    return status in (BLOCKED_RATE_LIMITED, BLOCKED_EMPTY_RESPONSE)


def should_abort_portal(status: str, consecutive_blocks: int) -> bool:
    """Decide whether to abort scraping a portal entirely.

    Aborts if captcha or access denied, or if rate-limited too many times.
    """
    if status in (BLOCKED_CAPTCHA, BLOCKED_IP_BLOCKED):
        return True
    if status == BLOCKED_ACCESS_DENIED and consecutive_blocks >= 3:
        return True
    if status == BLOCKED_RATE_LIMITED and consecutive_blocks >= 5:
        return True
    return False
