"""Revolve portal scraper.

All orchestration is handled by PortalRunner.run_portal().
wait_selector drives the Revolve-specific CDN image render wait via config.
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import PortalConfig, PortalRunner, generate_revolve_targets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

PORTAL_CONFIG = PortalConfig(
    key="revolve",
    name="revolve",
    label="Revolve",
    base_url="https://www.revolve.com/",
    expected_hostnames=["revolve.com", "www.revolve.com"],
    fallback_selectors=[
        'a[href*="/dp/"] img',
        '[class*="product-item"] img',
        '[class*="ProductItem"] img',
        '[class*="product"] img',
        '[data-ga-label] img',
        'img[src*="is.revolveclothing.com"]',
        'img[src*="revolve.com"]',
    ],
    max_images_per_portal=300,
    session_pool_size=4,
    session_max_usage_count=20,
    min_delay_ms=1500,
    max_delay_ms=3000,
    max_scroll_rounds=15,
    image_stabilization_rounds=5,
    referer="https://www.revolve.com/",
    storage_state_path=".sessions/revolve_state.json",
    locale="en-US",
    timezone_id="America/Los_Angeles",
    # Revolve-specific CDN image render wait
    wait_selector='img[src*="is.revolveclothing.com"], img[src*="revolve.com"]',
    wait_timeout_ms=10_000,
    wait_fallback_sec=3.0,
)

_RUNNER = PortalRunner(config=PORTAL_CONFIG, generate_targets=generate_revolve_targets)


async def scrape_portal() -> dict:
    """Main entry point — signature unchanged, fully backward-compatible."""
    bucket = os.environ.get("S3_BUCKET", "local-bucket")
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))
    return await _RUNNER.run_portal(bucket=bucket, week_id=week_id, max_images=max_images)


if __name__ == "__main__":
    asyncio.run(scrape_portal())
