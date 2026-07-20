"""H&M portal scraper.

All orchestration is handled by PortalRunner.run_portal().
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_hm_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="hm",
    name="hm",
    label="H&M",
    base_url="https://www2.hm.com/",
    expected_hostnames=["hm.com", "www2.hm.com"],
    fallback_selectors=[
        ".product-item img",
        "li.product-item img",
        '[class*="ProductCard"] img',
        '[data-testid*="product-image"] img',
        'article[class*="product"] img',
        "[data-articlecode] img",
        'img[src*="lp2.hm.com"]',
        'img[src*="hm.com/hmgoepprod"]',
        'picture source[srcset*="hm.com"]',
        '[class*="product"] img',
    ],
    blocked_page_indicators=["captcha", "access denied", "verify you are human", "blocked", "403"],
    max_images_per_portal=300,
    session_pool_size=3,
    session_max_usage_count=12,
    min_delay_ms=2500,
    max_delay_ms=5000,
    max_scroll_rounds=15,
    image_stabilization_rounds=5,
    referer="https://www2.hm.com/",
    storage_state_path=".sessions/hm_state.json",
    locale="es-ES",
    timezone_id="Europe/Madrid",
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_hm_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
