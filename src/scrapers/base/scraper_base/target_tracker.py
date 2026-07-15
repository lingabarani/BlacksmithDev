"""Target tracking and quota planning logic.

Provides QuotaPlanner for distributing the maximum image quota across
categories and source URLs, and TargetTracker for monitoring scraping progress.
"""
import logging
from collections import defaultdict
from typing import Optional, Dict

from .portal_config import PortalConfig, ScrapeTarget
from .category_taxonomy import storage_category_from_signals

logger = logging.getLogger(__name__)


class QuotaPlanner:
    """Calculates quotas for storage categories and source URLs."""

    # Default weights by portal (Priority 2)
    _PORTAL_DEFAULTS = {
        "asos": {
            "Mens_Clothes": 0.30, "Womens_Clothes": 0.30, "Kids_Clothes": 0.15,
            "Mens_Footwear": 0.10, "Womens_Footwear": 0.10, "Kids_Footwear": 0.05
        },
        "hbx": {
            "Mens_Clothes": 0.40, "Womens_Clothes": 0.40,
            "Mens_Footwear": 0.10, "Womens_Footwear": 0.10
        },
        "vogue": {
            "Womens_Clothes": 0.80, "Womens_Footwear": 0.20
        },
        "mango": {
            "Mens_Clothes": 0.30, "Womens_Clothes": 0.40, "Kids_Clothes": 0.30
        },
        "shein": {
            "Mens_Clothes": 0.30, "Womens_Clothes": 0.40, "Kids_Clothes": 0.30
        },
        "zara": {
            "Mens_Clothes": 0.30, "Womens_Clothes": 0.30, "Kids_Clothes": 0.15,
            "Mens_Footwear": 0.10, "Womens_Footwear": 0.10, "Kids_Footwear": 0.05
        },
        "hm": {
            "Mens_Clothes": 0.30, "Womens_Clothes": 0.30, "Kids_Clothes": 0.15,
            "Mens_Footwear": 0.10, "Womens_Footwear": 0.10, "Kids_Footwear": 0.05
        },
        "revolve": {
            "Mens_Clothes": 0.40, "Womens_Clothes": 0.40,
            "Mens_Footwear": 0.10, "Womens_Footwear": 0.10
        }
    }

    def __init__(self, config: PortalConfig, max_images: int, targets: list[ScrapeTarget]):
        self.config = config
        self.max_images = max_images
        self.targets = targets
        self.category_quotas: dict[str, int] = {}
        self.source_quotas: dict[str, int] = {}
        
        self._calculate_quotas()

    def _resolve_category(self, target: ScrapeTarget) -> Optional[str]:
        return storage_category_from_signals(
            gender=target.gender,
            category_key=target.category_key,
            url=target.source_url or target.url,
            category=target.category
        )

    def _calculate_quotas(self):
        # 1. Identify which storage categories are actually present in the targets
        present_categories = set()
        sources_by_category = defaultdict(set)
        
        for t in self.targets:
            cat = self._resolve_category(t)
            if cat:
                present_categories.add(cat)
                sources_by_category[cat].add(t.source_url or t.url)

        if not present_categories:
            logger.warning("No resolvable storage categories found in targets.")
            return

        # 2. Determine weights (Priority 1: Custom -> Priority 2: Default -> Priority 3: Equal)
        weights = {}
        if hasattr(self.config, "category_weights") and self.config.category_weights:
            weights = self.config.category_weights.copy()
        elif self.config.key in self._PORTAL_DEFAULTS:
            weights = self._PORTAL_DEFAULTS[self.config.key].copy()
        
        # Filter to only present categories
        filtered_weights = {k: v for k, v in weights.items() if k in present_categories}

        if not filtered_weights or sum(filtered_weights.values()) == 0:
            # Priority 3: Equal distribution
            filtered_weights = {k: 1.0 for k in present_categories}

        # 3. Normalize weights
        total_weight = sum(filtered_weights.values())
        if total_weight != 1.0:
            logger.info("Normalizing weights. Original total: %.2f", total_weight)
            filtered_weights = {k: v / total_weight for k, v in filtered_weights.items()}

        # 4. Distribute max_images across categories
        allocated = 0
        cat_items = list(filtered_weights.items())
        
        for i, (cat, weight) in enumerate(cat_items):
            if i == len(cat_items) - 1:
                # Last category gets the remainder to ensure exact match
                quota = self.max_images - allocated
            else:
                quota = int(round(self.max_images * weight))
            
            self.category_quotas[cat] = quota
            allocated += quota

        # 5. Distribute category quotas equally across their source URLs
        for cat, quota in self.category_quotas.items():
            sources = list(sources_by_category[cat])
            if not sources:
                continue
                
            base_quota = quota // len(sources)
            remainder = quota % len(sources)
            
            for i, src in enumerate(sources):
                self.source_quotas[src] = base_quota + (1 if i < remainder else 0)


class TargetTracker:
    """Tracks scraping progress and enforces quotas."""

    def __init__(self, planner: QuotaPlanner):
        self.planner = planner
        self.portal = planner.config.name
        
        self.total_downloaded = 0
        self.total_duplicate = 0
        self.total_rejected = 0
        self.total_failed = 0
        
        self.category_downloaded = defaultdict(int)
        self.source_downloaded = defaultdict(int)
        
        # Threshold for giving up on a category if no new images after X attempts
        self.abandon_threshold = 50
        self.source_attempts_since_success = defaultdict(int)

    def should_stop_portal(self) -> bool:
        return self.total_downloaded >= self.planner.max_images

    def should_skip_storage_category(self, category: str) -> bool:
        if not category:
            return True
        quota = self.planner.category_quotas.get(category, 0)
        return self.category_downloaded[category] >= quota

    def should_stop_source(self, source_url: str) -> bool:
        quota = self.planner.source_quotas.get(source_url, 0)
        if self.source_downloaded[source_url] >= quota:
            return True
        if self.source_attempts_since_success[source_url] >= self.abandon_threshold:
            return True
        return False

    def record_download(self, category: str, source_url: str):
        self.total_downloaded += 1
        if category:
            self.category_downloaded[category] += 1
        if source_url:
            self.source_downloaded[source_url] += 1
            self.source_attempts_since_success[source_url] = 0

    def record_duplicate(self, source_url: str):
        self.total_duplicate += 1
        if source_url:
            self.source_attempts_since_success[source_url] += 1

    def record_rejected(self, source_url: str):
        self.total_rejected += 1
        if source_url:
            self.source_attempts_since_success[source_url] += 1

    def record_failure(self, source_url: str):
        self.total_failed += 1
        if source_url:
            self.source_attempts_since_success[source_url] += 1

    def log_progress(self):
        logger.info("=== %s Progress ===", self.portal.upper())
        logger.info("Overall: %d / %d", self.total_downloaded, self.planner.max_images)
        for cat, quota in self.planner.category_quotas.items():
            down = self.category_downloaded[cat]
            if quota > 0:
                pct = (down / quota) * 100
                status = "Completed" if down >= quota else "InProgress"
                if down >= quota:
                    logger.info("Category %s: %d / %d (%.1f%%) - %s. Skipping remaining URLs.", cat, down, quota, pct, status)
                else:
                    logger.info("Category %s: %d / %d (%.1f%%) - %s", cat, down, quota, pct, status)


class NullTracker:
    """Null-object tracker for portals without quota planning.

    Exposes the same interface as TargetTracker so PortalRunner.run_portal()
    never needs an ``if tracker:`` branch.  Behaviour is identical to the
    original sequential ``total_downloaded >= max_images`` stopping logic.
    """

    def __init__(self, max_images: int):
        self.max_images = max_images
        self.total_downloaded = 0
        self.total_duplicate = 0
        self.total_rejected = 0
        self.total_failed = 0

    # ------------------------------------------------------------------ #
    # Stopping conditions
    # ------------------------------------------------------------------ #

    def should_stop_portal(self) -> bool:
        return self.total_downloaded >= self.max_images

    def should_skip_storage_category(self, category: str) -> bool:  # noqa: ARG002
        return False  # no per-category quota in legacy mode

    def should_stop_source(self, source_url: str) -> bool:  # noqa: ARG002
        return False  # no per-source quota in legacy mode

    # ------------------------------------------------------------------ #
    # Recording
    # ------------------------------------------------------------------ #

    def record_download(self, category: str, source_url: str) -> None:  # noqa: ARG002
        self.total_downloaded += 1

    def record_duplicate(self, source_url: str) -> None:  # noqa: ARG002
        self.total_duplicate += 1

    def record_rejected(self, source_url: str) -> None:  # noqa: ARG002
        self.total_rejected += 1

    def record_failure(self, source_url: str) -> None:  # noqa: ARG002
        self.total_failed += 1

    def log_progress(self) -> None:
        pass  # silent — legacy portals do not emit per-category logs
