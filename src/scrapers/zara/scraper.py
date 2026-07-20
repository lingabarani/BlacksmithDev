"""Zara portal scraper.

Zara has aggressive anti-bot measures (Akamai, high block rate).
enable_block_detection=True activates classify_blocked_page inside
PortalRunner.run_portal() — no inline block logic required here.

All orchestration is handled by PortalRunner.run_portal().
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_zara_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="zara",
    name="zara",
    label="Zara",
    base_url="https://www.zara.com/es/es/",
    expected_hostnames=["zara.com", "www.zara.com"],
    fallback_selectors=[
        '[class*="product-grid-product"] img',
        '[data-qa-action*="product"] img',
        'li[class*="product"] img',
        '[class*="product-item"] img',
        '[class*="product"] img',
        'a[href*="-p"] img',
        'img[src*="static.zara.net"]',
        'picture source[srcset*="static.zara.net"]',
    ],
    blocked_page_indicators=["captcha", "access denied", "blocked", "akamai", "edgesuite", "verification"],
    max_images_per_portal=300,
    session_pool_size=6,
    session_max_usage_count=4,
    min_delay_ms=3000,
    max_delay_ms=6000,
    max_scroll_rounds=20,
    image_stabilization_rounds=4,
    referer="https://www.zara.com/es/es/",
    storage_state_path=".sessions/zara_state.json",
    locale="es-ES",
    timezone_id="Europe/Madrid",
    # Block detection — Zara is heavily bot-protected
    enable_block_detection=True,
    max_consecutive_blocks=5,
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_zara_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
