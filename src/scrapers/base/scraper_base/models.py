"""Data models for scraper output.

ImageMetadata is the core record written alongside each scraped image.
"""
from dataclasses import dataclass, asdict, field
import json
from typing import Optional


@dataclass
class ImageMetadata:
    """Metadata written alongside each scraped image in S3."""
    image_id: str            # SHA-256 hash of image bytes
    portal_id: str           # e.g. "asos", "zara"
    week_id: str             # ISO week format: "2024-W01"
    source_url: str          # Original image URL on the portal
    s3_path: str             # Full S3 URI
    category: str            # Storage category e.g. "Mens_Clothes"
    position: str            # "Prenda superior" | "Prenda inferior" | "Calzado"
    scraped_at: str          # ISO 8601 timestamp
    content_hash: str        # SHA-256 hex digest (same as image_id)
    # Extended fields
    gender: str = ""
    subcategory: str = ""
    garment_type: str = ""
    catalog_category: str = ""
    category_key: str = ""
    product_url: str = ""
    page_url: str = ""
    page_number: int = 0
    image_width: int = 0
    image_height: int = 0
    file_size_bytes: int = 0
    quality_score: float = 0.0
    product_code: str = ""
    alt_text: str = ""
    product_text: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)

    def to_dict(self) -> dict:
        return asdict(self)
