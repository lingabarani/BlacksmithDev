"""Local filesystem writer — drop-in replacement for ``S3Writer``.

When ``RUN_MODE=local``, images and metadata are written to the local
filesystem instead of S3.  The API surface mirrors ``S3Writer`` exactly
so that ``PortalRunner`` can swap writers without any other code changes.

Output structure::

    {local_output_dir}/raw-images/{week_id}/{portal}/{category}/{hash}.jpg
    {local_output_dir}/raw-images/{week_id}/{portal}/{category}/{hash}.json
    {local_output_dir}/manifests/{week_id}/{portal}/manifest.json
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Optional

from .models import ImageMetadata

logger = logging.getLogger(__name__)


class LocalWriter:
    """Writes images and metadata to the local filesystem.

    API-compatible with ``S3Writer`` — can be used as a drop-in replacement.

    Parameters
    ----------
    output_dir:
        Root directory for output files.  Defaults to ``./output``.
    bucket:
        Logical bucket name (used only in ``s3_path``-style strings for
        metadata consistency).
    """

    def __init__(self, output_dir: str = "./output", bucket: str = "local-bucket"):
        self._output_dir = output_dir
        self._bucket = bucket
        os.makedirs(self._output_dir, exist_ok=True)

    @property
    def bucket_name(self) -> str:
        return self._bucket

    # Alias used by ImageDownloadPipeline to access bucket name
    @property
    def _bucket(self) -> str:
        return self.__bucket

    @_bucket.setter
    def _bucket(self, value: str) -> None:
        self.__bucket = value

    def upload_image(self, image_bytes: bytes, metadata: ImageMetadata) -> str:
        """Write image bytes and metadata sidecar to local filesystem.

        Returns a pseudo-S3 URI for metadata consistency.
        """
        image_key = metadata.s3_path.replace(f"s3://{self._bucket}/", "")
        return self._write_image_and_metadata(image_bytes, image_key, metadata)

    def upload_image_to_key(
        self,
        image_bytes: bytes,
        s3_key: str,
        metadata: ImageMetadata,
    ) -> str:
        """Write image bytes to a specific key path with metadata sidecar."""
        return self._write_image_and_metadata(image_bytes, s3_key, metadata)

    def _write_image_and_metadata(
        self,
        image_bytes: bytes,
        key: str,
        metadata: ImageMetadata,
    ) -> str:
        """Internal: write image + JSON sidecar to disk."""
        image_path = os.path.join(self._output_dir, key)
        os.makedirs(os.path.dirname(image_path), exist_ok=True)

        with open(image_path, "wb") as f:
            f.write(image_bytes)

        metadata_path = image_path.replace(".jpg", ".json")
        with open(metadata_path, "w", encoding="utf-8") as f:
            f.write(metadata.to_json())

        logger.debug("Saved %s → %s", metadata.image_id[:8], image_path)
        return f"s3://{self._bucket}/{key}"

    def build_s3_key(
        self,
        week_id: str,
        portal_id: str,
        storage_category: str,
        filename: str,
    ) -> str:
        """Build a key path following the S3 partition structure."""
        return f"raw-images/{week_id}/{portal_id}/{storage_category}/{filename}"

    def upload_manifest(
        self,
        week_id: str,
        portal_id: str,
        manifest: dict,
    ) -> str:
        """Write a scraping manifest/report for a portal run."""
        key = f"manifests/{week_id}/{portal_id}/manifest.json"
        manifest_path = os.path.join(self._output_dir, key)
        os.makedirs(os.path.dirname(manifest_path), exist_ok=True)

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)

        logger.info("Manifest saved → %s", manifest_path)
        return f"s3://{self._bucket}/{key}"

    @staticmethod
    def compute_hash(image_bytes: bytes) -> str:
        """Compute SHA-256 hash of image bytes."""
        return hashlib.sha256(image_bytes).hexdigest()
