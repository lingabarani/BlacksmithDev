"""Mango portal scraper.

All orchestration is handled by PortalRunner.run_portal().
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_mango_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="mango",
    name="mango",
    label="Mango",
    base_url="https://shop.mango.com/gb/en",
    expected_hostnames=["mango.com", "shop.mango.com"],
    fallback_selectors=[
        'a[href*="/p/"] img',
        '[data-testid*="productCard"] img',
        '[data-testid*="product"] img',
        '[class*="ProductCard"] img',
        'picture source[srcset*="mango.com"]',
        'img[src*="st.mango.com"]',
        '[class*="product"] img',
    ],
    blocked_page_indicators=["captcha", "access denied", "blocked", "forbidden", "403", "unavailable"],
    max_images_per_portal=300,
    session_pool_size=4,
    session_max_usage_count=20,
    min_delay_ms=1800,
    max_delay_ms=3500,
    max_scroll_rounds=12,
    image_stabilization_rounds=4,
    referer="https://shop.mango.com/gb/en",
    storage_state_path=".sessions/mango_state.json",
    locale="es-ES",
    timezone_id="Europe/Madrid",
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_mango_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
