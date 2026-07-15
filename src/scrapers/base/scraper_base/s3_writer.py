"""S3 writer with week/portal/category partitioned paths.

Uploads images and metadata JSON to S3 following the partition structure:
  s3://bucket/raw-images/{week_id}/{portal}/{storage_category}/{image_hash}.jpg
"""
import hashlib
import json
import logging
from typing import Optional

import boto3

from .models import ImageMetadata

logger = logging.getLogger(__name__)


class S3Writer:
    """Uploads images and metadata JSON to S3."""

    def __init__(self, bucket: str, region: str = "us-east-1"):
        self._bucket = bucket
        self._s3 = boto3.client("s3", region_name=region)

    @property
    def bucket_name(self) -> str:
        return self._bucket

    def upload_image(self, image_bytes: bytes, metadata: ImageMetadata) -> str:
        """Upload image bytes and write metadata sidecar. Returns S3 URI."""
        image_key = metadata.s3_path.replace(f"s3://{self._bucket}/", "")
        self._s3.put_object(
            Bucket=self._bucket,
            Key=image_key,
            Body=image_bytes,
            ContentType="image/jpeg",
        )
        metadata_key = image_key.replace(".jpg", ".json")
        self._s3.put_object(
            Bucket=self._bucket,
            Key=metadata_key,
            Body=metadata.to_json().encode("utf-8"),
            ContentType="application/json",
        )
        logger.debug("Uploaded %s to s3://%s/%s", metadata.image_id[:8], self._bucket, image_key)
        return metadata.s3_path

    def upload_image_to_key(
        self,
        image_bytes: bytes,
        s3_key: str,
        metadata: ImageMetadata,
    ) -> str:
        """Upload image bytes to a specific S3 key with metadata sidecar."""
        self._s3.put_object(
            Bucket=self._bucket,
            Key=s3_key,
            Body=image_bytes,
            ContentType="image/jpeg",
        )
        metadata_key = s3_key.replace(".jpg", ".json")
        self._s3.put_object(
            Bucket=self._bucket,
            Key=metadata_key,
            Body=metadata.to_json().encode("utf-8"),
            ContentType="application/json",
        )
        logger.debug("Uploaded %s to s3://%s/%s", metadata.image_id[:8], self._bucket, s3_key)
        return f"s3://{self._bucket}/{s3_key}"

    def build_s3_key(
        self,
        week_id: str,
        portal_id: str,
        storage_category: str,
        filename: str,
    ) -> str:
        """Build the S3 key following partition structure."""
        return f"raw-images/{week_id}/{portal_id}/{storage_category}/{filename}"

    def upload_manifest(
        self,
        week_id: str,
        portal_id: str,
        manifest: dict,
    ) -> str:
        """Upload a scraping manifest/report for a portal run."""
        key = f"manifests/{week_id}/{portal_id}/manifest.json"
        self._s3.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
        )
        return f"s3://{self._bucket}/{key}"

    @staticmethod
    def compute_hash(image_bytes: bytes) -> str:
        """Compute SHA-256 hash of image bytes."""
        return hashlib.sha256(image_bytes).hexdigest()
