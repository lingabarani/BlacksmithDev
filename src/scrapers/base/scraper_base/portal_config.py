"""Portal configuration dataclasses.

Each portal scraper uses a PortalConfig to define its behavior:
selectors, delays, session parameters, and target URLs.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ScrapeTarget:
    """A single URL to scrape with associated metadata."""
    portal: str
    category: str
    url: str
    source_url: str = ""
    page_number: int = 1
    category_key: str = ""
    gender: str = ""
    catalog_category: str = ""
    subcategory: str = ""
    position: str = ""
    garment_types: list[str] = field(default_factory=list)
    priority_group: str = "clothing_priority"
    collection_label: str = ""
    storage_category: str = ""
    kids_gender: str = ""
    selectors: list[str] = field(default_factory=list)
    is_fallback: bool = False
    source_type: str = ""
    start_page: int = 1
    end_page: int = 1
    breadcrumb: str = ""
    source_name: str = ""
    product_group: str = ""


@dataclass
class PortalConfig:
    """Configuration for a single portal scraper."""
    key: str
    name: str
    label: str
    base_url: str
    scrape_targets: list[ScrapeTarget] = field(default_factory=list)
    expected_hostnames: list[str] = field(default_factory=list)
    fallback_selectors: list[str] = field(default_factory=list)
    blocked_page_indicators: list[str] = field(default_factory=lambda: [
        "captcha", "access denied", "verify you are human", "blocked"
    ])
    max_images_per_portal: int = 300
    session_pool_size: int = 4
    session_max_usage_count: int = 20
    min_delay_ms: int = 1500
    max_delay_ms: int = 3000
    max_scroll_rounds: int = 15
    image_stabilization_rounds: int = 5
    referer: str = ""
    product_path_patterns: list[str] = field(default_factory=list)
    category_weights: dict[str, float] = field(default_factory=dict)
    default_category: str = ""
    # --- Page Loading ---
    wait_until_state: str = "networkidle"
    # --- Quota planner feature flag (ASOS only during validation) ---
    use_quota_planner: bool = False
    enforce_source_quotas: bool = True
    # --- Image Validation Strictness ---
    strict_detail_filtering: bool = True
    # --- Portal-specific JS render wait (replaces PortalRunner constructor params) ---
    wait_selector: str = ""
    wait_timeout_ms: int = 10_000
    wait_fallback_sec: float = 3.0
    # --- Block detection (Zara, Shein) ---
    enable_block_detection: bool = False
    max_consecutive_blocks: int = 3
    # --- Anti-bot, proxy, and session persistence configuration ---
    proxies: list[str] = field(default_factory=list)
    storage_state_path: str = ""
    locale: str = "en-US"
    timezone_id: str = "America/New_York"
    # --- Browser context image download (Vogue WAF bypass without proxies) ---
    use_browser_download: bool = False
