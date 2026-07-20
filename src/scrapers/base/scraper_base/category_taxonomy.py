"""Category taxonomy and generic mapping framework.

Implements the 6-category system: Mens/Womens/Kids x Clothes/Footwear.
Provides generic, regex-based gender and product type detection.
"""
import re
from typing import Optional, Dict
from .portal_config import ScrapeTarget, PortalConfig

STORAGE_CATEGORIES = {
    "MENS_CLOTHES": "Mens_Clothes",
    "MENS_FOOTWEAR": "Mens_Footwear",
    "WOMENS_CLOTHES": "Womens_Clothes",
    "WOMENS_FOOTWEAR": "Womens_Footwear",
    "KIDS_CLOTHES": "Kids_Clothes",
    "KIDS_FOOTWEAR": "Kids_Footwear",
}

ALL_STORAGE_CATEGORIES = list(STORAGE_CATEGORIES.values())

# Regexes based on prompt requirements
_KIDS_RE = re.compile(r"\b(kids?|children|boys?|girls?|baby|infant|toddler)\b", re.IGNORECASE)
_WOMEN_RE = re.compile(r"\b(women|woman|womens|ladies|female)\b", re.IGNORECASE)
_MEN_RE = re.compile(r"\b(men|man|mens|male)\b", re.IGNORECASE)

from .clothing_scope_filter import _is_footwear_context

def is_footwear_text(text: str) -> bool:
    return _is_footwear_context(text)

def gender_from_text(text: str) -> Optional[str]:
    """Detect gender from text. Priority: Kids -> Women -> Men."""
    if _KIDS_RE.search(text):
        return "kids"
    if _WOMEN_RE.search(text):
        return "women"
    if _MEN_RE.search(text):
        return "men"
    return None

def resolve_target(target: ScrapeTarget, config: PortalConfig) -> ScrapeTarget:
    """
    Enrich the ScrapeTarget with generic Category Mapper logic.
    Resolution Order:
    1. Explicit gender from PortalConfig (if config specifies a default, but ScrapeTarget's own gender takes priority if set by portal config generator? Wait, prompt says: "1. Explicit gender passed by portal config")
       Let's assume target.gender is the explicit gender passed by portal config.
    2. Category string (target.category)
    3. Breadcrumb (target.breadcrumb)
    4. URL (target.url)
    5. Category Key (target.category_key)
    6. Portal Default (config.default_category)
    """
    # 1. Product Group Resolution
    # We combine all text signals to detect footwear.
    text_signals = [
        target.category,
        target.breadcrumb,
        target.url,
        target.category_key
    ]
    combined_text = " ".join(s for s in text_signals if s).replace("-", " ").replace("_", " ").lower()
    
    if target.product_group:
        resolved_product_group = target.product_group
    else:
        resolved_product_group = "footwear" if is_footwear_text(combined_text) else "clothes"
    
    target.product_group = resolved_product_group

    # 2. Gender Resolution (Priority order)
    resolved_gender = None
    
    # Priority 1: Explicit gender from portal config (generator)
    if target.gender:
        resolved_gender = target.gender
    
    # Priority 2: Category string
    if not resolved_gender and target.category:
        resolved_gender = gender_from_text(target.category)
        
    # Priority 3: Breadcrumb
    if not resolved_gender and target.breadcrumb:
        resolved_gender = gender_from_text(target.breadcrumb)
        
    # Priority 4: URL
    if not resolved_gender and target.url:
        # Use url path and query, replace delimiters
        url_text = target.url.replace("-", " ").replace("/", " ").replace("_", " ")
        resolved_gender = gender_from_text(url_text)
        
    # Priority 5: Category Key
    if not resolved_gender and target.category_key:
        key_text = target.category_key.replace("_", " ").replace("-", " ")
        resolved_gender = gender_from_text(key_text)
        
    # Priority 6: Portal default
    if not resolved_gender and config.default_category:
        resolved_gender = gender_from_text(config.default_category)

    if resolved_gender:
        target.gender = resolved_gender
    else:
        # Fallback if absolutely no signal found (should not happen with good defaults)
        target.gender = "women"

    # 3. Storage Category Resolution
    if target.gender == "men":
        storage = STORAGE_CATEGORIES["MENS_FOOTWEAR"] if target.product_group == "footwear" else STORAGE_CATEGORIES["MENS_CLOTHES"]
    elif target.gender == "women":
        storage = STORAGE_CATEGORIES["WOMENS_FOOTWEAR"] if target.product_group == "footwear" else STORAGE_CATEGORIES["WOMENS_CLOTHES"]
    else:
        storage = STORAGE_CATEGORIES["KIDS_FOOTWEAR"] if target.product_group == "footwear" else STORAGE_CATEGORIES["KIDS_CLOTHES"]
        
    target.storage_category = storage
    
    # Ensure source_name is set
    if not target.source_name:
        target.source_name = target.portal

    return target
