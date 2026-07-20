"""Quota planning logic for target distribution.

Distributes the overall target images across storage categories based on weights,
and then evenly distributes category quotas across source URLs.
"""
import logging
from typing import Dict, List
from .portal_config import PortalConfig, ScrapeTarget
from .category_taxonomy import resolve_target

logger = logging.getLogger(__name__)

class QuotaPlanner:
    """Calculates quotas for storage categories and source URLs."""

    def __init__(self, config: PortalConfig, max_images: int, targets: List[ScrapeTarget]):
        self.config = config
        self.max_images = max_images
        self.targets = targets
        self.category_quotas: Dict[str, int] = {}
        self.source_quotas: Dict[str, int] = {}
        
        self._calculate_quotas()

    def _calculate_quotas(self):
        # 1. Resolve all targets and group by storage category
        sources_by_category = {}
        
        for t in self.targets:
            # The category mapper enriches the target with storage_category
            resolve_target(t, self.config)
            cat = t.storage_category
            if not cat:
                continue
                
            if cat not in sources_by_category:
                sources_by_category[cat] = set()
            sources_by_category[cat].add(t.source_url or t.url)

        present_categories = set(sources_by_category.keys())

        if not present_categories:
            logger.warning("No resolvable storage categories found in targets.")
            return

        # 2. Read category weights from PortalConfig
        weights = {}
        if self.config.category_weights:
            weights = self.config.category_weights.copy()
            
        # Filter to only present categories, in case config defines weights for missing categories
        filtered_weights = {k: v for k, v in weights.items() if k in present_categories}

        # If no valid weights, distribute equally among present categories
        if not filtered_weights or sum(filtered_weights.values()) == 0:
            filtered_weights = {k: 1.0 for k in present_categories}

        # 3. Normalize weights to ensure they total 1.0 (100%)
        total_weight = sum(filtered_weights.values())
        if total_weight != 1.0:
            logger.info("Normalizing weights. Original total: %.2f", total_weight)
            filtered_weights = {k: v / total_weight for k, v in filtered_weights.items()}

        # 4. Distribute max_images across categories deterministically
        allocated = 0
        # Sort items to ensure deterministic rounding
        cat_items = sorted(filtered_weights.items())
        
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
            # Sort sources deterministically
            sources = sorted(list(sources_by_category[cat]))
            if not sources:
                continue
                
            base_quota = quota // len(sources)
            remainder = quota % len(sources)
            
            for i, src in enumerate(sources):
                self.source_quotas[src] = base_quota + (1 if i < remainder else 0)
