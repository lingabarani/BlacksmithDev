"""ASOS portal scraper.

All orchestration is handled by PortalRunner.run_portal() — the single
execution pipeline shared across the Blacksmith framework.

Portal-specific configuration lives entirely in PORTAL_CONFIG:
  - use_quota_planner=True     activates QuotaPlanner + TargetTracker (ASOS validation flag)
  - wait_selector              drives ASOS-specific JS render detection
  - category_weights           used by QuotaPlanner for proportional distribution
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_asos_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="asos",
    name="asos",
    label="ASOS",
    base_url="https://www.asos.com/",
    expected_hostnames=["asos.com", "www.asos.com"],
    fallback_selectors=[
        '[data-testid*="product"] img',
        '[data-auto-id*="product"] img',
        '[data-testid*="media"] img',
        'a[href*="/prd/"] img',
        'article img',
        '[class*="productList"] img',
        '[class*="product-list"] img',
        'ul[class*="product"] li img',
        'picture source[srcset*="asos-media.com"]',
        'img[src*="images.asos-media.com"]',
    ],
    max_images_per_portal=300,
    session_pool_size=4,
    session_max_usage_count=20,
    min_delay_ms=1500,
    max_delay_ms=3000,
    max_scroll_rounds=15,
    image_stabilization_rounds=5,
    referer="https://www.asos.com/",
    storage_state_path=".sessions/asos_state.json",
    locale="en-US",
    timezone_id="America/New_York",
    # Quota planner — ASOS validation flag
    use_quota_planner=True,
    category_weights={
        "Mens_Clothes": 0.30,
        "Womens_Clothes": 0.30,
        "Kids_Clothes": 0.15,
        "Mens_Footwear": 0.10,
        "Womens_Footwear": 0.10,
        "Kids_Footwear": 0.05,
    },
    # ASOS-specific JS render wait
    wait_selector='img[src*="images.asos-media.com"], picture source[srcset*="asos-media.com"]',
    wait_timeout_ms=10_000,
    wait_fallback_sec=3.0,
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_asos_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
