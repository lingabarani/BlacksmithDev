"""Vogue portal scraper.

All orchestration is handled by PortalRunner.run_portal().
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_vogue_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="vogue",
    name="vogue",
    label="Vogue",
    base_url="https://www.vogue.com/",
    expected_hostnames=["vogue.com", "www.vogue.com"],
    fallback_selectors=[
        '[data-testid*="product" i] img',
        '[class*="product" i] img',
        '[class*="Product" i] img',
        "[data-commerce-product] img",
        '[data-testid*="shopping" i] img',
        'a[href*="/shopping/"] img',
    ],
    max_images_per_portal=300,
    session_pool_size=4,
    session_max_usage_count=20,
    min_delay_ms=1200,
    max_delay_ms=2500,
    max_scroll_rounds=6,
    image_stabilization_rounds=3,
    referer="https://www.vogue.com/",
    default_category="women_clothes",
    storage_state_path=".sessions/vogue_state.json",
    locale="en-US",
    timezone_id="America/New_York",
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_vogue_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ["S3_BUCKET"]
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
