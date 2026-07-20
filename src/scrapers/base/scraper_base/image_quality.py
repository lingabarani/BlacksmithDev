"""Image quality assessment.

Validates downloaded images for minimum resolution, placeholder detection,
color variance, and other quality metrics before accepting them.
"""
import io
import re
from dataclasses import dataclass
from typing import Optional

try:
    from PIL import Image
    import numpy as np
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


MIN_RESOLUTION = 300  # Minimum width/height in pixels

_PLACEHOLDER_RE = re.compile(
    r"\b(placehold|placeholder|blank|loading|transparent|default|"
    r"fallback|spacer|pixel|1x1)\b",
    re.IGNORECASE,
)

_DETAIL_RE = re.compile(
    r"\b(texture|detail|zoom|embroidered|embroidery|pocket|hem|sleeve|"
    r"fabric|closeup|close-up|crop|cropped|face|ear|hand|finger)\b",
    re.IGNORECASE,
)


@dataclass
class ImageQualityResult:
    """Result of image quality assessment."""
    passed: bool
    failure_reason: str = ""
    width: int = 0
    height: int = 0
    unique_colors: int = 0
    white_pixel_ratio: float = 0.0
    rgb_stddev: float = 0.0
    dominant_color_ratio: float = 0.0
    aspect_ratio: float = 0.0
    bounding_box_coverage: float = 0.0
    image_quality_score: float = 0.0
    entropy: float = 0.0
    brightness: float = 0.0


def is_placeholder_url(image_url: str) -> bool:
    """Check if URL contains placeholder keywords."""
    return bool(_PLACEHOLDER_RE.search(image_url))


def is_placeholder_text(text: str) -> bool:
    """Check if alt text or product text suggests a placeholder."""
    return bool(_PLACEHOLDER_RE.search(text))


def is_cropped_detail(image_url: str, alt_text: str = "", product_text: str = "") -> bool:
    """Check if image appears to be a cropped detail shot."""
    combined = f"{image_url} {alt_text} {product_text}"
    return bool(_DETAIL_RE.search(combined))


def assess_image_quality(
    image_bytes: bytes,
    image_url: str = "",
    alt_text: str = "",
    product_text: str = "",
    strict_detail_filtering: bool = True,
) -> ImageQualityResult:
    """Perform full quality assessment on image bytes.

    Checks: resolution, placeholder detection, color variance,
    white pixel ratio, and bounding box coverage.
    """
    # Pre-download checks
    if is_placeholder_url(image_url):
        return ImageQualityResult(passed=False, failure_reason="placeholder_keyword")

    if is_placeholder_text(f"{alt_text} {product_text}"):
        return ImageQualityResult(passed=False, failure_reason="placeholder_keyword")

    if strict_detail_filtering and is_cropped_detail(image_url, alt_text, product_text):
        return ImageQualityResult(passed=False, failure_reason="cropped_detail_image")

    if not image_bytes:
        return ImageQualityResult(passed=False, failure_reason="empty_image")

    if not HAS_PIL:
        # Without PIL, do basic size check only
        return ImageQualityResult(passed=len(image_bytes) > 1000, failure_reason="" if len(image_bytes) > 1000 else "tiny_file")

    try:
        img = Image.open(io.BytesIO(image_bytes))
        width, height = img.size
    except Exception:
        return ImageQualityResult(passed=False, failure_reason="invalid_image_format")

    if width < MIN_RESOLUTION or height < MIN_RESOLUTION:
        return ImageQualityResult(passed=False, failure_reason="tiny_image", width=width, height=height)

    aspect_ratio = width / height if height > 0 else 0

    # Convert to RGB for analysis
    try:
        img_rgb = img.convert("RGB")
        arr = np.array(img_rgb)
    except Exception:
        # If numpy analysis fails, still accept if resolution is OK
        return ImageQualityResult(passed=True, width=width, height=height, aspect_ratio=aspect_ratio)

    total_pixels = max(width * height, 1)

    # Sample pixels for performance (max 200k pixels)
    sample_step = max(1, total_pixels // 200_000)
    flat = arr.reshape(-1, 3)[::sample_step]
    sample_count = len(flat)

    # White pixel ratio
    white_mask = (flat[:, 0] >= 245) & (flat[:, 1] >= 245) & (flat[:, 2] >= 245)
    white_pixel_ratio = float(white_mask.sum()) / sample_count

    # RGB standard deviation
    rgb_stddev = float(flat.std())

    # Unique colors (approximation via bucketing)
    bucketed = ((flat[:, 0].astype(int) >> 3) << 10) + ((flat[:, 1].astype(int) >> 3) << 5) + (flat[:, 2].astype(int) >> 3)
    unique_colors = len(set(bucketed.tolist()[:10000]))  # Cap for performance

    # Dominant color ratio
    from collections import Counter
    bucket_counts = Counter(bucketed.tolist()[:50000])
    dominant_count = bucket_counts.most_common(1)[0][1] if bucket_counts else 0
    dominant_color_ratio = dominant_count / sample_count

    # Bounding box coverage (non-white pixels)
    non_white_mask = ~white_mask
    if non_white_mask.any():
        # Reconstruct coordinates
        indices = np.arange(0, total_pixels, sample_step)[:sample_count]
        non_white_indices = indices[non_white_mask]
        xs = non_white_indices % width
        ys = non_white_indices // width
        if len(xs) > 0:
            box_width = int(xs.max()) - int(xs.min()) + 1
            box_height = int(ys.max()) - int(ys.min()) + 1
            bounding_box_coverage = (box_width * box_height) / total_pixels
        else:
            bounding_box_coverage = 0.0
    else:
        bounding_box_coverage = 0.0

    # Brightness
    luminance = 0.2126 * flat[:, 0].astype(float) + 0.7152 * flat[:, 1].astype(float) + 0.0722 * flat[:, 2].astype(float)
    brightness = float(luminance.mean())

    # Entropy approximation
    hist, _ = np.histogram(luminance, bins=16, range=(0, 256))
    probs = hist / hist.sum()
    probs = probs[probs > 0]
    entropy = float(-np.sum(probs * np.log2(probs)))

    # Quality score
    coverage_score = 0.35 if bounding_box_coverage >= 0.45 else 0.0
    variance_score = 0.25 if rgb_stddev >= 8 else rgb_stddev / 32.0
    white_score = (1.0 - min(white_pixel_ratio, 1.0)) * 0.2
    color_score = 0.2 if unique_colors > 40 else unique_colors / 200.0
    image_quality_score = max(0.0, min(1.0, coverage_score + variance_score + white_score + color_score))

    # Failure checks
    failure_reason = ""
    if white_pixel_ratio > 0.99 and unique_colors < 10:
        failure_reason = "excessive_white_pixels"
    elif rgb_stddev < 1 and unique_colors < 5:
        failure_reason = "low_variance_placeholder"
    elif bounding_box_coverage < 0.25 and dominant_color_ratio > 0.9:
        failure_reason = "color_swatch"

    return ImageQualityResult(
        passed=failure_reason == "",
        failure_reason=failure_reason,
        width=width,
        height=height,
        unique_colors=unique_colors,
        white_pixel_ratio=white_pixel_ratio,
        rgb_stddev=rgb_stddev,
        dominant_color_ratio=dominant_color_ratio,
        aspect_ratio=aspect_ratio,
        bounding_box_coverage=bounding_box_coverage,
        image_quality_score=image_quality_score,
        entropy=entropy,
        brightness=brightness,
    )


def is_valid_image_content_type(content_type: str, image_url: str = "") -> tuple[bool, str]:
    """Check if content type is an acceptable image format.

    Returns (is_valid, failure_reason).
    """
    lower = content_type.lower()
    url_lower = image_url.lower()

    if "image/svg" in lower or ".svg" in url_lower:
        return False, "svg"
    if "image/gif" in lower or ".gif" in url_lower:
        return False, "gif"
    if "text/html" in lower or "application/json" in lower:
        return False, "invalid_content_type"
    return True, ""


def looks_like_text(buffer: bytes) -> bool:
    """Check if response body is text rather than binary image data."""
    sample = buffer[:64].decode("utf-8", errors="ignore").strip().lower()
    return (
        sample.startswith("<!doctype")
        or sample.startswith("<html")
        or sample.startswith("{")
        or sample.startswith("<svg")
    )
