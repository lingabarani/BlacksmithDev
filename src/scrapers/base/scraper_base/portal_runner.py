"""Shared portal scraping orchestration pipeline.

``PortalRunner`` is the SINGLE execution path for every portal scraper in
the Blacksmith framework.  All portal-specific behaviour is driven by fields
on ``PortalConfig`` — not by subclasses or constructor flags.

Key design decisions
--------------------
* **NullTracker** (null-object pattern): ``run_portal()`` always works with a
  tracker reference — no ``if tracker:`` branching.  Portals without quota
  planning use ``NullTracker``, which is behaviourally identical to the
  legacy ``total_downloaded >= max_images`` sequential logic.

* **Block detection via config**: ``PortalConfig.enable_block_detection``
  activates the ``classify_blocked_page`` check generically.  Zara and Shein
  set this flag; no inline block-detection code remains in their scrapers.

* **Wait selector via config**: ``PortalConfig.wait_selector`` drives the
  portal-specific JS-render wait (e.g. ASOS, Revolve).  No portal-specific
  waits remain in individual scraper files.

* **Quota planning via config**: ``PortalConfig.use_quota_planner`` activates
  ``QuotaPlanner + TargetTracker``.  Only ASOS sets this to ``True`` during
  the validation phase.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable, Union

from .portal_config import PortalConfig, ScrapeTarget
from .browser import BrowserSession
from .image_downloader import ImageDownloadPipeline, ImageCandidate
from .s3_writer import S3Writer
from .deduplication import DeduplicationRegistry
from .category_taxonomy import storage_category_from_signals
from .blocked_page_classifier import classify_blocked_page, is_blocked, should_abort_portal
from .target_tracker import QuotaPlanner, TargetTracker, NullTracker
from .proxy_manager import ProxyManager

logger = logging.getLogger(__name__)

# Type alias — either flavour of tracker
_AnyTracker = Union[TargetTracker, NullTracker]


class PortalRunner:
    """Single orchestration pipeline for every portal scraper.

    Parameters
    ----------
    config:
        ``PortalConfig`` for this portal.  All behavioural flags (quota
        planner, wait selector, block detection) are read from here.
    generate_targets:
        Callable that returns the flat list of ``ScrapeTarget`` objects.
    """

    def __init__(
        self,
        config: PortalConfig,
        generate_targets: Callable[[], list[ScrapeTarget]],
    ):
        self.config = config
        self.generate_targets = generate_targets

    async def run_portal(self, bucket: str, week_id: str, max_images: int) -> dict:
        """Execute the scraping pipeline and return a manifest dict.

        This is the ONLY orchestration loop in the Blacksmith codebase.
        """
        targets = self.generate_targets()
        logger.info(
            "[%s] Starting scrape — %d targets | week=%s | max_images=%d | quota_planner=%s",
            self.config.label, len(targets), week_id, max_images,
            self.config.use_quota_planner,
        )

        writer = S3Writer(bucket=bucket)
        dedup = DeduplicationRegistry()
        pipeline = ImageDownloadPipeline(
            portal=self.config,
            s3_writer=writer,
            dedup_registry=dedup,
            week_id=week_id,
        )

        # ------------------------------------------------------------------
        # Tracker selection — always assigned, never None (null-object pattern)
        # QuotaPlanner + TargetTracker  →  proportional category quotas (ASOS)
        # NullTracker                   →  sequential global-counter (all others)
        # ------------------------------------------------------------------
        tracker: _AnyTracker
        if self.config.use_quota_planner:
            planner = QuotaPlanner(self.config, max_images, targets)
            tracker = TargetTracker(planner)
            logger.info("[%s] Quota plan initialised.", self.config.label)
            tracker.log_progress()
        else:
            tracker = NullTracker(max_images)

        pages_scraped = 0
        consecutive_blocks = 0
        proxy_manager = ProxyManager(self.config.proxies)

        async with BrowserSession(
            min_delay=self.config.min_delay_ms / 1000.0,
            max_delay=self.config.max_delay_ms / 1000.0,
            session_pool_size=self.config.session_pool_size,
            session_max_usage=self.config.session_max_usage_count,
            max_scroll_rounds=self.config.max_scroll_rounds,
            image_stabilization_rounds=self.config.image_stabilization_rounds,
            proxy_manager=proxy_manager,
            storage_state_path=self.config.storage_state_path,
            locale=self.config.locale,
            timezone_id=self.config.timezone_id,
        ) as session:

            for target in targets:
                source_url = target.source_url or target.url  # assigned first — safe in except

                # ----------------------------------------------------------
                # STOPPING CONDITION 1: portal quota reached
                # ----------------------------------------------------------
                if tracker.should_stop_portal():
                    logger.info(
                        "[%s] Portal quota reached (%d/%d). Stopping.",
                        self.config.label, tracker.total_downloaded, max_images,
                    )
                    break

                # ----------------------------------------------------------
                # STOPPING CONDITION 2: consecutive blocks threshold (Zara, Shein)
                # ----------------------------------------------------------
                if (
                    self.config.enable_block_detection
                    and consecutive_blocks >= self.config.max_consecutive_blocks
                ):
                    logger.warning(
                        "[%s] %d consecutive blocks reached. Aborting.",
                        self.config.label, consecutive_blocks,
                    )
                    break

                # ----------------------------------------------------------
                # STOPPING CONDITION 3: storage-category quota reached
                # ----------------------------------------------------------
                storage_cat = storage_category_from_signals(
                    gender=target.gender,
                    category_key=target.category_key,
                    url=source_url,
                    category=target.category,
                )
                if tracker.should_skip_storage_category(storage_cat):
                    logger.info(
                        "[%s] Category %s quota full. Skipping %s.",
                        self.config.label, storage_cat, target.url,
                    )
                    continue

                # ----------------------------------------------------------
                # STOPPING CONDITION 4: source-URL quota / abandon threshold
                # ----------------------------------------------------------
                if tracker.should_stop_source(source_url):
                    logger.info(
                        "[%s] Source %s quota/abandon threshold reached. Moving on.",
                        self.config.label, source_url,
                    )
                    continue

                try:
                    page = await session.get_page(target.url, wait_until="domcontentloaded")

                    # -------------------------------------------------------
                    # Block detection (Zara, Shein — config-driven)
                    # -------------------------------------------------------
                    if self.config.enable_block_detection:
                        content = await page.content()
                        block_status = classify_blocked_page(
                            http_status=200,
                            body_snippet=content[:500],
                            portal=self.config,
                        )
                        if is_blocked(block_status):
                            consecutive_blocks += 1
                            logger.warning(
                                "[%s] Blocked (status=%s), consecutive=%d.",
                                self.config.label, block_status, consecutive_blocks,
                            )
                            await session.close_page(page)
                            if should_abort_portal(block_status, consecutive_blocks):
                                break
                            continue
                        consecutive_blocks = 0

                    # -------------------------------------------------------
                    # Portal-specific JS render wait (ASOS, Revolve — config-driven)
                    # -------------------------------------------------------
                    if self.config.wait_selector:
                        try:
                            await page.wait_for_selector(
                                self.config.wait_selector,
                                timeout=self.config.wait_timeout_ms,
                            )
                        except Exception:
                            await asyncio.sleep(self.config.wait_fallback_sec)

                    remaining = max_images - tracker.total_downloaded
                    images = await session.scroll_and_collect_images(
                        page,
                        self.config.fallback_selectors,
                        max_images=remaining,
                    )
                    await session.close_page(page)
                    pages_scraped += 1

                    for img_data in images:
                        if tracker.should_stop_portal():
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
                            tracker.record_download(storage_cat, source_url)
                        elif result.status == "duplicate":
                            tracker.record_duplicate(source_url)
                        else:
                            tracker.record_failure(source_url)

                    tracker.log_progress()

                except Exception as exc:
                    logger.error(
                        "[%s] Failed to scrape %s: %s",
                        self.config.label, target.url, exc,
                    )
                    tracker.record_failure(source_url)

        tracker.log_progress()

        manifest = {
            "portal": self.config.key,
            "week_id": week_id,
            "pages_scraped": pages_scraped,
            "total_downloaded": tracker.total_downloaded,
            "total_duplicates": tracker.total_duplicate,
            "total_failed": tracker.total_failed,
            "quota_planner_enabled": self.config.use_quota_planner,
            "completed_at": datetime.now(tz=timezone.utc).isoformat(),
        }
        writer.upload_manifest(week_id, self.config.key, manifest)
        logger.info(
            "[%s] Scrape complete — downloaded=%d | duplicates=%d | failed=%d",
            self.config.label,
            tracker.total_downloaded,
            tracker.total_duplicate,
            tracker.total_failed,
        )
        return manifest
