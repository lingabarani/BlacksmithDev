"""Scraper base library — shared utilities for all portal scrapers."""

from .models import ImageMetadata
from .browser import BrowserSession
from .s3_writer import S3Writer
from .retry import retry, async_retry
from .target_tracker import TargetTracker, QuotaPlanner, NullTracker
from .portal_runner import PortalRunner
from .proxy_manager import ProxyManager
from .portal_config import PortalConfig, ScrapeTarget
from .category_taxonomy import (
    STORAGE_CATEGORIES,
    ALL_STORAGE_CATEGORIES,
    normalize_storage_category,
    is_storage_category,
    is_footwear_text,
    is_non_footwear_accessory_text,
    gender_from_text,
    gender_for_storage_category,
    product_group_for_storage_category,
    storage_category_from_signals,
)
from .request_pacing import pace_request, random_delay, backoff_for_blocked, reset_pacing
from .image_quality import assess_image_quality, is_placeholder_url, ImageQualityResult
from .deduplication import DeduplicationRegistry, RegistryEntry
from .blocked_page_classifier import (
    classify_blocked_page,
    is_blocked,
    should_retry_after_block,
    should_abort_portal,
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
    "ImageMetadata",
    "BrowserSession",
    "S3Writer",
    "retry",
    "async_retry",
    "PortalConfig",
    "ScrapeTarget",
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
    "pace_request",
    "random_delay",
    "backoff_for_blocked",
    "reset_pacing",
    "assess_image_quality",
    "is_placeholder_url",
    "ImageQualityResult",
    "DeduplicationRegistry",
    "RegistryEntry",
    "classify_blocked_page",
    "is_blocked",
    "should_retry_after_block",
    "should_abort_portal",
    "out_of_scope_reason",
    "is_in_scope_for_trends",
    "ImageDownloadPipeline",
    "ImageCandidate",
    "DownloadResult",
    "generate_asos_targets",
    "generate_hm_targets",
    "generate_revolve_targets",
    "generate_zara_targets",
    "generate_hbx_targets",
    "generate_mango_targets",
    "generate_vogue_targets",
    "generate_shein_targets",
    "generate_all_targets",
    "TargetTracker",
    "QuotaPlanner",
    "NullTracker",
    "PortalRunner",
    "ProxyManager",
]
