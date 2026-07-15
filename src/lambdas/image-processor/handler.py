"""Image Processor Lambda — sends catalog images to Bedrock for trend extraction.

Triggered by Step Functions Map state. Receives one image record per invocation.
Input event: {"s3_path": "...", "metadata": {...}}
Output: Structured trend analysis result written as Parquet to S3.
"""
import os
import io
import json
import logging
import time
import base64
import uuid
from datetime import datetime, timezone
from typing import Optional

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from aws_lambda_powertools import Logger

logger = Logger(service="image-processor")
bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")
s3 = boto3.client("s3", region_name="us-east-1")

# ─── Garment Taxonomy (for validation) ───────────────────────────────────────
VALID_CATEGORIES = ["Hombre", "Mujer", "Infantil"]
VALID_POSITIONS = ["Prenda superior", "Prenda inferior", "Calzado"]
VALID_SUBCATEGORIES = ["Ropa exterior", "Ropa interior"]

VALID_COLORS = [
    "Negro", "Blanco", "Azul", "Rojo", "Verde", "Beige", "Rosa",
    "Gris", "Marrón", "Amarillo", "Naranja", "Morado", "Multicolor",
]
VALID_PATTERNS = [
    "Liso", "Rayas", "Cuadros", "Animal print", "Floral",
    "Geométrico", "Tie-dye", "Abstracto", "Letras/logo",
    "Camuflaje", "Tropical",
]
VALID_DESIGN_SILHOUETTE = [
    "Oversized", "Slim fit", "Crop", "Asimétrico", "Peplum",
    "Acampanado", "Recto", "Entallado",
]
VALID_DESIGN_SLEEVES = [
    "Abullonadas", "Manga larga", "Manga corta", "Sin mangas",
    "Manga 3/4", "Manga campana", "Manga ranglan",
]
VALID_DESIGN_NECKLINE = [
    "Cuello V", "Cuello redondo", "Cuello alto", "Off-shoulder",
    "Halter", "Escote cuadrado", "Bardot", "Strapless",
]
VALID_DESIGN_DETAILS = [
    "Volantes", "Plisado", "Cut-out", "Drapeado", "Fruncido",
    "Botones vista", "Cremallera vista", "Lazos", "Hombreras",
    "Flecos", "Bordado", "Encaje",
]
VALID_DESIGN_LENGTH = ["Mini", "Midi", "Maxi", "Cropped"]
VALID_DESIGN_WAIST = [
    "Tiro alto", "Tiro bajo", "Cintura elástica", "Con cinturón",
]

ALL_VALID_DESIGN = (
    VALID_DESIGN_SILHOUETTE + VALID_DESIGN_SLEEVES + VALID_DESIGN_NECKLINE +
    VALID_DESIGN_DETAILS + VALID_DESIGN_LENGTH + VALID_DESIGN_WAIST
)

# ─── Multimodal Prompt (aligned with docs: full taxonomy + 3 parameters) ─────
ANALYSIS_PROMPT = """You are a fashion image analysis system with expert-level knowledge of garment classification and trend attributes.

Examine the garment in the image and extract structured trend parameters.

## GARMENT TAXONOMY (classify into these 4 levels):
- **category**: Hombre | Mujer | Infantil
- **position**: Prenda superior | Prenda inferior | Calzado
- **subcategory**: Ropa exterior | Ropa interior (use null if position is Calzado)
- **garment_type**: The specific garment type in Spanish (e.g., Camiseta, Pantalones, Vestido, Chaqueta, Jeans, Shorts, Falda, Buzo, Polo, etc.)

## TREND PARAMETERS (extract these 3):
1. **predominant_color** — The single most dominant color. Use EXACTLY one of: Negro, Blanco, Azul, Rojo, Verde, Beige, Rosa, Gris, Marrón, Amarillo, Naranja, Morado, Multicolor
2. **pattern** — The surface pattern. Use EXACTLY one of: Liso, Rayas, Cuadros, Animal print, Floral, Geométrico, Tie-dye, Abstracto, Letras/logo, Camuflaje, Tropical
3. **design** — Array of design attributes detected. Use values from this vocabulary:
   - Silhouette: Oversized, Slim fit, Crop, Asimétrico, Peplum, Acampanado, Recto, Entallado
   - Sleeves: Abullonadas, Manga larga, Manga corta, Sin mangas, Manga 3/4, Manga campana, Manga ranglan
   - Neckline: Cuello V, Cuello redondo, Cuello alto, Off-shoulder, Halter, Escote cuadrado, Bardot, Strapless
   - Details: Volantes, Plisado, Cut-out, Drapeado, Fruncido, Botones vista, Cremallera vista, Lazos, Hombreras, Flecos, Bordado, Encaje
   - Length: Mini, Midi, Maxi, Cropped
   - Waist/Rise: Tiro alto, Tiro bajo, Cintura elástica, Con cinturón

Return ONLY a valid JSON object — no prose, no markdown fences:
{
  "category": "<string>",
  "position": "<string>",
  "subcategory": "<string or null>",
  "garment_type": "<string>",
  "predominant_color": "<string>",
  "pattern": "<string>",
  "design": ["<string>", ...],
  "confidence": <float 0.0-1.0>
}"""


# ─── Parquet Schema (matches Glue table + docs) ──────────────────────────────
PARQUET_SCHEMA = pa.schema([
    ("week", pa.string()),
    ("portal", pa.string()),
    ("category", pa.string()),
    ("position", pa.string()),
    ("subcategory", pa.string()),
    ("garment_type", pa.string()),
    ("predominant_color", pa.string()),
    ("pattern", pa.string()),
    ("design", pa.list_(pa.string())),
    ("image_ref", pa.string()),
    ("confidence_score", pa.float64()),
    ("image_id", pa.string()),
    ("source_url", pa.string()),
    ("scraped_at", pa.string()),
    ("processed_at", pa.string()),
])


def download_image_from_s3(s3_path: str) -> bytes:
    """Download image bytes from S3 URI."""
    path = s3_path.replace("s3://", "")
    bucket = path.split("/")[0]
    key = "/".join(path.split("/")[1:])
    response = s3.get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def invoke_bedrock(image_bytes: bytes, model_id: str, max_retries: int = 3) -> dict:
    """Invoke Bedrock Nova Pro 2 with image. Retries on throttling."""
    image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    body = json.dumps({
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "image": {
                            "format": "jpeg",
                            "source": {"bytes": image_b64},
                        },
                    },
                    {
                        "text": ANALYSIS_PROMPT,
                    },
                ],
            }
        ],
        "inferenceConfig": {
            "maxTokens": 512,
            "temperature": 0.0,
            "topP": 1.0,
        },
    })

    for attempt in range(max_retries):
        try:
            start_time = time.time()
            response = bedrock.invoke_model(
                modelId=model_id,
                body=body,
                contentType="application/json",
                accept="application/json",
            )
            latency_ms = int((time.time() - start_time) * 1000)
            break
        except bedrock.exceptions.ThrottlingException:
            if attempt < max_retries - 1:
                wait = (2 ** attempt) + 1
                logger.warning({"action": "throttled", "attempt": attempt, "wait_s": wait})
                time.sleep(wait)
            else:
                raise

    response_body = json.loads(response["body"].read())
    output_text = ""
    if "output" in response_body and "message" in response_body["output"]:
        content = response_body["output"]["message"].get("content", [])
        for block in content:
            if "text" in block:
                output_text = block["text"]
                break
    elif "content" in response_body:
        for block in response_body["content"]:
            if "text" in block:
                output_text = block["text"]
                break

    return {"text": output_text, "latency_ms": latency_ms}


def normalize_design_attributes(raw_design: list) -> list[str]:
    """Normalize design attributes against controlled vocabulary."""
    normalized = []
    lookup = {v.lower(): v for v in ALL_VALID_DESIGN}
    for attr in raw_design:
        attr_lower = attr.strip().lower()
        if attr_lower in lookup:
            normalized.append(lookup[attr_lower])
        else:
            # Fuzzy match: check if the raw value is contained in any valid value
            for valid_lower, valid_original in lookup.items():
                if attr_lower in valid_lower or valid_lower in attr_lower:
                    normalized.append(valid_original)
                    break
    return list(dict.fromkeys(normalized))  # dedupe preserving order


def normalize_color(raw: str) -> str:
    """Normalize color against controlled vocabulary."""
    lookup = {v.lower(): v for v in VALID_COLORS}
    return lookup.get(raw.strip().lower(), raw.capitalize())


def normalize_pattern(raw: str) -> str:
    """Normalize pattern against controlled vocabulary."""
    lookup = {v.lower(): v for v in VALID_PATTERNS}
    return lookup.get(raw.strip().lower(), raw.capitalize())


def parse_analysis_response(text: str) -> Optional[dict]:
    """Parse JSON response from Bedrock, handling markdown code blocks."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        cleaned = "\n".join(lines)

    try:
        result = json.loads(cleaned)
        required = ["predominant_color", "pattern", "confidence"]
        for field in required:
            if field not in result:
                return None
        result["confidence"] = float(result.get("confidence", 0))
        if not isinstance(result.get("design"), list):
            result["design"] = result.get("design_attributes", [])
        if not isinstance(result["design"], list):
            result["design"] = []
        return result
    except (json.JSONDecodeError, ValueError):
        return None


def write_parquet_to_s3(record: dict, bucket: str, key: str) -> None:
    """Write a single-row Parquet file to S3."""
    table = pa.table({
        "week": [record["week"]],
        "portal": [record["portal"]],
        "category": [record["category"]],
        "position": [record["position"]],
        "subcategory": [record.get("subcategory", "")],
        "garment_type": [record.get("garment_type", "")],
        "predominant_color": [record["predominant_color"]],
        "pattern": [record["pattern"]],
        "design": [record.get("design", [])],
        "image_ref": [record["image_ref"]],
        "confidence_score": [record["confidence_score"]],
        "image_id": [record["image_id"]],
        "source_url": [record.get("source_url", "")],
        "scraped_at": [record.get("scraped_at", "")],
        "processed_at": [record["processed_at"]],
    }, schema=PARQUET_SCHEMA)

    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    buf.seek(0)

    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=buf.getvalue(),
        ContentType="application/octet-stream",
    )


@logger.inject_lambda_context
def lambda_handler(event: dict, context) -> dict:
    """Process a single image through Bedrock for trend extraction.

    Writes a single-row Parquet file to the processed S3 bucket.
    """
    s3_path: str = event.get("s3_path") or event.get("image_key", "")
    metadata: dict = event.get("metadata", {})
    model_id = os.environ.get("BEDROCK_MODEL_ID", "amazon.nova-pro-v1:0")
    confidence_threshold = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.5"))
    processed_bucket = os.environ.get("PROCESSED_BUCKET", "")

    # Support both event formats (direct s3_path or structured with s3_bucket)
    if not s3_path.startswith("s3://"):
        bucket_name = event.get("s3_bucket", os.environ.get("RAW_BUCKET", ""))
        s3_path = f"s3://{bucket_name}/{s3_path}"

    logger.info({"action": "process_start", "s3_path": s3_path, "model": model_id})

    try:
        image_bytes = download_image_from_s3(s3_path)
        bedrock_response = invoke_bedrock(image_bytes, model_id)
        analysis = parse_analysis_response(bedrock_response["text"])

        if not analysis:
            logger.warning({"action": "parse_failed", "s3_path": s3_path,
                            "raw": bedrock_response["text"][:200]})
            return {"s3_path": s3_path, "status": "failed",
                    "failure_reason": "parse_error"}

        if analysis["confidence"] < confidence_threshold:
            logger.info({"action": "low_confidence", "s3_path": s3_path,
                         "confidence": analysis["confidence"]})
            return {"s3_path": s3_path, "status": "low_confidence",
                    "confidence": analysis["confidence"]}

        # Normalize against controlled vocabularies
        color = normalize_color(analysis["predominant_color"])
        pattern = normalize_pattern(analysis["pattern"])
        design = normalize_design_attributes(analysis.get("design", []))

        # Build taxonomy (prefer model output, fall back to metadata)
        category = analysis.get("category") or metadata.get("category", "")
        position = analysis.get("position") or metadata.get("position", "")
        subcategory = analysis.get("subcategory") or ""
        garment_type = analysis.get("garment_type") or metadata.get("garment_type", "")

        week_id = metadata.get("week_id", "unknown")
        portal_id = metadata.get("portal_id", "unknown")
        image_id = metadata.get("image_id", str(uuid.uuid4())[:12])
        processed_at = datetime.now(tz=timezone.utc).isoformat()

        # Build Parquet record
        record = {
            "week": week_id,
            "portal": portal_id,
            "category": category,
            "position": position,
            "subcategory": subcategory if position != "Calzado" else "",
            "garment_type": garment_type,
            "predominant_color": color,
            "pattern": pattern,
            "design": design,
            "image_ref": s3_path,
            "confidence_score": analysis["confidence"],
            "image_id": image_id,
            "source_url": metadata.get("source_url", ""),
            "scraped_at": metadata.get("scraped_at", ""),
            "processed_at": processed_at,
        }

        # Write Parquet to S3 with Hive-style partition path
        if processed_bucket:
            parquet_key = (
                f"image-analysis-results/"
                f"week_id={week_id}/portal_id={portal_id}/"
                f"category={category}/{image_id}.parquet"
            )
            write_parquet_to_s3(record, processed_bucket, parquet_key)

        logger.info({"action": "process_complete", "s3_path": s3_path,
                     "color": color, "pattern": pattern,
                     "confidence": analysis["confidence"],
                     "parquet_key": parquet_key if processed_bucket else ""})

        return {
            "s3_path": s3_path,
            "status": "success",
            "parquet_key": parquet_key if processed_bucket else "",
            "confidence_score": analysis["confidence"],
            "processed_at": processed_at,
        }

    except Exception as e:
        logger.error({"action": "process_error", "s3_path": s3_path, "error": str(e)})
        return {"s3_path": s3_path, "status": "error", "failure_reason": str(e)}
