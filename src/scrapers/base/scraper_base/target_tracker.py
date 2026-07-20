"""Target tracking logic.

Provides TargetTracker for monitoring scraping progress and enforcing quotas
across overall limit, category limits, and source URL limits.
"""
import logging
from collections import defaultdict
from .quota_planner import QuotaPlanner

logger = logging.getLogger(__name__)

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
        self.category_exhausted = defaultdict(bool)

        
        # Threshold for giving up on a source if no new images after X attempts
        self.abandon_threshold = 50
        self.source_attempts_since_success = defaultdict(int)

    def should_stop_portal(self) -> bool:
        """Stop if overall target is reached."""
        return self.total_downloaded >= self.planner.max_images

    def get_dynamic_category_quota(self, category: str) -> int:
        """Calculate the dynamic quota based on unused quota from exhausted categories."""
        if not category:
            return 0
            
        base_quota = self.planner.category_quotas.get(category, 0)
        
        unused_quota = 0
        active_weight = 0.0
        
        # We need the original weights from config to calculate proportional share
        weights = self.planner.config.category_weights or {}
        
        for cat, quota in self.planner.category_quotas.items():
            if self.category_exhausted[cat]:
                unused = max(0, quota - self.category_downloaded[cat])
                unused_quota += unused
            else:
                active_weight += weights.get(cat, 1.0)
                
        # If there's no unused quota to redistribute, or this category is exhausted,
        # or it has no weight, we stick to the base quota.
        if unused_quota <= 0 or self.category_exhausted[category] or active_weight == 0:
            return base_quota
            
        cat_weight = weights.get(category, 1.0)
        bonus = int(unused_quota * (cat_weight / active_weight))
        
        return base_quota + bonus

    def get_remaining_category_quota(self, category: str) -> int:
        """Get the exact number of images a category is still allowed to download."""
        if not category:
            return 0
        dynamic_quota = self.get_dynamic_category_quota(category)
        return max(0, dynamic_quota - self.category_downloaded[category])

    def should_skip_storage_category(self, category: str) -> bool:
        """Skip if category's dynamic quota is reached."""
        if not category:
            return True
        return self.category_downloaded[category] >= self.get_dynamic_category_quota(category)

    def should_stop_source(self, source_url: str) -> bool:
        """Skip if URL quota is reached or if abandoned due to failures."""
        if self.planner.config.enforce_source_quotas:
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
        for cat, base_quota in self.planner.category_quotas.items():
            down = self.category_downloaded[cat]
            dyn_quota = self.get_dynamic_category_quota(cat)
            
            if base_quota > 0:
                pct = (down / dyn_quota) * 100 if dyn_quota > 0 else 0
                if self.category_exhausted[cat]:
                    status = "Exhausted"
                else:
                    status = "Completed" if down >= dyn_quota else "InProgress"
                    
                if down >= dyn_quota or self.category_exhausted[cat]:
                    logger.info("Category %s: %d / %d (Base: %d) (%.1f%%) - %s. Skipping remaining URLs.", cat, down, dyn_quota, base_quota, pct, status)
                else:
                    logger.info("Category %s: %d / %d (Base: %d) (%.1f%%) - %s", cat, down, dyn_quota, base_quota, pct, status)

class NullTracker:
    """Null-object tracker for when target tracking isn't strictly enforced.
    
    This acts as a fallback but mirrors TargetTracker.
    """
    def __init__(self, max_images: int):
        self.max_images = max_images
        self.total_downloaded = 0
        self.total_duplicate = 0
        self.total_rejected = 0
        self.total_failed = 0

    def should_stop_portal(self) -> bool:
        return self.total_downloaded >= self.max_images

    def should_skip_storage_category(self, category: str) -> bool:
        return False
        
    def get_remaining_category_quota(self, category: str) -> int:
        return max(0, self.max_images - self.total_downloaded)

    def should_stop_source(self, source_url: str) -> bool:
        return False

    def record_download(self, category: str, source_url: str) -> None:
        self.total_downloaded += 1

    def record_duplicate(self, source_url: str) -> None:
        self.total_duplicate += 1

    def record_rejected(self, source_url: str) -> None:
        self.total_rejected += 1

    def record_failure(self, source_url: str) -> None:
        self.total_failed += 1

    def log_progress(self) -> None:
        pass
