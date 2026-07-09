from dataclasses import dataclass, asdict
import json


@dataclass
class ImageMetadata:
    """Metadata written alongside each scraped image in S3."""
    image_id: str        # SHA-256 hash of image bytes
    portal_id: str       # e.g. "asos", "zara"
    week_id: str         # ISO week format: "2024-W01"
    source_url: str      # Original image URL on the portal
    s3_path: str         # Full S3 URI: s3://bucket/raw-images/{week}/{portal}/{category}/{image_id}.jpg
    category: str        # Hombre | Mujer | Infantil
    position: str        # Prenda superior | Prenda inferior | Calzado
    scraped_at: str      # ISO 8601 timestamp
    content_hash: str    # SHA-256 hex digest (same as image_id)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)
