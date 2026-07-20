"""HBX (Hypebeast) portal scraper.

All orchestration is handled by PortalRunner.run_portal().
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_hbx_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="hbx",
    name="hbx",
    label="HBX",
    base_url="https://hbx.com/",
    expected_hostnames=["hbx.com", "www.hbx.com"],
    fallback_selectors=[
        'a[href*="/men/brands/"] img',
        'a[href*="/women/brands/"] img',
        ".product-grid img",
        '[class*="ProductGrid"] img',
        '[class*="product-card"] img',
        '[class*="product"] img',
        '[class*="ProductCard"] img',
        'li[class*="product"] img',
    ],
    max_images_per_portal=500,
    session_pool_size=6,
    session_max_usage_count=15,
    min_delay_ms=200,
    max_delay_ms=400,
    max_scroll_rounds=2,
    image_stabilization_rounds=1,
    referer="https://hbx.com/",
    locale="en-US",
    timezone_id="America/New_York",
    use_quota_planner=True,
    category_weights={
        "Mens_Clothes": 0.30,
        "Womens_Clothes": 0.30,
        "Kids_Clothes": 0.15,
        "Mens_Footwear": 0.10,
        "Womens_Footwear": 0.10,
        "Kids_Footwear": 0.05,
    },
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_hbx_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
