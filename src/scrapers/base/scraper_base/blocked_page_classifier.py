"""Blocked page classifier.

Detects when a portal has blocked the scraper via CAPTCHA, rate limiting,
IP blocking, or other anti-bot measures.

Enhanced with:
* PerimeterX / HUMAN detection
* Cloudflare challenge-specific detection
* Verification page detection
* More granular classification constants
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
# --- New detection categories ---
BLOCKED_PERIMETERX = "perimeterx"
BLOCKED_CLOUDFLARE_CHALLENGE = "cloudflare_challenge"
BLOCKED_VERIFICATION = "verification_page"

# All statuses that indicate blocking
ALL_BLOCKED_STATUSES = frozenset({
    BLOCKED_CAPTCHA,
    BLOCKED_RATE_LIMITED,
    BLOCKED_ACCESS_DENIED,
    BLOCKED_EMPTY_RESPONSE,
    BLOCKED_IP_BLOCKED,
    BLOCKED_PERIMETERX,
    BLOCKED_CLOUDFLARE_CHALLENGE,
    BLOCKED_VERIFICATION,
})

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

# --- New patterns ---
_PERIMETERX_PATTERNS = re.compile(
    r"(perimeterx|/_px/|px-captcha|px-block|"
    r"human-challenge|humansecurity|"
    r"px\.js|_pxhd|_pxvid|px_captcha)",
    re.IGNORECASE,
)

_CLOUDFLARE_CHALLENGE_PATTERNS = re.compile(
    r"(cf-challenge|cf_chl_opt|cf-turnstile|"
    r"challenges\.cloudflare\.com|cdn-cgi/challenge-platform|"
    r"ray id|cf-browser-verification|"
    r"cloudflare\.com/cdn-cgi)",
    re.IGNORECASE,
)

_VERIFICATION_PATTERNS = re.compile(
    r"(verify you are human|please verify|"
    r"are you a robot|browser verification|"
    r"security verification|bot or human|"
    r"complete verification|human verification)",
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
        One of: ``"none"``, ``"captcha"``, ``"rate_limited"``,
        ``"access_denied"``, ``"empty_response"``, ``"ip_blocked"``,
        ``"perimeterx"``, ``"cloudflare_challenge"``, ``"verification_page"``.
    """
    # Check HTTP status first
    if http_status == 429:
        return BLOCKED_RATE_LIMITED
    if http_status == 403:
        if _CLOUDFLARE_CHALLENGE_PATTERNS.search(body_snippet) or "cloudfront" in body_snippet.lower():
            return BLOCKED_CLOUDFLARE_CHALLENGE
        return BLOCKED_ACCESS_DENIED
    if http_status == 503:
        # 503 can be captcha challenge or rate limit
        if _CAPTCHA_PATTERNS.search(body_snippet):
            return BLOCKED_CAPTCHA
        if _CLOUDFLARE_CHALLENGE_PATTERNS.search(body_snippet):
            return BLOCKED_CLOUDFLARE_CHALLENGE
        return BLOCKED_RATE_LIMITED

    # Empty response
    if http_status == 200 and not body_snippet.strip():
        return BLOCKED_EMPTY_RESPONSE

    # Check body content
    combined = f"{body_snippet} {final_url}"

    # Check vendor-specific patterns first (more specific → more accurate)
    if _PERIMETERX_PATTERNS.search(combined):
        return BLOCKED_PERIMETERX
    if _CLOUDFLARE_CHALLENGE_PATTERNS.search(combined):
        return BLOCKED_CLOUDFLARE_CHALLENGE
    if _VERIFICATION_PATTERNS.search(combined):
        return BLOCKED_VERIFICATION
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
    return status in (
        BLOCKED_RATE_LIMITED,
        BLOCKED_EMPTY_RESPONSE,
        BLOCKED_CLOUDFLARE_CHALLENGE,  # Cloudflare challenges may resolve on retry
        BLOCKED_VERIFICATION,          # Verification pages may pass on retry
    )


def should_abort_portal(status: str, consecutive_blocks: int) -> bool:
    """Decide whether to abort scraping a portal entirely.

    Aborts if captcha or access denied, or if rate-limited too many times.
    """
    if status in (BLOCKED_CAPTCHA, BLOCKED_IP_BLOCKED, BLOCKED_PERIMETERX):
        return True
    if status == BLOCKED_ACCESS_DENIED and consecutive_blocks >= 3:
        return True
    if status == BLOCKED_RATE_LIMITED and consecutive_blocks >= 5:
        return True
    if status == BLOCKED_CLOUDFLARE_CHALLENGE and consecutive_blocks >= 3:
        return True
    return False
