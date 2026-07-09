import hashlib
import boto3
from .models import ImageMetadata


class S3Writer:
    """Uploads images and metadata JSON to S3."""

    def __init__(self, bucket: str, region: str = "us-east-1"):
        self._bucket = bucket
        self._s3 = boto3.client("s3", region_name=region)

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
        return metadata.s3_path

    @staticmethod
    def compute_hash(image_bytes: bytes) -> str:
        return hashlib.sha256(image_bytes).hexdigest()
