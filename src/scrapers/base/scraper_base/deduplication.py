"""Image deduplication system.

Implements SHA-256 based deduplication with:
- In-memory current-run dedup (fast, no I/O)
- Cross-week registry via DynamoDB (for persistent dedup across runs)
- Fallback to local JSON file when running locally
"""
import hashlib
import json
import logging
import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class RegistryEntry:
    """A record in the deduplication registry."""
    image_id: str
    sha256: str
    first_seen_week: str
    first_seen_portal: str
    first_seen_image_url: str
    s3_key: str
    first_seen_timestamp: str
    product_code: str = ""


class DeduplicationRegistry:
    """Manages image deduplication across runs.

    In ECS Fargate (production), uses DynamoDB.
    In local development, uses a JSON file.
    """

    def __init__(self, backend: str = "auto"):
        """Initialize registry.

        Args:
            backend: "dynamodb", "local", or "auto" (detects from env).
        """
        self._current_run_hashes: set[str] = set()
        self._backend = backend if backend != "auto" else self._detect_backend()
        self._local_registry: Optional[dict] = None
        self._local_path = os.environ.get(
            "DEDUP_REGISTRY_PATH",
            str(Path.cwd() / "data" / "index" / "image_registry.json"),
        )
        self._table_name = os.environ.get("DEDUP_TABLE_NAME", "blacksmith-image-registry")

    def _detect_backend(self) -> str:
        if os.environ.get("AWS_EXECUTION_ENV") or os.environ.get("ECS_CONTAINER_METADATA_URI"):
            return "dynamodb"
        return "local"

    def compute_hash(self, image_bytes: bytes) -> str:
        """Compute SHA-256 hash of image bytes."""
        return hashlib.sha256(image_bytes).hexdigest()

    def is_duplicate_current_run(self, image_hash: str) -> bool:
        """Check if hash was already seen in this run."""
        return image_hash in self._current_run_hashes

    def mark_seen_current_run(self, image_hash: str) -> None:
        """Mark hash as seen in this run."""
        self._current_run_hashes.add(image_hash)

    async def lookup(self, image_hash: str) -> Optional[RegistryEntry]:
        """Look up image hash in persistent registry."""
        if self._backend == "dynamodb":
            return await self._lookup_dynamodb(image_hash)
        return self._lookup_local(image_hash)

    async def register(self, entry: RegistryEntry) -> None:
        """Add a new entry to the persistent registry."""
        self.mark_seen_current_run(entry.sha256)
        if self._backend == "dynamodb":
            await self._register_dynamodb(entry)
        else:
            self._register_local(entry)

    def reset(self) -> None:
        """Reset in-memory state."""
        self._current_run_hashes.clear()
        self._local_registry = None

    # --- Local JSON backend ---

    def _load_local_registry(self) -> dict:
        if self._local_registry is not None:
            return self._local_registry
        try:
            with open(self._local_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                self._local_registry = data.get("images", {})
        except FileNotFoundError:
            self._local_registry = {}
        except Exception as e:
            logger.warning("Failed to load local registry: %s", e)
            self._local_registry = {}
        return self._local_registry

    def _save_local_registry(self) -> None:
        if self._local_registry is None:
            return
        path = Path(self._local_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "images": self._local_registry}, f, indent=2)

    def _lookup_local(self, image_hash: str) -> Optional[RegistryEntry]:
        registry = self._load_local_registry()
        entry_data = registry.get(image_hash)
        if not entry_data:
            return None
        return RegistryEntry(
            image_id=entry_data.get("image_id", image_hash),
            sha256=entry_data.get("sha256", image_hash),
            first_seen_week=entry_data.get("first_seen_week", ""),
            first_seen_portal=entry_data.get("first_seen_portal", ""),
            first_seen_image_url=entry_data.get("first_seen_image_url", ""),
            s3_key=entry_data.get("original_s3_key", entry_data.get("s3_key", "")),
            first_seen_timestamp=entry_data.get("first_seen_timestamp", ""),
            product_code=entry_data.get("product_code", ""),
        )

    def _register_local(self, entry: RegistryEntry) -> None:
        registry = self._load_local_registry()
        registry[entry.sha256] = {
            "image_id": entry.image_id,
            "sha256": entry.sha256,
            "first_seen_week": entry.first_seen_week,
            "first_seen_portal": entry.first_seen_portal,
            "first_seen_image_url": entry.first_seen_image_url,
            "original_s3_key": entry.s3_key,
            "first_seen_timestamp": entry.first_seen_timestamp,
            "product_code": entry.product_code,
        }
        self._save_local_registry()

    # --- DynamoDB backend ---

    async def _lookup_dynamodb(self, image_hash: str) -> Optional[RegistryEntry]:
        try:
            import boto3
            dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
            table = dynamodb.Table(self._table_name)
            response = table.get_item(Key={"sha256": image_hash})
            item = response.get("Item")
            if not item:
                return None
            return RegistryEntry(
                image_id=item.get("image_id", image_hash),
                sha256=image_hash,
                first_seen_week=item.get("first_seen_week", ""),
                first_seen_portal=item.get("first_seen_portal", ""),
                first_seen_image_url=item.get("first_seen_image_url", ""),
                s3_key=item.get("s3_key", ""),
                first_seen_timestamp=item.get("first_seen_timestamp", ""),
                product_code=item.get("product_code", ""),
            )
        except Exception as e:
            logger.warning("DynamoDB lookup failed: %s", e)
            return None

    async def _register_dynamodb(self, entry: RegistryEntry) -> None:
        try:
            import boto3
            dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
            table = dynamodb.Table(self._table_name)
            table.put_item(
                Item={
                    "sha256": entry.sha256,
                    "image_id": entry.image_id,
                    "first_seen_week": entry.first_seen_week,
                    "first_seen_portal": entry.first_seen_portal,
                    "first_seen_image_url": entry.first_seen_image_url,
                    "s3_key": entry.s3_key,
                    "first_seen_timestamp": entry.first_seen_timestamp,
                    "product_code": entry.product_code,
                },
                ConditionExpression="attribute_not_exists(sha256)",
            )
        except Exception as e:
            # Condition check failure means it already exists — not an error
            if "ConditionalCheckFailedException" not in str(type(e).__name__):
                logger.warning("DynamoDB register failed: %s", e)
