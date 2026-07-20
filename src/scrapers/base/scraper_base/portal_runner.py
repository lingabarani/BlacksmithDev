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
import os
import time
import tempfile
from collections import defaultdict
from itertools import zip_longest
from datetime import datetime, timezone
from typing import Callable, Optional, Union

from .portal_config import PortalConfig, ScrapeTarget
from .browser import BrowserSession, BrowserManager
from .image_downloader import ImageDownloadPipeline, ImageCandidate
from .s3_writer import S3Writer
from .local_writer import LocalWriter
from .deduplication import DeduplicationRegistry
from .category_taxonomy import resolve_target
from .blocked_page_classifier import classify_blocked_page, is_blocked, should_abort_portal
from .quota_planner import QuotaPlanner
from .target_tracker import TargetTracker, NullTracker
from .config import get_config
from .antibot_manager import AntiBotManager
from .session_manager import SessionManager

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
        cfg = get_config()
        targets = self.generate_targets()
        logger.info(
            "[%s] Starting scrape — %d targets | week=%s | max_images=%d | "
            "quota_planner=%s | run_mode=%s",
            self.config.label, len(targets), week_id, max_images,
            self.config.use_quota_planner, cfg.run_mode,
        )

        # ------------------------------------------------------------------
        # Writer selection — local filesystem or S3
        # ------------------------------------------------------------------
        if cfg.is_local:
            writer = LocalWriter(output_dir=cfg.local_output_dir, bucket=bucket)
            logger.info("[%s] Using LocalWriter → %s", self.config.label, cfg.local_output_dir)
        else:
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
        # Reorder targets by storage category (Round-Robin) to prevent early categories
        # from starving the global quota in a single-pass sequential loop.
        targets_by_category = defaultdict(list)
        for t in targets:
            resolve_target(t, self.config)
            targets_by_category[t.storage_category or "unknown"].append(t)
            
        interleaved_targets = []
        for group in zip_longest(*targets_by_category.values()):
            for t in group:
                if t is not None:
                    interleaved_targets.append(t)
        targets = interleaved_targets

        if self.config.use_quota_planner:
            planner = QuotaPlanner(self.config, max_images, targets)
            tracker = TargetTracker(planner)
            logger.info("[%s] Quota plan initialised.", self.config.label)
            tracker.log_progress()
        else:
            tracker = NullTracker(max_images)

        category_target_counts = {cat: len(lst) for cat, lst in targets_by_category.items() if cat != "unknown"}
        category_processed = defaultdict(int)

        pages_scraped = 0
        consecutive_blocks = 0

        # ------------------------------------------------------------------
        # Optional managers — created only when config flags are set
        # ------------------------------------------------------------------
        browser_mgr: Optional[BrowserManager] = None
        antibot_mgr: Optional[AntiBotManager] = None
        session_mgr: Optional[SessionManager] = None

        if cfg.use_stealth or cfg.use_human_behavior:
            antibot_mgr = AntiBotManager(
                use_stealth=cfg.use_stealth,
                use_human_behavior=cfg.use_human_behavior,
            )

        if cfg.use_persistent_session:
            session_mgr = SessionManager(
                enabled=True,
                sessions_dir=".sessions",
                pool_size=cfg.session_pool_size,
                expiry_minutes=cfg.session_expiry_minutes,
            )

        # Build BrowserManager when any enhanced feature is active
        if any([
            cfg.launch_mode != "playwright",
            cfg.chrome_path,
            cfg.persistent_context,
            cfg.incognito,
            cfg.use_stealth,
        ]):
            browser_mgr = BrowserManager(
                launch_mode=cfg.launch_mode,
                chrome_path=cfg.chrome_path,
                persistent_context=cfg.persistent_context,
                incognito=cfg.incognito,
                randomize_viewport=True,
                randomize_timezone=cfg.use_stealth,
                randomize_locale=cfg.use_stealth,
                randomize_device_scale=cfg.use_stealth,
                randomize_color_scheme=cfg.use_stealth,
                randomize_language_headers=cfg.use_stealth,
            )

        async with BrowserSession(
            min_delay=self.config.min_delay_ms / 1000.0,
            max_delay=self.config.max_delay_ms / 1000.0,
            session_pool_size=self.config.session_pool_size,
            session_max_usage=self.config.session_max_usage_count,
            max_scroll_rounds=self.config.max_scroll_rounds,
            image_stabilization_rounds=self.config.image_stabilization_rounds,
            locale=self.config.locale,
            timezone_id=self.config.timezone_id,
            browser_manager=browser_mgr,
            antibot_manager=antibot_mgr,
            session_manager=session_mgr,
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
                resolve_target(target, self.config)
                storage_cat = target.storage_category
                
                # Mark category as exhausted if this is its last target
                if storage_cat:
                    category_processed[storage_cat] += 1
                    if category_processed[storage_cat] >= category_target_counts.get(storage_cat, 0):
                        tracker.category_exhausted[storage_cat] = True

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
                    t_start = time.perf_counter()
                    target_downloaded = 0
                    target_duplicate = 0
                    target_failed = 0
                    target_skipped = 0
                    products_found = 0
                    page = None

                    try:
                        page, response = await session.get_page(target.url, wait_until="domcontentloaded")
                        content = await page.content()
                        
                        http_status = response.status if response else 0
                        
                        logger.info("HTML SNIPPET FOR %s: %s", target.url, content[:1500])

                        # -------------------------------------------------------
                        # Block detection (Zara, Shein — config-driven)
                        # -------------------------------------------------------
                        if self.config.enable_block_detection:
                            block_status = classify_blocked_page(
                                http_status=http_status,
                                body_snippet=content[:1500],
                                portal=self.config,
                            )
                            if is_blocked(block_status):
                                consecutive_blocks += 1
                                
                                # Extract CloudFront Request ID for diagnostics
                                import re
                                cf_req_id_match = re.search(r"Request ID:\s*([a-zA-Z0-9_-]+)", content)
                                cf_req_id = cf_req_id_match.group(1) if cf_req_id_match else "Unknown"
                                
                                logger.warning(
                                    "[%s] Blocked (status=%s, http=%d), consecutive=%d. CF Request ID: %s",
                                    self.config.label, block_status, http_status, consecutive_blocks, cf_req_id
                                )
                                
                                # Save screenshot for diagnostics
                                try:
                                    debug_dir = "debug_blocks" if cfg.is_local else os.path.join(tempfile.gettempdir(), "debug_blocks")
                                    os.makedirs(debug_dir, exist_ok=True)
                                    await page.screenshot(path=os.path.join(debug_dir, f"blocked_{self.config.label}_{http_status}.png"))
                                    with open(os.path.join(debug_dir, f"blocked_{self.config.label}_{http_status}.html"), "w", encoding="utf-8") as f:
                                        f.write(content)
                                except Exception as e:
                                    logger.error("Failed to save debug screenshot: %s", e)
                                    
                                await session.close_page(page)
                                page = None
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

                        global_remaining = max_images - tracker.total_downloaded
                        cat_remaining = tracker.get_remaining_category_quota(storage_cat)
                        remaining = min(global_remaining, cat_remaining)
                        
                        images = await session.scroll_and_collect_images(
                            page,
                            self.config.fallback_selectors,
                            max_images=remaining,
                            portal_key=self.config.key,
                            wait_until_state=self.config.wait_until_state,
                        )
                        products_found = len(images)
                        req_context = page.context.request if self.config.use_browser_download else None
                        if not self.config.use_browser_download:
                            await session.close_page(page)
                            page = None
                        pages_scraped += 1

                        for img_data in images:
                            if tracker.should_stop_portal():
                                break
                                
                            if tracker.should_skip_storage_category(storage_cat):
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
                                storage_category=target.storage_category,
                            )

                            result = await pipeline.download(candidate, request_context=req_context)

                            if result.status == "success":
                                target_downloaded += 1
                                tracker.record_download(storage_cat, source_url)
                            elif result.status == "duplicate":
                                target_duplicate += 1
                                tracker.record_duplicate(source_url)
                            elif result.status == "skipped_out_of_scope":
                                target_skipped += 1
                            else:
                                target_failed += 1
                                tracker.record_failure(source_url)

                    finally:
                        if page and not page.is_closed():
                            await session.close_page(page)
                            page = None

                    tracker.log_progress()
                    
                    t_end = time.perf_counter()
                    elapsed = t_end - t_start
                    # Extract proxy status from environment variable or browser_mgr
                    proxy_enabled = "YES" if os.getenv("PROXY_URL") else "NO"
                    
                    # S3 Upload Status
                    s3_status = "SUCCESS" if target_failed == 0 and products_found > 0 else "PARTIAL" if target_downloaded > 0 else "FAILED/SKIPPED"
                    
                    logger.info(
                        "========================================\n"
                        "PORTAL TARGET COMPLETE\n"
                        "========================================\n"
                        f"Portal                 : {self.config.label}\n"
                        f"Category               : {storage_cat}\n"
                        f"Category URL           : {target.url}\n"
                        f"Page Number            : {target.page_number}\n"
                        f"Products Found         : {products_found}\n"
                        f"Images Downloaded      : {target_downloaded}\n"
                        f"Images Skipped         : {target_skipped}\n"
                        f"Duplicate Images       : {target_duplicate}\n"
                        f"Retry Count            : {target_failed} (Pipeline internally retries)\n"
                        f"Proxy Enabled/Disabled : {proxy_enabled}\n"
                        f"Elapsed Time           : {elapsed:.2f}s\n"
                        f"S3 Upload Status       : {s3_status}\n"
                        "========================================"
                    )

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
