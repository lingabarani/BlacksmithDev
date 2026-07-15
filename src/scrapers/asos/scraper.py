"""ASOS portal scraper.

Scrapes catalog images from ASOS using Playwright with session pooling,
scroll-based image collection, and the full download pipeline.
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import (
    BrowserSession, S3Writer, PortalConfig, ImageDownloadPipeline,
    ImageCandidate, DeduplicationRegistry, generate_asos_targets,
)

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
        'a[href*="/prd/"] img',
        'article img',
        '[class*="productList"] img',
        '[class*="product-list"] img',
        'ul[class*="product"] li img',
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
)


async def scrape_portal() -> dict:
    """Main entry point: scrape all ASOS targets and upload to S3."""
    bucket = os.environ["S3_BUCKET"]
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))

    writer = S3Writer(bucket=bucket)
    dedup = DeduplicationRegistry()
    targets = generate_asos_targets()

    logger.info("Starting ASOS scrape: %d targets, week=%s, max_images=%d", len(targets), week_id, max_images)

    pipeline = ImageDownloadPipeline(
        portal=PORTAL_CONFIG,
        s3_writer=writer,
        dedup_registry=dedup,
        week_id=week_id,
    )

    total_downloaded = 0
    total_failed = 0
    total_duplicates = 0
    pages_scraped = 0

    async with BrowserSession(
        min_delay=PORTAL_CONFIG.min_delay_ms / 1000.0,
        max_delay=PORTAL_CONFIG.max_delay_ms / 1000.0,
        session_pool_size=PORTAL_CONFIG.session_pool_size,
        session_max_usage=PORTAL_CONFIG.session_max_usage_count,
        max_scroll_rounds=PORTAL_CONFIG.max_scroll_rounds,
        image_stabilization_rounds=PORTAL_CONFIG.image_stabilization_rounds,
    ) as session:
        for target in targets:
            if total_downloaded >= max_images:
                logger.info("Reached max images (%d), stopping.", max_images)
                break

            try:
                page = await session.get_page(target.url, wait_until="domcontentloaded")
                # ASOS-specific: wait for product images to render (with timeout fallback)
                try:
                    await page.wait_for_selector(
                        'img[src*="images.asos-media.com"]',
                        timeout=10000,
                    )
                except Exception:
                    # Fallback: just wait a fixed time for JS to render
                    import asyncio as _asyncio
                    await _asyncio.sleep(3.0)
                images = await session.scroll_and_collect_images(
                    page,
                    PORTAL_CONFIG.fallback_selectors,
                    max_images=max_images - total_downloaded,
                )
                await session.close_page(page)
                pages_scraped += 1

                for img_data in images:
                    if total_downloaded >= max_images:
                        break

                    candidate = ImageCandidate(
                        image_url=img_data["image_url"],
                        page_url=img_data["page_url"],
                        product_url=img_data.get("product_url", ""),
                        alt_text=img_data.get("alt_text", ""),
                        category_hint=target.category,
                        gender=target.gender,
                        catalog_category=target.catalog_category,
                        category_key=target.category_key,
                        garment_type_hint=target.garment_types[0] if target.garment_types else "",
                    )

                    result = await pipeline.download(candidate)

                    if result.status == "success":
                        total_downloaded += 1
                    elif result.status == "duplicate":
                        total_duplicates += 1
                    else:
                        total_failed += 1

            except Exception as e:
                logger.error("Failed to scrape target %s: %s", target.url, e)
                total_failed += 1

    manifest = {
        "portal": "asos",
        "week_id": week_id,
        "pages_scraped": pages_scraped,
        "total_downloaded": total_downloaded,
        "total_duplicates": total_duplicates,
        "total_failed": total_failed,
        "completed_at": datetime.now(tz=timezone.utc).isoformat(),
    }
    writer.upload_manifest(week_id, "asos", manifest)
    logger.info("ASOS scrape complete: %d downloaded, %d duplicates, %d failed",
                total_downloaded, total_duplicates, total_failed)
    return manifest


if __name__ == "__main__":
    asyncio.run(scrape_portal())
