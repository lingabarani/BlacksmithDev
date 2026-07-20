"""Shein portal scraper.

Shein has heavy anti-bot measures. Uses conservative delays and low session
pool to avoid detection.  enable_block_detection=True activates
classify_blocked_page inside PortalRunner.run_portal() — no inline block
logic required here.

All orchestration is handled by PortalRunner.run_portal().
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_shein_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="shein",
    name="shein",
    label="Shein",
    base_url="https://us.shein.com/",
    expected_hostnames=["shein.com", "www.shein.com", "us.shein.com"],
    fallback_selectors=[
        ".product-card img",
        '[class*="product"] img',
        'img[src*="img.ltwebstatic.com"]',
        "[class*='goods'] img",
        "img",
    ],
    blocked_page_indicators=["captcha", "access denied", "blocked", "403", "forbidden"],
    max_images_per_portal=300,
    session_pool_size=2,
    session_max_usage_count=8,
    min_delay_ms=3000,
    max_delay_ms=6000,
    max_scroll_rounds=10,
    image_stabilization_rounds=4,
    referer="https://us.shein.com/",
    storage_state_path=".sessions/shein_state.json",
    locale="en-US",
    timezone_id="America/New_York",
    wait_selector=".product-card img, [class*='goods'] img, img[src*='img.ltwebstatic.com']",
    wait_fallback_sec=3.0,
    # Block detection — Shein is heavily bot-protected
    enable_block_detection=True,
    max_consecutive_blocks=3,
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_shein_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
