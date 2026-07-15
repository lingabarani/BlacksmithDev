"""Shein portal scraper.

Shein has heavy anti-bot measures. Uses conservative delays and
low session pool to avoid detection.
"""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import (
    BrowserSession, S3Writer, PortalConfig, ImageDownloadPipeline,
    ImageCandidate, DeduplicationRegistry, generate_shein_targets,
    classify_blocked_page, is_blocked, should_abort_portal,
)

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
)


async def scrape_portal() -> dict:
    """Main entry point: scrape all Shein targets."""
    bucket = os.environ["S3_BUCKET"]
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))

    writer = S3Writer(bucket=bucket)
    dedup = DeduplicationRegistry()
    targets = generate_shein_targets()

    logger.info("Starting Shein scrape: %d targets, week=%s", len(targets), week_id)

    pipeline = ImageDownloadPipeline(portal=PORTAL_CONFIG, s3_writer=writer, dedup_registry=dedup, week_id=week_id)
    total_downloaded = 0
    total_failed = 0
    total_duplicates = 0
    consecutive_blocks = 0

    async with BrowserSession(
        min_delay=PORTAL_CONFIG.min_delay_ms / 1000.0,
        max_delay=PORTAL_CONFIG.max_delay_ms / 1000.0,
        session_pool_size=PORTAL_CONFIG.session_pool_size,
        session_max_usage=PORTAL_CONFIG.session_max_usage_count,
        max_scroll_rounds=PORTAL_CONFIG.max_scroll_rounds,
    ) as session:
        for target in targets:
            if total_downloaded >= max_images:
                break
            if consecutive_blocks >= 3:
                logger.warning("Too many consecutive blocks, aborting Shein scrape.")
                break

            try:
                page = await session.get_page(target.url)
                content = await page.content()

                block_status = classify_blocked_page(
                    http_status=200, body_snippet=content[:500], portal=PORTAL_CONFIG)
                if is_blocked(block_status):
                    consecutive_blocks += 1
                    logger.warning("Shein blocked (%s), consecutive=%d", block_status, consecutive_blocks)
                    await session.close_page(page)
                    if should_abort_portal(block_status, consecutive_blocks):
                        break
                    continue

                consecutive_blocks = 0
                images = await session.scroll_and_collect_images(page, PORTAL_CONFIG.fallback_selectors, max_images - total_downloaded)
                await session.close_page(page)

                for img_data in images:
                    if total_downloaded >= max_images:
                        break
                    candidate = ImageCandidate(
                        image_url=img_data["image_url"], page_url=img_data["page_url"],
                        product_url=img_data.get("product_url", ""), alt_text=img_data.get("alt_text", ""),
                        category_hint=target.category, gender=target.gender,
                        catalog_category=target.catalog_category, category_key=target.category_key,
                    )
                    result = await pipeline.download(candidate)
                    if result.status == "success":
                        total_downloaded += 1
                    elif result.status == "duplicate":
                        total_duplicates += 1
                    else:
                        total_failed += 1
            except Exception as e:
                logger.error("Failed target %s: %s", target.url, e)
                total_failed += 1

    manifest = {"portal": "shein", "week_id": week_id, "total_downloaded": total_downloaded,
                "total_duplicates": total_duplicates, "total_failed": total_failed,
                "completed_at": datetime.now(tz=timezone.utc).isoformat()}
    writer.upload_manifest(week_id, "shein", manifest)
    logger.info("Shein complete: %d downloaded, %d dupes, %d failed", total_downloaded, total_duplicates, total_failed)
    return manifest


if __name__ == "__main__":
    asyncio.run(scrape_portal())
