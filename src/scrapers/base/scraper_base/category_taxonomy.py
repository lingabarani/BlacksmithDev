"""Category taxonomy for garment classification.

Implements the 6-category system: Mens/Womens/Kids x Clothes/Footwear.
Provides gender detection from text/URL signals and footwear detection.
"""
import re
from typing import Optional

STORAGE_CATEGORIES = {
    "MENS_CLOTHES": "Mens_Clothes",
    "MENS_FOOTWEAR": "Mens_Footwear",
    "WOMENS_CLOTHES": "Womens_Clothes",
    "WOMENS_FOOTWEAR": "Womens_Footwear",
    "KIDS_CLOTHES": "Kids_Clothes",
    "KIDS_FOOTWEAR": "Kids_Footwear",
}

ALL_STORAGE_CATEGORIES = list(STORAGE_CATEGORIES.values())

_ALIAS_MAP: dict[str, str] = {}
for _key, _val in STORAGE_CATEGORIES.items():
    _ALIAS_MAP[_val.lower().replace("-", "_").replace(" ", "_")] = _val
    _ALIAS_MAP[_val.lower()] = _val
    # Also add without 's' prefix variations
    alt = _val.lower().replace("mens_", "men_").replace("womens_", "women_")
    _ALIAS_MAP[alt] = _val

_FOOTWEAR_RE = re.compile(
    r"\b(boots?|sandals?|sneakers?|trainers?|shoes?|footwear|"
    r"formal shoes?|loafers?|moccasins?|slippers?|slides?)\b",
    re.IGNORECASE,
)

_NON_FOOTWEAR_ACCESSORY_RE = re.compile(
    r"\b(bags?|handbags?|totes?|jewelry|jewellery|necklaces?|bracelets?|"
    r"earrings?|rings?|watches?|belts?|sunglasses|wallets?|perfume|"
    r"beauty|cosmetics?)\b",
    re.IGNORECASE,
)

_KIDS_RE = re.compile(r"\b(kids?|children|boys?|girls?|baby)\b", re.IGNORECASE)
_WOMEN_RE = re.compile(r"\b(women|woman|womens|ladies|female)\b", re.IGNORECASE)
_MEN_RE = re.compile(r"\b(men|man|mens|male)\b", re.IGNORECASE)


def normalize_storage_category(value: Optional[str]) -> Optional[str]:
    """Normalize a string to a valid StorageCategory or return None."""
    if not value:
        return None
    normalized = value.strip().replace("-", "_").replace(" ", "_").lower()
    return _ALIAS_MAP.get(normalized)


def is_storage_category(value: Optional[str]) -> bool:
    return normalize_storage_category(value) is not None


def is_footwear_text(text: str) -> bool:
    return bool(_FOOTWEAR_RE.search(text))


def is_non_footwear_accessory_text(text: str) -> bool:
    return bool(_NON_FOOTWEAR_ACCESSORY_RE.search(text))


def gender_from_text(text: str) -> Optional[str]:
    """Detect gender from text. Returns 'men', 'women', 'kids', or None."""
    if _KIDS_RE.search(text):
        return "kids"
    if _WOMEN_RE.search(text):
        return "women"
    if _MEN_RE.search(text):
        return "men"
    return None


def gender_for_storage_category(category: str) -> str:
    if category.startswith("Mens_"):
        return "men"
    if category.startswith("Womens_"):
        return "women"
    return "kids"


def product_group_for_storage_category(category: str) -> str:
    return "footwear" if category.endswith("_Footwear") else "clothes"


def storage_category_from_signals(
    gender: Optional[str] = None,
    product_group: Optional[str] = None,
    category_key: str = "",
    url: str = "",
    category: str = "",
) -> Optional[str]:
    """Determine storage category from available signals."""
    text = f"{category_key} {url}".lower()

    resolved_product_group = product_group or ("footwear" if is_footwear_text(text) else "clothes")
    resolved_gender = gender or _gender_from_category(category) or gender_from_text(text)

    if not resolved_gender:
        return None

    if resolved_gender == "men":
        return STORAGE_CATEGORIES["MENS_FOOTWEAR"] if resolved_product_group == "footwear" else STORAGE_CATEGORIES["MENS_CLOTHES"]
    if resolved_gender == "women":
        return STORAGE_CATEGORIES["WOMENS_FOOTWEAR"] if resolved_product_group == "footwear" else STORAGE_CATEGORIES["WOMENS_CLOTHES"]
    return STORAGE_CATEGORIES["KIDS_FOOTWEAR"] if resolved_product_group == "footwear" else STORAGE_CATEGORIES["KIDS_CLOTHES"]


def _gender_from_category(category: str) -> Optional[str]:
    if category in ("men_clothes", "Mens_Clothes", "Mens_Footwear"):
        return "men"
    if category in ("women_clothes", "women_accessories", "Womens_Clothes", "Womens_Footwear"):
        return "women"
    if category in ("kids_clothes", "Kids_Clothes", "Kids_Footwear"):
        return "kids"
    return None
