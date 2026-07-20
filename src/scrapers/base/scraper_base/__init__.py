"""Scraper base library — shared utilities for all portal scrapers."""

from .models import ImageMetadata
from .browser import BrowserSession, BrowserManager
from .s3_writer import S3Writer
from .local_writer import LocalWriter
from .retry import retry, async_retry
from .target_tracker import TargetTracker, QuotaPlanner, NullTracker
from .portal_runner import PortalRunner
from .portal_config import PortalConfig, ScrapeTarget
from .config import BlacksmithConfig, get_config, reset_config
from .antibot_manager import AntiBotManager
from .session_manager import SessionManager
from .category_taxonomy import (
    STORAGE_CATEGORIES,
    ALL_STORAGE_CATEGORIES,
    is_footwear_text,
    gender_from_text,
    resolve_target,
)
from .request_pacing import pace_request, random_delay, backoff_for_blocked, reset_pacing
from .image_quality import assess_image_quality, is_placeholder_url, ImageQualityResult
from .deduplication import DeduplicationRegistry, RegistryEntry
from .blocked_page_classifier import (
    classify_blocked_page,
    is_blocked,
    should_retry_after_block,
    should_abort_portal,
    BLOCKED_NONE,
    BLOCKED_CAPTCHA,
    BLOCKED_RATE_LIMITED,
    BLOCKED_ACCESS_DENIED,
    BLOCKED_EMPTY_RESPONSE,
    BLOCKED_IP_BLOCKED,
    BLOCKED_PERIMETERX,
    BLOCKED_CLOUDFLARE_CHALLENGE,
    BLOCKED_VERIFICATION,
)
from .clothing_scope_filter import out_of_scope_reason, is_in_scope_for_trends
from .image_downloader import ImageDownloadPipeline, ImageCandidate, DownloadResult
from .url_generators import (
    generate_asos_targets,
    generate_hm_targets,
    generate_revolve_targets,
    generate_zara_targets,
    generate_hbx_targets,
    generate_mango_targets,
    generate_vogue_targets,
    generate_shein_targets,
    generate_all_targets,
)

__all__ = [
    # --- Models ---
    "ImageMetadata",
    # --- Browser ---
    "BrowserSession",
    "BrowserManager",
    # --- Writers ---
    "S3Writer",
    "LocalWriter",
    # --- Retry ---
    "retry",
    "async_retry",
    # --- Config ---
    "BlacksmithConfig",
    "get_config",
    "reset_config",
    "PortalConfig",
    "ScrapeTarget",
    # --- Anti-bot ---
    "AntiBotManager",
    # --- Session ---
    "SessionManager",
    # --- Portal orchestration ---
    "PortalRunner",
    "TargetTracker",
    "QuotaPlanner",
    "NullTracker",
    # --- Category taxonomy ---
    "STORAGE_CATEGORIES",
    "ALL_STORAGE_CATEGORIES",
    "normalize_storage_category",
    "is_storage_category",
    "is_footwear_text",
    "is_non_footwear_accessory_text",
    "gender_from_text",
    "gender_for_storage_category",
    "product_group_for_storage_category",
    "storage_category_from_signals",
    # --- Pacing ---
    "pace_request",
    "random_delay",
    "backoff_for_blocked",
    "reset_pacing",
    # --- Image quality ---
    "assess_image_quality",
    "is_placeholder_url",
    "ImageQualityResult",
    # --- Deduplication ---
    "DeduplicationRegistry",
    "RegistryEntry",
    # --- Blocked page detection ---
    "classify_blocked_page",
    "is_blocked",
    "should_retry_after_block",
    "should_abort_portal",
    "BLOCKED_NONE",
    "BLOCKED_CAPTCHA",
    "BLOCKED_RATE_LIMITED",
    "BLOCKED_ACCESS_DENIED",
    "BLOCKED_EMPTY_RESPONSE",
    "BLOCKED_IP_BLOCKED",
    "BLOCKED_PERIMETERX",
    "BLOCKED_CLOUDFLARE_CHALLENGE",
    "BLOCKED_VERIFICATION",
    # --- Scope filter ---
    "out_of_scope_reason",
    "is_in_scope_for_trends",
    # --- Image downloader ---
    "ImageDownloadPipeline",
    "ImageCandidate",
    "DownloadResult",
    # --- URL generators ---
    "generate_asos_targets",
    "generate_hm_targets",
    "generate_revolve_targets",
    "generate_zara_targets",
    "generate_hbx_targets",
    "generate_mango_targets",
    "generate_vogue_targets",
    "generate_shein_targets",
    "generate_all_targets",
]
