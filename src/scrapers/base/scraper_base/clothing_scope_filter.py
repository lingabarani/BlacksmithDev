"""Clothing scope filter.

Determines whether an image candidate is within scope for trend analysis.
Filters out non-clothing items like accessories, jewelry, bags, beauty products.
"""
import re
from typing import Optional

_OUT_OF_SCOPE_RE = re.compile(
    r"\b(perfume|cologne|fragrance|beauty|cosmetics?|makeup|"
    r"skincare|hair care|candle|home decor|furniture|"
    r"phone case|tech accessor|electronics?|"
    r"pet|dog|cat|animal|"
    r"gift card|voucher|e-gift|"
    r"sticker|poster|book|magazine|"
    r"vitamin|supplement|food|drink|"
    r"cleaning|detergent|"
    r"luggage|suitcase|travel bag)\b",
    re.IGNORECASE,
)

_ACCESSORY_ONLY_RE = re.compile(
    r"\b(bags?|handbags?|totes?|backpacks?|clutch|"
    r"jewelry|jewellery|necklaces?|bracelets?|earrings?|"
    r"rings?|watches?|belts?|sunglasses|"
    r"wallets?|purses?|scarves?|scarf|"
    r"hats?|caps?|beanies?|headbands?|"
    r"gloves?|mittens?|umbrellas?|"
    r"ties?|bow ties?|cufflinks?|"
    r"keychains?|hair accessories?)\b",
    re.IGNORECASE,
)


def out_of_scope_reason(
    image_url: str = "",
    product_url: str = "",
    product_text: str = "",
    alt_text: str = "",
    category_key: str = "",
    catalog_category: str = "",
) -> Optional[str]:
    """Check if a candidate image is out of scope for fashion trend analysis.

    Returns the reason string if out of scope, or None if in scope.
    """
    combined = f"{image_url} {product_url} {product_text} {alt_text} {category_key}"

    # Always out of scope: non-fashion items
    if _OUT_OF_SCOPE_RE.search(combined):
        return "non_fashion_product"

    # Accessories are out of scope unless the catalog category is explicitly footwear
    if catalog_category in ("accessories",) and not _is_footwear_context(combined):
        # Check if it's a general accessory (not footwear)
        if _ACCESSORY_ONLY_RE.search(combined):
            return "accessory_not_clothing"

    return None


def is_in_scope_for_trends(
    image_url: str = "",
    product_url: str = "",
    product_text: str = "",
    alt_text: str = "",
    category_key: str = "",
    catalog_category: str = "",
) -> bool:
    """Check if candidate is in scope for trend analysis."""
    return out_of_scope_reason(
        image_url=image_url,
        product_url=product_url,
        product_text=product_text,
        alt_text=alt_text,
        category_key=category_key,
        catalog_category=catalog_category,
    ) is None


def _is_footwear_context(text: str) -> bool:
    """Check if the text indicates footwear (which IS in scope)."""
    return bool(re.search(
        r"\b(boots?|sandals?|sneakers?|trainers?|shoes?|footwear|"
        r"loafers?|moccasins?|slippers?|slides?|heels?|flats?|"
        r"mary janes?|espadrilles?|platforms?)\b",
        text,
        re.IGNORECASE,
    ))
