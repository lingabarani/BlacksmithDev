"""H&M portal scraper."""
import os
import asyncio
import logging
from datetime import datetime, timezone

from scraper_base import (
    BrowserSession, S3Writer, PortalConfig, ImageDownloadPipeline,
    ImageCandidate, DeduplicationRegistry, generate_hm_targets,
)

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
        'article[class*="product"] img',
        "[data-articlecode] img",
        'img[src*="lp2.hm.com"]',
        'img[src*="hm.com/hmgoepprod"]',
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
)


async def scrape_portal() -> dict:
    """Main entry point: scrape all H&M targets."""
    bucket = os.environ["S3_BUCKET"]
    week_id = os.environ.get("WEEK_ID", datetime.now(tz=timezone.utc).strftime("%Y-W%W"))
    max_images = int(os.environ.get("MAX_IMAGES", str(PORTAL_CONFIG.max_images_per_portal)))

    writer = S3Writer(bucket=bucket)
    dedup = DeduplicationRegistry()
    targets = generate_hm_targets()

    logger.info("Starting H&M scrape: %d targets, week=%s", len(targets), week_id)

    pipeline = ImageDownloadPipeline(portal=PORTAL_CONFIG, s3_writer=writer, dedup_registry=dedup, week_id=week_id)
    total_downloaded = 0
    total_failed = 0
    total_duplicates = 0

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
            try:
                page = await session.get_page(target.url)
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
                logger.error("Failed target %s: %s", target.url, e)

    manifest = {"portal": "hm", "week_id": week_id, "total_downloaded": total_downloaded,
                "total_duplicates": total_duplicates, "total_failed": total_failed,
                "completed_at": datetime.now(tz=timezone.utc).isoformat()}
    writer.upload_manifest(week_id, "hm", manifest)
    logger.info("H&M complete: %d downloaded, %d dupes, %d failed", total_downloaded, total_duplicates, total_failed)
    return manifest


if __name__ == "__main__":
    asyncio.run(scrape_portal())
