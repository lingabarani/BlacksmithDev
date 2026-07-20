"""Image download pipeline.

Handles the full lifecycle of downloading an image:
1. Validate candidate (scope, placeholder, detail shot)
2. Download with retries and pacing
3. Validate content type and quality
4. Convert to JPEG
5. Check deduplication
6. Save to S3
7. Return metadata record
"""
import asyncio
import io
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from playwright.async_api import Page, APIRequestContext

from .models import ImageMetadata
from .image_quality import (
    assess_image_quality,
    is_valid_image_content_type,
    looks_like_text,
    is_placeholder_url,
)
from .deduplication import DeduplicationRegistry, RegistryEntry
from .clothing_scope_filter import out_of_scope_reason
from .request_pacing import random_delay
from .s3_writer import S3Writer
from .portal_config import PortalConfig, ScrapeTarget

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]


@dataclass
class ImageCandidate:
    """A candidate image found on a page."""
    image_url: str
    page_url: str
    product_url: str = ""
    alt_text: str = ""
    product_text: str = ""
    category_hint: str = ""
    gender: str = ""
    catalog_category: str = ""
    category_key: str = ""
    storage_category: str = ""
    garment_type_hint: str = ""
    image_type_hint: str = ""  # "product", "swatch", "detail", "placeholder"
    product_code: str = ""
    source_asset_type: str = ""


@dataclass
class DownloadResult:
    """Result of attempting to download and process an image."""
    status: str  # "success", "failed", "duplicate", "skipped_out_of_scope"
    image_hash: str = ""
    s3_key: str = ""
    metadata: Optional[ImageMetadata] = None
    failure_reason: str = ""
    width: int = 0
    height: int = 0
    file_size_bytes: int = 0
    storage_category: str = ""
    is_duplicate: bool = False


class ImageDownloadPipeline:
    """Orchestrates the image download and validation pipeline."""

    def __init__(
        self,
        portal: PortalConfig,
        s3_writer: S3Writer,
        dedup_registry: DeduplicationRegistry,
        week_id: str,
        max_retries: int = 3,
    ):
        self._portal = portal
        self._writer = s3_writer
        self._dedup = dedup_registry
        self._week_id = week_id
        self._max_retries = max_retries
        self._downloaded_count = 0

    @property
    def downloaded_count(self) -> int:
        return self._downloaded_count

    async def download(
        self,
        candidate: ImageCandidate,
        request_context: Optional[APIRequestContext] = None,
    ) -> DownloadResult:
        """Full download pipeline for a single image candidate."""
        # 1. Scope check
        scope_reason = out_of_scope_reason(
            image_url=candidate.image_url,
            product_url=candidate.product_url,
            product_text=candidate.product_text,
            alt_text=candidate.alt_text,
            category_key=candidate.category_key,
            catalog_category=candidate.catalog_category,
        )
        if scope_reason:
            return DownloadResult(status="skipped_out_of_scope", failure_reason=scope_reason)

        # 2. Placeholder check
        if is_placeholder_url(candidate.image_url):
            return DownloadResult(status="failed", failure_reason="placeholder_keyword")

        # 3. Swatch check
        if candidate.image_type_hint == "swatch":
            return DownloadResult(status="failed", failure_reason="color_swatch")

        # 4. Determine storage category
        storage_cat = candidate.storage_category
        if not storage_cat:
            return DownloadResult(status="failed", failure_reason="category_not_mapped")

        # 5. Download with retries
        for attempt in range(1, self._max_retries + 1):
            await random_delay(
                self._portal.min_delay_ms,
                self._portal.max_delay_ms,
            )
            result = await self._attempt_download(candidate, storage_cat, attempt, request_context)
            if result.status in ("success", "duplicate", "skipped_out_of_scope"):
                return result
            if attempt < self._max_retries:
                logger.warning(
                    "Download attempt %d/%d failed for %s: %s",
                    attempt, self._max_retries, candidate.image_url, result.failure_reason,
                )

        return DownloadResult(status="failed", failure_reason="max_retries_exceeded")

    async def _attempt_download(
        self,
        candidate: ImageCandidate,
        storage_category: str,
        attempt: int,
        request_context: Optional[APIRequestContext] = None,
    ) -> DownloadResult:
        """Single download attempt."""
        try:
            headers = self._build_headers(candidate.page_url)
            status_code = 0
            content_type = ""
            image_bytes = b""
            downloaded = False

            # Fault-tolerant Vogue resolution upgrade check
            if "assets.vogue.com" in candidate.image_url and "w_" in candidate.image_url:
                import re
                upgraded_url = re.sub(r'w_\d+', 'w_1600', candidate.image_url)
                if upgraded_url != candidate.image_url:
                    try:
                        if request_context:
                            resp = await request_context.get(upgraded_url, headers=headers, timeout=25_000)
                            if resp.status == 200:
                                status_code = resp.status
                                content_type = resp.headers.get("content-type", "")
                                image_bytes = await resp.body()
                                candidate.image_url = upgraded_url
                                downloaded = True
                        else:
                            import aiohttp
                            async with aiohttp.ClientSession() as session:
                                async with session.get(upgraded_url, headers=headers, timeout=aiohttp.ClientTimeout(total=25)) as resp:
                                    if resp.status == 200:
                                        status_code = resp.status
                                        content_type = resp.headers.get("content-type", "")
                                        image_bytes = await resp.read()
                                        candidate.image_url = upgraded_url
                                        downloaded = True
                    except Exception as e:
                        logger.debug("Vogue high-res upgrade failed for %s, falling back to original: %s", candidate.image_url, e)

            if not downloaded:
                # Download via Playwright request context or aiohttp
                if request_context:
                    response = await request_context.get(
                        candidate.image_url,
                        headers=headers,
                        timeout=45_000,
                    )
                    status_code = response.status
                    content_type = response.headers.get("content-type", "")
                    image_bytes = await response.body()
                else:
                    import aiohttp
                    async with aiohttp.ClientSession() as session:
                        async with session.get(
                            candidate.image_url,
                            headers=headers,
                            timeout=aiohttp.ClientTimeout(total=45),
                        ) as resp:
                            status_code = resp.status
                            content_type = resp.headers.get("content-type", "")
                            image_bytes = await resp.read()

            # Check HTTP status
            if status_code != 200:
                return DownloadResult(status="failed", failure_reason=f"HTTP_{status_code}")

            # Validate content type
            valid, reason = is_valid_image_content_type(content_type, candidate.image_url)
            if not valid:
                return DownloadResult(status="failed", failure_reason=reason)

            # Check for text response
            if not image_bytes:
                return DownloadResult(status="failed", failure_reason="empty_response")
            if looks_like_text(image_bytes):
                return DownloadResult(status="failed", failure_reason="response_is_text")

            # Convert to JPEG
            jpeg_bytes = self._convert_to_jpeg(image_bytes)

            # Compute hash
            image_hash = self._dedup.compute_hash(jpeg_bytes)

            # Check current-run dedup
            if self._dedup.is_duplicate_current_run(image_hash):
                return DownloadResult(
                    status="duplicate",
                    image_hash=image_hash,
                    is_duplicate=True,
                    failure_reason="current_run_duplicate",
                    storage_category=storage_category,
                )

            # Check cross-week dedup
            existing = await self._dedup.lookup(image_hash)
            if existing:
                self._dedup.mark_seen_current_run(image_hash)
                return DownloadResult(
                    status="duplicate",
                    image_hash=image_hash,
                    s3_key=existing.s3_key,
                    is_duplicate=True,
                    failure_reason="registry_duplicate",
                    storage_category=storage_category,
                )

            # Quality assessment
            quality = assess_image_quality(
                image_bytes,
                image_url=candidate.image_url,
                alt_text=candidate.alt_text,
                product_text=candidate.product_text,
                strict_detail_filtering=self._portal.strict_detail_filtering,
            )
            if not quality.passed:
                return DownloadResult(
                    status="failed",
                    image_hash=image_hash,
                    failure_reason=quality.failure_reason,
                    width=quality.width,
                    height=quality.height,
                    storage_category=storage_category,
                )

            # Build S3 key and upload
            now = datetime.now(tz=timezone.utc)
            s3_key = (
                f"raw-images/{self._week_id}/{self._portal.name}/"
                f"{storage_category}/{image_hash[:12]}.jpg"
            )

            metadata = ImageMetadata(
                image_id=image_hash,
                portal_id=self._portal.name,
                week_id=self._week_id,
                source_url=candidate.image_url,
                s3_path=f"s3://{self._writer._bucket}/{s3_key}",
                category=storage_category,
                position=self._infer_position(storage_category, candidate),
                scraped_at=now.isoformat(),
                content_hash=image_hash,
            )

            self._writer.upload_image_to_key(jpeg_bytes, s3_key, metadata)

            # Register in dedup
            await self._dedup.register(RegistryEntry(
                image_id=image_hash,
                sha256=image_hash,
                first_seen_week=self._week_id,
                first_seen_portal=self._portal.name,
                first_seen_image_url=candidate.image_url,
                s3_key=s3_key,
                first_seen_timestamp=now.isoformat(),
                product_code=candidate.product_code,
            ))

            self._downloaded_count += 1
            logger.info(
                "Downloaded image %s from %s (%dx%d, %d bytes)",
                image_hash[:8], self._portal.name, quality.width, quality.height, len(jpeg_bytes),
            )

            return DownloadResult(
                status="success",
                image_hash=image_hash,
                s3_key=s3_key,
                metadata=metadata,
                width=quality.width,
                height=quality.height,
                file_size_bytes=len(jpeg_bytes),
                storage_category=storage_category,
            )

        except Exception as e:
            return DownloadResult(status="failed", failure_reason=str(e))

    def _convert_to_jpeg(self, image_bytes: bytes) -> bytes:
        """Convert image to JPEG format."""
        try:
            from PIL import Image
            img = Image.open(io.BytesIO(image_bytes))
            img = img.convert("RGB")
            output = io.BytesIO()
            img.save(output, format="JPEG", quality=90, optimize=True)
            return output.getvalue()
        except ImportError:
            # Without Pillow, return original bytes (best effort)
            return image_bytes
        except Exception:
            return image_bytes

    def _build_headers(self, referer: str) -> dict[str, str]:
        """Build request headers with anti-bot mitigations."""
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Referer": referer or self._portal.referer or self._portal.base_url,
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
        }

    def _infer_position(self, storage_category: str, candidate: ImageCandidate) -> str:
        """Infer garment position from storage category and candidate data."""
        if "Footwear" in storage_category:
            return "Calzado"
        combined = f"{candidate.garment_type_hint} {candidate.category_key}".lower()
        lower_garments = ("pants", "shorts", "jeans", "joggers", "leggings", "skirts", "bermudas")
        if any(g in combined for g in lower_garments):
            return "Prenda inferior"
        return "Prenda superior"
