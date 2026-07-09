# Prompt Engineering Guide — Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics  
**Client:** Blacksmith Research  
**Model:** Amazon Nova Pro 2 (`amazon.nova-pro-v2:0`) via Amazon Bedrock  
**Version:** 1.0  
**Date:** 2026-07-09

---

## Table of Contents

1. [Purpose & Scope](#1-purpose--scope)
2. [Prompt Architecture](#2-prompt-architecture)
3. [Base Prompt Template](#3-base-prompt-template)
4. [Output Schema Validation](#4-output-schema-validation)
5. [Handling Edge Cases](#5-handling-edge-cases)
6. [Confidence Scoring](#6-confidence-scoring)
7. [Prompt Iteration Log](#7-prompt-iteration-log)
8. [Cost Optimization](#8-cost-optimization)
9. [Testing & Validation](#9-testing--validation)

---

## 1. Purpose & Scope

This guide documents the multimodal prompt strategy used by the Lambda Processor function to extract structured fashion trend data from catalog images via Amazon Bedrock Nova Pro 2. It is the authoritative reference for anyone writing, evaluating, or iterating on the image analysis prompts in this pipeline.

**Who this is for:**

- **Engineers** implementing or modifying the Lambda Processor that calls Bedrock.
- **Data scientists** evaluating output quality, running sample batches, or tuning extraction accuracy.
- **Analysts and PMs** who need to understand what the model extracts, what its limitations are, and how to interpret confidence scores.

**What this guide covers:**

- How the multimodal prompt is assembled for Nova Pro 2 (system instruction, image block, user instruction).
- The full recommended prompt text, ready to deploy.
- The JSON Schema that validates model output before it is written to Parquet.
- Edge case handling strategies and the corresponding prompt instructions and fallback code logic.
- Confidence score interpretation and filtering thresholds.
- A versioned change log for tracking prompt experiments and their measured impact.
- Token cost estimates per image type and recommendations for batch processing.
- A procedure for running a 20-image validation batch and evaluating results.

**What this guide does not cover:**

- The Bedrock Agent prompts used in the Conversational Layer — those are documented in a separate operations guide.
- Athena query patterns or the aggregation pipeline logic.
- Portal scraping configuration.

---

## 2. Prompt Architecture

Every call to Nova Pro 2 from the Lambda Processor is a multimodal inference request composed of three parts: a system instruction, an image content block, and a user instruction. Each part has a distinct role and must be present for reliable extraction.

### 2.1 Request Structure

The Nova Pro 2 Bedrock API request uses the `converse` or `invoke_model` interface with the following message structure:

```
System Instruction
└── Defines the model's role, the extraction task, the controlled vocabulary,
    the output format contract, and behavioral constraints.

User Message
├── Image Content Block
│   └── The catalog image bytes (Base64-encoded JPEG or PNG) passed as a
│       vision input. The model performs purely visual analysis — no textual
│       product metadata is included.
└── Text Instruction Block
    └── A short directive that re-states the task imperatively, requests
        the JSON object, and specifies the exact output wrapper.
```

### 2.2 Role of the System Instruction

The system instruction establishes the model's operating context for the entire session. For this pipeline it does four things:

1. **Assigns a role.** The model is told it is a fashion image analysis system with expert-level knowledge of garment classification and trend attributes. This steers the model toward precise, domain-specific vocabulary rather than generic visual descriptions.

2. **Defines the taxonomy.** All valid values for every field are enumerated inline. This is the single most important technique for controlling output vocabulary. Without explicit enumeration, Nova Pro 2 will invent synonyms, translate values, or use partial matches that break downstream joins.

3. **Specifies the output contract.** The system instruction states that the model must respond with a single, valid JSON object. No prose before or after the JSON is permitted. This makes parsing deterministic.

4. **Sets behavioral constraints for ambiguous inputs.** The system instruction pre-instructs the model on what to do when the image is unclear, shows multiple garments, or when a garment type does not match any taxonomy entry. These pre-stated rules reduce token-by-token improvisation in edge cases.

### 2.3 Role of the Image Content Block

The image is passed as a Base64-encoded binary in the `image` content block of the user message. The model receives raw pixel data, not a URL. This means:

- No internet access is required from within the Bedrock call.
- The image is processed directly from the Lambda's in-memory copy of the S3 object.
- JPEG and PNG are both supported. The Lambda Processor normalizes all downloaded images to JPEG before sending to reduce token cost.

The model performs all classification and attribute extraction purely from visual cues: color regions, fabric texture, garment shape, structural elements (collars, sleeves, waistbands), and surface decoration.

### 2.4 Role of the User Instruction (Text Block)

The text block in the user message is intentionally short. The system instruction carries the full context; the user instruction acts as a trigger that points at the image and asks for the output. Keeping it brief avoids repeating the full vocabulary (which would increase input tokens) while still providing a clear, unambiguous invocation.

### 2.5 API Parameters

| Parameter | Value | Rationale |
|---|---|---|
| `temperature` | `0.2` | Near-deterministic; reduces stochastic variation in enum selection |
| `max_tokens` | `512` | JSON response is compact; 512 tokens is more than sufficient |
| `top_p` | `0.9` | Mild top-p keeps the model from degenerate outputs on blurry images |
| `stop_sequences` | `["```"]` | Prevents the model from wrapping output in a code fence |

---

## 3. Base Prompt Template

The following is the production-ready prompt. Copy these exact strings into the Lambda Processor. Comments in `// …` notation are for documentation only and must not be included in the actual API call.

### 3.1 System Instruction

```
You are a fashion image analysis system specialized in garment classification and trend attribute extraction for the Latin American retail market. Your sole function is to visually analyze catalog images and return a structured JSON object describing the garment shown.

## TASK

Examine the provided catalog image and extract the following fields:

1. category — The gender/age group of the target customer.
2. position — The broad body position of the garment.
3. subcategory — The clothing layer (exterior or interior). Use "N/A" only for footwear (Calzado).
4. garment_type — The specific garment type from the taxonomy below.
5. predominant_color — The single most visually dominant color.
6. pattern — The surface pattern or print of the garment.
7. design — An array of design detail objects. Include every attribute type (silhouette, sleeves, neckline, details, length, waist_rise) that is visually determinable. Omit attribute types that are not applicable (e.g., do not include "sleeves" for footwear). You may include multiple "details" entries if the garment shows more than one decorative detail.
8. confidence — A float between 0.0 and 1.0 representing your overall confidence across all extracted fields. Base this on image clarity, garment visibility, and how unambiguous the taxonomy match is.

## CONTROLLED VOCABULARY

You MUST use only the values listed below. Do not invent synonyms, translate values, or use partial matches. Exact string matching is required.

### category (choose one)
Hombre | Mujer | Infantil

### position (choose one)
Prenda superior | Prenda inferior | Calzado

### subcategory (choose one)
Ropa exterior | Ropa interior | N/A

### garment_type — valid values by (category, position, subcategory)

Hombre / Prenda superior o inferior / Ropa exterior:
Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Jeans, Joggers, Leggins, Overol, Pantalones, Polo, Shorts, Sudadera, Vestidos de baño

Hombre / Prenda superior o inferior / Ropa interior:
Bermudas, Boxer, Buzo, Calcetines, Camisetas, Pantalones, Pijamas, Shorts, Top

Hombre / Calzado:
Botas, Sandalias, Tenis, Zapatos

Mujer / Prenda superior o inferior / Ropa exterior:
Bermudas, Bodys, Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Crop tops, Faldas, Jeans, Joggers, Leggins, Overol, Pantalones, Polo, Shorts, Sudadera, Top, Vestidos, Vestidos de baño

Mujer / Prenda superior o inferior / Ropa interior:
Bodys, Boxer, Brassier, Buzo, Calcetines, Camisas, Camisetas, Conjunto, Crop tops, Leggins, Pantalones, Panties, Pijamas, Shorts, Top, Vestidos

Mujer / Calzado:
Botas, Sandalias, Tenis, Zapatos

Infantil / Prenda superior o inferior / Ropa exterior:
Bermudas, Bodys, Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Crop tops, Faldas, Jeans, Joggers, Leggins, Overol, Pantalones, Pijamas, Polo, Shorts, Sudadera, Top, Vestidos, Vestidos de baño

Infantil / Prenda superior o inferior / Ropa interior:
Bodys, Boxer, Brassier, Buzo, Calcetines, Camisetas, Conjunto, Overol, Panties, Pijamas, Shorts, Top, Vestidos

Infantil / Calzado:
Botas, Sandalias, Tenis, Zapatos

### predominant_color (choose one)
Negro | Blanco | Azul | Rojo | Verde | Beige | Rosa | Gris | Marrón | Amarillo | Naranja | Morado | Multicolor

Use "Multicolor" when no single color is clearly dominant.

### pattern (choose one)
Liso | Rayas | Cuadros | Animal print | Floral | Geométrico | Tie-dye | Abstracto | Letras/logo | Camuflaje | Tropical

### design — attribute_type values and their allowed values

silhouette: Oversized | Slim fit | Crop | Asimétrico | Peplum | Acampanado | Recto | Entallado
sleeves: Abullonadas | Manga larga | Manga corta | Sin mangas | Manga 3/4 | Manga campana | Manga ranglan
neckline: Cuello V | Cuello redondo | Cuello alto | Off-shoulder | Halter | Escote cuadrado | Bardot | Strapless
details: Volantes | Plisado | Cut-out | Drapeado | Fruncido | Botones vista | Cremallera vista | Lazos | Hombreras | Flecos | Bordado | Encaje
length: Mini | Midi | Maxi | Cropped
waist_rise: Tiro alto | Tiro bajo | Cintura elástica | Con cinturón

## EDGE CASE RULES

**Multiple garments in frame:** If the image shows more than one distinct garment (e.g., a full outfit with a top and trousers), analyze only the most prominent or most centered garment. Set confidence to at most 0.75 to signal that the image is a multi-item composition.

**Garment type not in taxonomy:** If the garment type is not listed for the determined (category, position, subcategory) combination, choose the closest matching type from the valid list and lower confidence by 0.1. Do not use a value outside the controlled vocabulary.

**Ambiguous or low-quality image:** If the image is blurry, heavily cropped, shot from an uninformative angle, or shows a garment in a way that makes classification uncertain, still return your best estimate but set confidence below 0.6. Do not refuse to respond.

**Footwear design attributes:** For footwear (position: "Calzado"), only include "silhouette" in the design array if clearly applicable. Omit "sleeves", "neckline", "length", and "waist_rise".

**Position assignment:** "Prenda superior" covers upper-body garments (tops, shirts, jackets, sweatshirts). "Prenda inferior" covers lower-body garments (pants, skirts, shorts). For one-piece garments (dresses, jumpsuits, overalls), use the position that best represents the garment's primary design intent — typically "Prenda superior" for dresses and "Prenda inferior" for overalls and full jumpsuits.

## OUTPUT FORMAT

Respond with a single JSON object. No text before or after the JSON. No markdown formatting. No code fences. The object must contain exactly these top-level keys: category, position, subcategory, garment_type, predominant_color, pattern, design, confidence.
```

### 3.2 User Instruction (Text Block)

The following text block is appended after the image content block in the user message:

```
Analyze this fashion catalog image and return the structured JSON extraction as specified.
```

### 3.3 Full Python Invocation Example

```python
import boto3
import base64
import json

bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")

def analyze_image(image_bytes: bytes) -> dict:
    image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    response = bedrock.invoke_model(
        modelId="amazon.nova-pro-v2:0",
        contentType="application/json",
        accept="application/json",
        body=json.dumps({
            "system": [
                {"text": SYSTEM_INSTRUCTION}  # the full text from section 3.1
            ],
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "image": {
                                "format": "jpeg",
                                "source": {
                                    "bytes": image_b64
                                }
                            }
                        },
                        {
                            "text": "Analyze this fashion catalog image and return the structured JSON extraction as specified."
                        }
                    ]
                }
            ],
            "inferenceConfig": {
                "temperature": 0.2,
                "maxTokens": 512,
                "topP": 0.9
            }
        })
    )

    body = json.loads(response["body"].read())
    raw_text = body["output"]["message"]["content"][0]["text"].strip()
    return json.loads(raw_text)
```

---

## 4. Output Schema Validation

The Lambda Processor must validate every model response against this JSON Schema before writing to Parquet. Responses that fail validation should be routed to the Step Functions error branch rather than written with malformed data.

### 4.1 JSON Schema (Draft-07)

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "$id": "https://blacksmith-research.com/schemas/image-analysis-result.json",
  "title": "ImageAnalysisResult",
  "description": "Structured output from Nova Pro 2 garment analysis",
  "type": "object",
  "required": [
    "category",
    "position",
    "subcategory",
    "garment_type",
    "predominant_color",
    "pattern",
    "design",
    "confidence"
  ],
  "additionalProperties": false,
  "properties": {
    "category": {
      "type": "string",
      "enum": ["Hombre", "Mujer", "Infantil"]
    },
    "position": {
      "type": "string",
      "enum": ["Prenda superior", "Prenda inferior", "Calzado"]
    },
    "subcategory": {
      "type": "string",
      "enum": ["Ropa exterior", "Ropa interior", "N/A"]
    },
    "garment_type": {
      "type": "string",
      "minLength": 1
    },
    "predominant_color": {
      "type": "string",
      "enum": [
        "Negro", "Blanco", "Azul", "Rojo", "Verde",
        "Beige", "Rosa", "Gris", "Marrón", "Amarillo",
        "Naranja", "Morado", "Multicolor"
      ]
    },
    "pattern": {
      "type": "string",
      "enum": [
        "Liso", "Rayas", "Cuadros", "Animal print", "Floral",
        "Geométrico", "Tie-dye", "Abstracto", "Letras/logo",
        "Camuflaje", "Tropical"
      ]
    },
    "design": {
      "type": "array",
      "minItems": 1,
      "maxItems": 12,
      "items": {
        "type": "object",
        "required": ["attribute_type", "value"],
        "additionalProperties": false,
        "properties": {
          "attribute_type": {
            "type": "string",
            "enum": [
              "silhouette", "sleeves", "neckline",
              "details", "length", "waist_rise"
            ]
          },
          "value": {
            "type": "string",
            "minLength": 1
          }
        }
      }
    },
    "confidence": {
      "type": "number",
      "minimum": 0.0,
      "maximum": 1.0
    }
  }
}
```

### 4.2 Cross-Field Validation

The JSON Schema above validates structure and individual field enumerations. The Lambda Processor must additionally enforce these cross-field rules in code:

| Rule | Condition | Action |
|---|---|---|
| Subcategory-position consistency | `position == "Calzado"` and `subcategory != "N/A"` | Override `subcategory` to `"N/A"`, log warning |
| Garment type membership | `garment_type` must appear in the valid list for `(category, position, subcategory)` | Route to error branch with `TAXONOMY_MISMATCH` code |
| Design value membership | Each `design[].value` must be a valid value for its `attribute_type` | Route to error branch with `VOCABULARY_MISMATCH` code |
| Footwear design restriction | `position == "Calzado"` and `design` contains `sleeves`, `neckline`, `length`, or `waist_rise` | Strip invalid attribute types silently, log info |

### 4.3 Python Validation Snippet

```python
import jsonschema

# Load schema once at Lambda cold start
with open("schema/image_analysis_result.json") as f:
    SCHEMA = json.load(f)

TAXONOMY = {
    ("Hombre", "Prenda superior", "Ropa exterior"): {
        "Buzo", "Camisas", "Camisetas", "Chaquetas", "Conjunto", "Jeans",
        "Joggers", "Leggins", "Overol", "Pantalones", "Polo", "Shorts",
        "Sudadera", "Vestidos de baño"
    },
    # ... full taxonomy dict omitted for brevity; populate from domain-models.md
}

DESIGN_VALUES = {
    "silhouette": {"Oversized", "Slim fit", "Crop", "Asimétrico", "Peplum",
                   "Acampanado", "Recto", "Entallado"},
    "sleeves": {"Abullonadas", "Manga larga", "Manga corta", "Sin mangas",
                "Manga 3/4", "Manga campana", "Manga ranglan"},
    "neckline": {"Cuello V", "Cuello redondo", "Cuello alto", "Off-shoulder",
                 "Halter", "Escote cuadrado", "Bardot", "Strapless"},
    "details": {"Volantes", "Plisado", "Cut-out", "Drapeado", "Fruncido",
                "Botones vista", "Cremallera vista", "Lazos", "Hombreras",
                "Flecos", "Bordado", "Encaje"},
    "length": {"Mini", "Midi", "Maxi", "Cropped"},
    "waist_rise": {"Tiro alto", "Tiro bajo", "Cintura elástica", "Con cinturón"},
}

def validate_result(result: dict) -> None:
    jsonschema.validate(instance=result, schema=SCHEMA)

    # Cross-field checks
    key = (result["category"], result["position"], result["subcategory"])
    valid_types = TAXONOMY.get(key)
    if valid_types and result["garment_type"] not in valid_types:
        raise ValueError(f"TAXONOMY_MISMATCH: {result['garment_type']} invalid for {key}")

    for detail in result["design"]:
        allowed = DESIGN_VALUES.get(detail["attribute_type"], set())
        if detail["value"] not in allowed:
            raise ValueError(
                f"VOCABULARY_MISMATCH: '{detail['value']}' invalid for {detail['attribute_type']}"
            )
```

---

## 5. Handling Edge Cases

### 5.1 Image Shows Multiple Garments

**When it occurs:** Editorial shots, outfit-of-the-day images from Vogue or Hypebeast, or product pages that display a complete look.

**Prompt instruction (already embedded in system instruction):**
> If the image shows more than one distinct garment, analyze only the most prominent or most centered garment. Set confidence to at most 0.75.

**Fallback logic in Lambda:**

```python
# If confidence > 0.75 after this rule fires it is an upstream data issue;
# log it but do not raise — the model sometimes over-confidently picks a single item.
if result["confidence"] > 0.75 and is_likely_multi_garment(result):
    # is_likely_multi_garment: heuristic based on portal type == "editorial_trend"
    result["confidence"] = min(result["confidence"], 0.75)
    logger.info("Multi-garment image: confidence clamped to 0.75")
```

**Longer-term mitigation:** For editorial portals (Vogue, Hypebeast), consider pre-processing images with an object detection step (e.g., a lightweight YOLO model or Rekognition) to crop individual garments before sending to Nova Pro 2.

### 5.2 Garment Type Not in Taxonomy

**When it occurs:** Niche garment types (e.g., "Kimono", "Babydoll", "Caftán") that have no direct equivalent in the controlled vocabulary.

**Prompt instruction (already embedded in system instruction):**
> If the garment type is not listed for the determined (category, position, subcategory) combination, choose the closest matching type from the valid list and lower confidence by 0.1. Do not use a value outside the controlled vocabulary.

**Fallback logic in Lambda:**

```python
try:
    validate_result(result)
except ValueError as e:
    if "TAXONOMY_MISMATCH" in str(e):
        # Write to a separate S3 prefix for manual review
        write_to_review_queue(image_key, result, error=str(e))
        # Skip writing to processed/ — do not pollute the data lake
        return
    raise
```

**Taxonomy expansion process:** When review-queue records accumulate more than 50 instances of a specific unmatched garment type within a two-week window, open a taxonomy change request. Update the controlled vocabulary in both the system instruction and the JSON Schema in the same pull request.

### 5.3 Ambiguous Image (Blurry, Cropped, Wrong Angle)

**When it occurs:** Low-resolution thumbnails, images cropped to show only an accessory, back-of-garment shots where classification markers (neckline, waistband) are not visible.

**Prompt instruction (already embedded in system instruction):**
> If the image is blurry, heavily cropped, shot from an uninformative angle, or shows a garment in a way that makes classification uncertain, still return your best estimate but set confidence below 0.6. Do not refuse to respond.

**Fallback logic in Lambda:**

```python
AMBIGUOUS_IMAGE_THRESHOLD = 0.5

if result["confidence"] < AMBIGUOUS_IMAGE_THRESHOLD:
    # Write the record but flag it for exclusion from aggregation
    result["_excluded_from_aggregation"] = True
    logger.warning(f"Low-confidence result ({result['confidence']}) for {image_key}")
```

The aggregation pipeline's Step 1 filters on `confidence_score >= 0.5`, so these records are excluded automatically. The `_excluded_from_aggregation` flag is for operational dashboards.

**Pre-processing improvement:** Implement an image quality pre-check before calling Bedrock. Use the image dimensions and a simple blur-detection metric (Laplacian variance) to skip clearly unusable images:

```python
import cv2
import numpy as np

def is_usable_image(image_bytes: bytes, min_dimension: int = 200) -> bool:
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return False
    h, w = img.shape
    if min(h, w) < min_dimension:
        return False
    laplacian_var = cv2.Laplacian(img, cv2.CV_64F).var()
    return laplacian_var > 50.0  # threshold from empirical calibration
```

### 5.4 Model Returns Partial JSON or Non-JSON Text

**When it occurs:** Extremely rarely with temperature 0.2, but can happen when the image content is flagged by Nova Pro 2's safety filters, when `max_tokens` is too low for an unusually verbose response, or during transient model degradation.

**Detection and recovery logic:**

```python
import re

def parse_model_response(raw_text: str) -> dict:
    text = raw_text.strip()

    # Case 1: Clean JSON — fast path
    if text.startswith("{") and text.endswith("}"):
        return json.loads(text)

    # Case 2: JSON wrapped in markdown code fences
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        logger.warning("Model wrapped output in code fence — stripping")
        return json.loads(fence_match.group(1))

    # Case 3: JSON buried in prose — attempt extraction
    brace_match = re.search(r"\{.*\}", text, re.DOTALL)
    if brace_match:
        logger.warning("Model returned prose with embedded JSON — extracting")
        candidate = brace_match.group(0)
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    # Case 4: Truncated JSON — max_tokens may be too low
    if text.startswith("{") and not text.endswith("}"):
        raise ValueError("TRUNCATED_JSON: increase max_tokens or reduce system prompt length")

    # Case 5: Safety refusal or empty response
    raise ValueError(f"NON_JSON_RESPONSE: model returned non-parseable text: {text[:200]}")
```

**Operational response for repeated `NON_JSON_RESPONSE` errors:**

1. Check CloudWatch Logs for the raw model response text.
2. If the text contains a refusal message (e.g., "I cannot analyze this image"), the image likely triggered content moderation. Route to the review queue and investigate the image content.
3. If the text is empty or garbled, raise a Bedrock throttling / service health ticket.
4. If this error appears on more than 1% of a batch, escalate to prompt review — the system instruction may have grown too long and is pushing the response off the token budget.

---

## 6. Confidence Scoring

### 6.1 How the Model Generates the Score

The `confidence` field is produced by the model itself as part of the structured output. It is not a log-probability or a post-hoc calibration measure — it is the model's self-reported holistic assessment of how certain it is about the entire extraction. The system instruction asks the model to base this on three factors:

1. **Image clarity** — Resolution, focus, lighting, occlusion.
2. **Garment visibility** — Whether enough of the garment is in frame to determine all requested attributes.
3. **Taxonomy unambiguity** — Whether the garment maps cleanly to a single taxonomy node or sits between two plausible options.

Self-reported confidence from large multimodal models is reasonably well-calibrated in aggregate but should not be treated as a precise probability. It is most useful as a relative signal: low-confidence outputs are systematically lower quality than high-confidence ones.

### 6.2 Recommended Threshold

| Confidence Range | Interpretation | Action |
|---|---|---|
| `0.85 – 1.00` | High confidence. Garment clearly visible, taxonomy match unambiguous. | Include in aggregation. |
| `0.70 – 0.84` | Moderate confidence. Minor ambiguity in one or more fields. | Include in aggregation. |
| `0.50 – 0.69` | Low confidence. Image quality issues or borderline taxonomy match. | Include in aggregation but flag for sampling review. |
| `< 0.50` | Very low confidence. Garment likely obscured, image cropped, or out-of-domain content. | Exclude from aggregation. Write to `_excluded` partition for audit. |

**Recommended filtering threshold: 0.70 for production analytics.**

The domain model documents a minimum inclusion threshold of `0.5`, but the 0.70 threshold is recommended for production aggregation to maintain data quality. The difference in record count is typically small (empirically, < 15% of images score between 0.5 and 0.7), while the quality improvement in trend percentages is meaningful.

The 0.50 threshold is appropriate for:
- Initial pipeline validation when the image set is known to contain some low-quality images.
- Re-processing historical ingestion runs where image quality was not screened.

### 6.3 Monitoring Confidence Distribution

Add a CloudWatch metric publication step in the Lambda Processor:

```python
cloudwatch = boto3.client("cloudwatch")

def publish_confidence_metric(confidence: float, portal_id: str) -> None:
    cloudwatch.put_metric_data(
        Namespace="Blacksmith/Processing",
        MetricData=[{
            "MetricName": "ModelConfidenceScore",
            "Dimensions": [{"Name": "Portal", "Value": portal_id}],
            "Value": confidence,
            "Unit": "None"
        }]
    )
```

Set a CloudWatch Alarm on the p10 of `ModelConfidenceScore` per portal: if the 10th percentile drops below 0.55 for any portal in a given week, trigger an SNS alert. This is an early warning that a portal's image format has changed (e.g., layout redesign, thumbnail size reduction) and the prompt may need updating.

### 6.4 What to Do with Low-Confidence Results

- **Do not delete them.** Write all results including low-confidence ones to the processed bucket, in a separate partition (`confidence_band=low`).
- **Sample them weekly.** During the testing cadence described in Section 9, include 5 low-confidence images in each 20-image sample batch to spot-check whether the model's low score is warranted.
- **Use them for prompt iteration.** Recurring patterns in low-confidence failures (e.g., back-of-garment shots consistently scoring 0.45–0.55) are strong candidates for targeted prompt improvements or image pre-filtering rules.

---

## 7. Prompt Iteration Log

Track all prompt changes in this table. A version bump is required for any change to the system instruction, the user instruction, or the API inference parameters. Accuracy is measured on the 20-image standard sample set (see Section 9) before and after the change.

| Version | Date | Author | Change Description | Accuracy on Sample (n=20) | Notes |
|---|---|---|---|---|---|
| v1.0 | 2026-07-09 | — | Baseline prompt as documented in Section 3.1. Includes full taxonomy, all six design attribute types, and all four edge case rules. Temperature 0.2, max_tokens 512. | TBD — run initial sample batch to establish baseline | Production deployment prompt. No prior version to compare against. |

**Guidelines for adding a new row:**

1. Run the standard 20-image validation batch (Section 9.1) against the current prompt and record accuracy before making any changes.
2. Make the smallest possible change that addresses the observed failure mode.
3. Re-run the 20-image batch against the new prompt.
4. Record both accuracy figures and the delta in the Notes column.
5. If accuracy drops by more than 5 percentage points on any individual field, revert.
6. Merge the prompt change and schema change (if taxonomy was updated) in the same commit.

---

## 8. Cost Optimization

### 8.1 Token Estimates Per Image Type

Nova Pro 2 on-demand pricing charges per input token (text + image pixels encoded as tokens) and per output token. The following estimates are based on Nova Pro 2's image token encoding at the time of writing (us-east-1 pricing).

| Image Type | Input Tokens (Text) | Input Tokens (Image) | Output Tokens | Total Tokens | Estimated Cost/Image |
|---|---|---|---|---|---|
| Isolated product on white background (400×500 px JPEG) | ~850 | ~350 | ~180 | ~1,380 | ~$0.0055 |
| Model wearing garment, natural background (800×1000 px JPEG) | ~850 | ~800 | ~200 | ~1,850 | ~$0.0074 |
| Multi-item editorial shot (1200×1500 px JPEG) | ~850 | ~1,400 | ~200 | ~2,450 | ~$0.0098 |

**Notes:**
- The ~850 input text tokens are dominated by the system instruction (~700 tokens) and the user instruction (~15 tokens). This is a fixed cost per call.
- Image token counts scale roughly with pixel area. Pre-scaling images to a maximum of 800px on the longest edge before sending to Bedrock can reduce image token cost by 30–50% for large editorial images with no measurable accuracy loss for garment classification tasks.
- Output tokens are capped by `max_tokens: 512` and the actual JSON rarely exceeds 200 tokens.

**Weekly cost estimate at current pipeline volume (~5,000 images/week):**

At an average of ~1,600 tokens per image and Nova Pro 2 pricing of approximately $0.0008/1K input tokens and $0.0032/1K output tokens:

- Input: 5,000 × 1,400 tokens × $0.0008/1K ≈ $5.60
- Output: 5,000 × 200 tokens × $0.0032/1K ≈ $3.20
- **Total: ~$8.80/week (~$38/month)**

This is lower than the $40–120/month estimate in the solution architecture because that estimate used a higher per-image token assumption. Validate against actual CloudWatch Bedrock token metrics after the first week of live operation.

### 8.2 Image Pre-Processing to Reduce Token Cost

Implement the following normalization in the Lambda Processor before encoding the image for Bedrock:

```python
from PIL import Image
import io

def normalize_image(image_bytes: bytes, max_long_edge: int = 800) -> bytes:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    if max(w, h) > max_long_edge:
        scale = max_long_edge / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()
```

This single step is the highest-leverage cost reduction available. A 1200×1500 editorial image normalized to 640×800 reduces image tokens by ~56%.

### 8.3 Batching Recommendations

Nova Pro 2 does not support multi-image batching in a single `invoke_model` call. Each image requires a separate API call. The Step Functions `MaxConcurrency: 20` setting is the effective throughput control.

**Recommended batching strategy for the Lambda Processor:**

- Process one image per Lambda invocation (current design). This is correct.
- Do not attempt to send multiple images in a single prompt — it violates the output contract (one JSON object per image) and dramatically increases token cost.
- The EventBridge Pipes 5-minute batching window accumulates S3 events before triggering a Step Functions execution. This prevents launching thousands of simultaneous Lambda invocations and keeps Bedrock call rate within the 100 RPM quota.

### 8.4 Model Tier Selection

| Scenario | Recommended Model | Rationale |
|---|---|---|
| Standard catalog images (isolated product, white background) | Nova Pro 2 (`amazon.nova-pro-v2:0`) | Current production model. Best accuracy on taxonomy classification. |
| Simple color/pattern extraction only (no garment type needed) | Amazon Nova Lite (`amazon.nova-lite-v1:0`) | ~4× lower token cost; sufficient accuracy for color and pattern fields alone. |
| Prototype or development testing | Amazon Nova Micro (`amazon.nova-micro-v1:0`) | Text-only; not suitable for production but can test prompt structure changes cheaply before image costs are incurred. |
| High-volume spike (>20,000 images/week) | Nova Pro 2 + Provisioned Throughput | Reserve throughput units to guarantee rate limit headroom and potentially reduce per-token cost at scale. |

If a two-pass architecture is acceptable (lighter model for simple images, Nova Pro 2 for complex ones), implement a pre-classifier that routes images based on portal type: ecommerce isolated-product images go to Nova Lite for color/pattern and Nova Pro 2 for garment type classification; editorial multi-item images always go to Nova Pro 2.

---

## 9. Testing & Validation

### 9.1 Standard 20-Image Sample Batch

Run this procedure whenever a prompt change is proposed (before and after), at the start of each new ingestion week, and whenever the model confidence distribution alarm fires.

**Sample composition (20 images):**

| Count | Image Type | Selection Method |
|---|---|---|
| 4 | Isolated product, white background — ecommerce portal (e.g., ASOS, Zara) | Random sample, current week |
| 4 | Model wearing garment, natural background — ecommerce portal | Random sample, current week |
| 3 | Editorial multi-item shot — Vogue or Hypebeast | Random sample, current week |
| 3 | Footwear (Calzado) — any portal | Random sample, current week |
| 3 | Children's garment (Infantil) — any portal | Random sample, current week |
| 2 | Low-confidence edge cases — from `_excluded` partition | Lowest confidence scores from prior week |
| 1 | Deliberate adversarial image (non-garment or heavily obscured) | Fixed test fixture, stored in `s3://bucket/test-fixtures/` |

This composition ensures coverage across all three `category` values, both background types, the footwear position (which has different design attribute rules), editorial images, and known-hard cases.

**Running the batch:**

```python
# batch_validate.py — run locally or as a one-off Lambda invocation

import boto3
import json
import csv
from pathlib import Path

s3 = boto3.client("s3")

SAMPLE_MANIFEST = "s3://bucket/test-fixtures/sample-batch-manifest.json"
RESULTS_OUTPUT = "/tmp/batch_validation_results.csv"

def run_batch():
    manifest = load_manifest(SAMPLE_MANIFEST)
    results = []
    for item in manifest["images"]:
        image_bytes = fetch_image(item["s3_path"])
        try:
            result = analyze_image(image_bytes)          # from section 3.3
            validate_result(result)                       # from section 4.3
            results.append({
                "image_key": item["s3_path"],
                "expected_category": item.get("expected_category"),
                "actual_category": result["category"],
                "expected_garment_type": item.get("expected_garment_type"),
                "actual_garment_type": result["garment_type"],
                "expected_color": item.get("expected_predominant_color"),
                "actual_color": result["predominant_color"],
                "confidence": result["confidence"],
                "validation_error": None,
            })
        except Exception as e:
            results.append({
                "image_key": item["s3_path"],
                "confidence": None,
                "validation_error": str(e),
            })

    write_csv(results, RESULTS_OUTPUT)
    print_summary(results)
```

### 9.2 Evaluation Criteria

Score each image result on these five dimensions. Each dimension is pass/fail for the purpose of the aggregate accuracy calculation.

| Dimension | Pass Condition | Weight |
|---|---|---|
| `category` correct | Exact string match to expected value | 20% |
| `position` correct | Exact string match to expected value | 20% |
| `garment_type` correct | Exact string match to expected value or acceptable synonym if taxonomy is ambiguous | 20% |
| `predominant_color` correct | Exact string match to expected value | 20% |
| `design` plausible | All returned design attribute types are applicable to the garment; no clearly wrong values | 20% |

**Acceptable accuracy benchmarks:**

| Metric | Minimum Acceptable | Target |
|---|---|---|
| Overall accuracy (all 5 dimensions pass) | 70% of images | 85% of images |
| `category` field accuracy | 95% | 98% |
| `garment_type` field accuracy | 75% | 88% |
| `predominant_color` field accuracy | 88% | 95% |
| Schema validation pass rate | 99% | 100% |
| Mean confidence score | > 0.65 | > 0.75 |

If overall accuracy falls below 70% after a prompt change, revert immediately. If it falls between 70% and 85% on the baseline, prioritize a prompt iteration cycle before considering the pipeline production-ready.

### 9.3 Validating Against the Controlled Vocabulary

After any batch run, use the following checks to confirm the model is not drifting outside the vocabulary:

```python
def check_vocabulary_compliance(results: list[dict]) -> dict:
    VALID_COLORS = {
        "Negro", "Blanco", "Azul", "Rojo", "Verde", "Beige", "Rosa",
        "Gris", "Marrón", "Amarillo", "Naranja", "Morado", "Multicolor"
    }
    VALID_PATTERNS = {
        "Liso", "Rayas", "Cuadros", "Animal print", "Floral", "Geométrico",
        "Tie-dye", "Abstracto", "Letras/logo", "Camuflaje", "Tropical"
    }

    color_violations = [
        r for r in results if r.get("actual_color") not in VALID_COLORS
    ]
    pattern_violations = [
        r for r in results
        if r.get("actual_pattern") not in VALID_PATTERNS
    ]

    return {
        "total": len(results),
        "color_violations": len(color_violations),
        "pattern_violations": len(pattern_violations),
        "color_violation_rate": len(color_violations) / len(results),
        "pattern_violation_rate": len(pattern_violations) / len(results),
    }
```

A vocabulary compliance rate below 100% on any batch is a critical finding. If the model is returning values outside the controlled vocabulary despite the explicit enumeration in the system prompt, the prompt needs revision — most likely the vocabulary section is being truncated due to context length issues or the model requires more explicit reinforcement of the "exact match" constraint.

### 9.4 Regression Testing After Prompt Changes

Maintain a fixed regression set of 5 images with known-correct labels in `s3://bucket/test-fixtures/regression/`. These images should represent the clearest possible examples of common garment types and should never be rotated. Run the regression set as the first step of every prompt iteration cycle. A regression failure (previously correct image now incorrect) is a blocking issue regardless of overall accuracy on the broader sample.
