"""Hypebeast portal scraper.

Reads env vars set by the ECS task definition:
  PORTAL_ID   — "hypebeast"
  WEEK_ID     — ISO week e.g. "2024-W28"
  S3_BUCKET   — raw images bucket name
  S3_PREFIX   — base S3 prefix: raw-images/{week_id}/hypebeast/
  CATEGORIES  — comma-separated: "Mujer,Hombre"
"""
import os
import asyncio
import logging
from scraper_base import BrowserSession, S3Writer, retry

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PORTAL_ID = "hypebeast"

# Category → list of catalog URLs to scrape
CATEGORY_URLS: dict[str, list[str]] = {
    "Mujer": [
        # TODO Phase 2: populate with real Hypebeast women's category URLs
    ],
    "Hombre": [
        # TODO Phase 2: populate with real Hypebeast men's category URLs
    ],
}


async def scrape_category(session: BrowserSession, writer: S3Writer, category: str, week_id: str) -> int:
    """Scrape all images for a category. Returns count of images uploaded."""
    urls = CATEGORY_URLS.get(category, [])
    count = 0
    for url in urls:
        page = await session.get_page(url)
        # TODO Phase 2: extract image elements, download bytes, build ImageMetadata, call writer.upload_image
        logger.info("Scraped %s / %s — placeholder", PORTAL_ID, category)
    return count


async def main() -> None:
    bucket = os.environ["S3_BUCKET"]
    week_id = os.environ["WEEK_ID"]
    categories = os.environ.get("CATEGORIES", "Mujer,Hombre").split(",")

    writer = S3Writer(bucket=bucket)

    async with BrowserSession() as session:
        for category in categories:
            count = await scrape_category(session, writer, category, week_id)
            logger.info("Portal=%s category=%s images=%d", PORTAL_ID, category, count)


if __name__ == "__main__":
    asyncio.run(main())
