# API References — Blacksmith Fashion Trends Bridge

This document describes the service contracts and callable interfaces for the Blacksmith Fashion Trends Bridge pipeline. The system is a serverless AWS pipeline with no public REST API. All interfaces are either internal service contracts between pipeline components or the Bedrock Agent Action Group API that powers conversational trend queries.

---

## Table of Contents

- [Part 1 — Internal Service Contracts](#part-1--internal-service-contracts)
  - [1.1 EventBridge → Lambda Orchestrator](#11-eventbridge--lambda-orchestrator)
  - [1.2 Lambda Orchestrator → ECS Fargate (Scraping Task)](#12-lambda-orchestrator--ecs-fargate-scraping-task)
  - [1.3 S3 Image Metadata Record](#13-s3-image-metadata-record)
  - [1.4 S3 Event → Step Functions](#14-s3-event--step-functions)
  - [1.5 Step Functions → Lambda Image Processor](#15-step-functions--lambda-image-processor)
  - [1.6 Lambda Image Processor → Amazon Bedrock](#16-lambda-image-processor--amazon-bedrock)
  - [1.7 Lambda Image Processor Output → S3 Parquet](#17-lambda-image-processor-output--s3-parquet)
- [Part 2 — Bedrock Agent Action Group API](#part-2--bedrock-agent-action-group-api)
  - [2.1 Action Group Overview](#21-action-group-overview)
  - [2.2 Action Group Function Definitions](#22-action-group-function-definitions)
  - [2.3 Action Group Lambda Contract](#23-action-group-lambda-contract)
  - [2.4 Agent Session API](#24-agent-session-api)
- [Part 3 — Error Contracts](#part-3--error-contracts)
  - [3.1 Standard Error Envelope](#31-standard-error-envelope)
  - [3.2 Retry Strategies](#32-retry-strategies)
  - [3.3 Dead Letter Queue Handling](#33-dead-letter-queue-handling)

---

## Part 1 — Internal Service Contracts

### 1.1 EventBridge → Lambda Orchestrator

The pipeline is triggered on a scheduled cadence by an Amazon EventBridge Scheduler rule. When the rule fires, it invokes the Lambda Orchestrator function directly.

#### Scheduled Event Payload

EventBridge Scheduler delivers the following payload as the Lambda `event` parameter:

```json
{
  "version": "0",
  "id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "source": "aws.scheduler",
  "account": "123456789012",
  "time": "2025-01-20T00:00:00Z",
  "region": "us-east-1",
  "detail-type": "Scheduled Event",
  "detail": {}
}
```

| Field         | Type   | Description                                          |
|---------------|--------|------------------------------------------------------|
| `version`     | string | CloudEvents envelope version, always `"0"`           |
| `id`          | string | Unique event UUID                                    |
| `source`      | string | Always `"aws.scheduler"` for EventBridge Scheduler   |
| `time`        | string | ISO 8601 UTC timestamp when the event was fired      |
| `detail-type` | string | Always `"Scheduled Event"`                           |
| `detail`      | object | Empty for scheduler-triggered events                 |

#### Lambda Orchestrator Handler Signature

```python
def handler(event: dict, context: LambdaContext) -> dict:
    """
    Entry point for the orchestrator Lambda.

    Parameters
    ----------
    event   : EventBridge scheduled event payload (see above)
    context : AWS Lambda context object

    Returns
    -------
    dict
        {
            "statusCode": 200,
            "week_id": "<YYYY-WNN>",
            "tasks_launched": [
                {
                    "portal_id": "<portal>",
                    "task_arn": "arn:aws:ecs:<region>:<account>:task/<cluster>/<task-id>",
                    "started_at": "<ISO8601>"
                },
                ...
            ],
            "task_count": 8
        }
    """
```

#### Orchestrator Output Schema

```json
{
  "statusCode": 200,
  "week_id": "2025-W03",
  "tasks_launched": [
    {
      "portal_id": "asos",
      "task_arn": "arn:aws:ecs:us-east-1:123456789012:task/blacksmith-cluster/abc123",
      "started_at": "2025-01-20T00:01:05Z"
    },
    {
      "portal_id": "revolve",
      "task_arn": "arn:aws:ecs:us-east-1:123456789012:task/blacksmith-cluster/def456",
      "started_at": "2025-01-20T00:01:06Z"
    }
  ],
  "task_count": 8
}
```

| Field            | Type    | Description                                              |
|------------------|---------|----------------------------------------------------------|
| `statusCode`     | integer | HTTP-style status code; `200` on success                 |
| `week_id`        | string  | ISO week identifier computed from the trigger time       |
| `tasks_launched` | array   | One entry per ECS Fargate task successfully started      |
| `task_count`     | integer | Total number of tasks launched (one per portal)          |

---

### 1.2 Lambda Orchestrator → ECS Fargate (Scraping Task)

The orchestrator starts one ECS Fargate task per portal. Portal-specific parameters are injected as container environment variable overrides at launch time using the `RunTask` API call.

#### ECS Task Definition Contract

All scraper tasks share a single ECS task definition (`blacksmith-scraper-task`). Per-run parameters are passed as environment variable overrides.

**Environment Variables Passed Per Portal**

| Variable       | Type            | Required | Description                                                   |
|----------------|-----------------|----------|---------------------------------------------------------------|
| `PORTAL_ID`    | string          | Yes      | Portal identifier. One of: `asos`, `revolve`, `zara`, `hm`, `hypebeast`, `vogue`, `mango`, `shein` |
| `WEEK_ID`      | string          | Yes      | ISO week string in the format `YYYY-WNN` (e.g., `2025-W03`)  |
| `S3_BUCKET`    | string          | Yes      | Destination S3 bucket name (e.g., `blacksmith-raw-images`)    |
| `S3_PREFIX`    | string          | Yes      | S3 key prefix for this run (e.g., `raw/2025-W03/asos/`)       |
| `CATEGORIES`   | JSON array string | Yes    | JSON-encoded array of category codes to scrape (e.g., `["Hombre","Mujer","Infantil"]`) |

**Example RunTask Override Block**

```json
{
  "containerOverrides": [
    {
      "name": "scraper",
      "environment": [
        { "name": "PORTAL_ID",   "value": "zara" },
        { "name": "WEEK_ID",     "value": "2025-W03" },
        { "name": "S3_BUCKET",   "value": "blacksmith-raw-images" },
        { "name": "S3_PREFIX",   "value": "raw/2025-W03/zara/" },
        { "name": "CATEGORIES",  "value": "[\"Hombre\",\"Mujer\",\"Infantil\"]" }
      ]
    }
  ]
}
```

#### Task Output

Each scraper task writes the following objects to S3 before exiting:

- One image file per scraped garment:
  `s3://{S3_BUCKET}/{S3_PREFIX}{image_id}.jpg`

- One metadata JSON file per image (same key with `.json` suffix):
  `s3://{S3_BUCKET}/{S3_PREFIX}{image_id}.json`

See [Section 1.3](#13-s3-image-metadata-record) for the metadata JSON schema.

---

### 1.3 S3 Image Metadata Record

Each scraper writes a sidecar metadata file to S3 alongside every downloaded image. This JSON record provides the context needed by the downstream image processor.

#### Schema

```json
{
  "image_id":     "zara_2025-W03_mujer_abc123",
  "portal_id":    "zara",
  "week_id":      "2025-W03",
  "source_url":   "https://www.zara.com/es/en/woman/shirts/image/0123456789.jpg",
  "s3_path":      "s3://blacksmith-raw-images/raw/2025-W03/zara/zara_2025-W03_mujer_abc123.jpg",
  "category":     "Mujer",
  "position":     "Prenda superior",
  "scraped_at":   "2025-01-20T01:14:32Z",
  "content_hash": "sha256:e3b0c44298fc1c149afb4c8996fb92427ae41e4649b934ca495991b7852b855"
}
```

| Field          | Type   | Description                                                                 |
|----------------|--------|-----------------------------------------------------------------------------|
| `image_id`     | string | Unique identifier composed of `{portal_id}_{week_id}_{category}_{uuid4_short}` |
| `portal_id`    | string | Source portal. One of the 8 supported portals.                              |
| `week_id`      | string | ISO week the image was collected (e.g., `2025-W03`)                         |
| `source_url`   | string | Original URL of the image on the portal website                             |
| `s3_path`      | string | Full S3 URI of the downloaded image file                                    |
| `category`     | string | Taxonomy category: `Hombre`, `Mujer`, or `Infantil`                        |
| `position`     | string | Taxonomy position: `Prenda superior`, `Prenda inferior`, or `Calzado`      |
| `scraped_at`   | string | ISO 8601 UTC timestamp when the image was downloaded                        |
| `content_hash` | string | SHA-256 hash of the raw image bytes, prefixed with `sha256:`               |

---

### 1.4 S3 Event → Step Functions

When a metadata JSON file is written to the raw S3 bucket, an S3 event notification triggers a Step Functions state machine execution.

#### S3 PutObject Event

The S3 event notification is configured to fire on `s3:ObjectCreated:Put` for keys matching the pattern `raw/**/*.json`. The event is delivered to a Step Functions execution via EventBridge or an S3 → Lambda trigger that calls `StartExecution`.

**S3 Notification Event Payload (as received by the trigger)**

```json
{
  "Records": [
    {
      "eventVersion": "2.1",
      "eventSource": "aws:s3",
      "awsRegion": "us-east-1",
      "eventTime": "2025-01-20T01:14:33Z",
      "eventName": "ObjectCreated:Put",
      "s3": {
        "bucket": {
          "name": "blacksmith-raw-images",
          "arn": "arn:aws:s3:::blacksmith-raw-images"
        },
        "object": {
          "key": "raw/2025-W03/zara/zara_2025-W03_mujer_abc123.json",
          "size": 412,
          "eTag": "d8e8fca2dc0f896fd7cb4cb0031ba249"
        }
      }
    }
  ]
}
```

#### Step Functions Input Schema

The trigger function extracts the S3 event and starts a Step Functions execution with the following input:

```json
{
  "execution_id":   "zara_2025-W03_mujer_abc123",
  "metadata_key":   "raw/2025-W03/zara/zara_2025-W03_mujer_abc123.json",
  "image_key":      "raw/2025-W03/zara/zara_2025-W03_mujer_abc123.jpg",
  "s3_bucket":      "blacksmith-raw-images",
  "portal_id":      "zara",
  "week_id":        "2025-W03",
  "category":       "Mujer",
  "position":       "Prenda superior",
  "triggered_at":   "2025-01-20T01:14:33Z"
}
```

| Field           | Type   | Description                                                    |
|-----------------|--------|----------------------------------------------------------------|
| `execution_id`  | string | Unique execution identifier, derived from `image_id`           |
| `metadata_key`  | string | S3 key of the sidecar metadata JSON file                       |
| `image_key`     | string | S3 key of the corresponding image file                         |
| `s3_bucket`     | string | S3 bucket containing both files                                |
| `portal_id`     | string | Source portal identifier                                       |
| `week_id`       | string | ISO week identifier                                            |
| `category`      | string | Garment category from the metadata record                      |
| `position`      | string | Garment position from the metadata record                      |
| `triggered_at`  | string | ISO 8601 UTC timestamp of the S3 event                         |

#### Step Functions Output Schema

On successful completion of the state machine:

```json
{
  "execution_id":     "zara_2025-W03_mujer_abc123",
  "status":           "SUCCEEDED",
  "parquet_key":      "processed/2025-W03/zara/zara_2025-W03_mujer_abc123.parquet",
  "confidence_score": 0.92,
  "completed_at":     "2025-01-20T01:15:10Z"
}
```

| Field             | Type   | Description                                                  |
|-------------------|--------|--------------------------------------------------------------|
| `execution_id`    | string | Matches the input `execution_id`                             |
| `status`          | string | `SUCCEEDED` or `FAILED`                                      |
| `parquet_key`     | string | S3 key of the written Parquet record                         |
| `confidence_score`| float  | Bedrock model confidence score for the extraction (0.0–1.0) |
| `completed_at`    | string | ISO 8601 UTC timestamp of state machine completion           |

---

### 1.5 Step Functions → Lambda Image Processor

The Step Functions state machine invokes the image processor Lambda with a task-specific input payload.

#### Lambda Input Payload

```json
{
  "execution_id": "zara_2025-W03_mujer_abc123",
  "s3_bucket":    "blacksmith-raw-images",
  "image_key":    "raw/2025-W03/zara/zara_2025-W03_mujer_abc123.jpg",
  "metadata": {
    "image_id":     "zara_2025-W03_mujer_abc123",
    "portal_id":    "zara",
    "week_id":      "2025-W03",
    "source_url":   "https://www.zara.com/es/en/woman/shirts/image/0123456789.jpg",
    "s3_path":      "s3://blacksmith-raw-images/raw/2025-W03/zara/zara_2025-W03_mujer_abc123.jpg",
    "category":     "Mujer",
    "position":     "Prenda superior",
    "scraped_at":   "2025-01-20T01:14:32Z",
    "content_hash": "sha256:e3b0c44298fc1c149afb4c8996fb92427ae41e4649b934ca495991b7852b855"
  }
}
```

#### Lambda Handler Signature

```python
def handler(event: dict, context: LambdaContext) -> dict:
    """
    Processes a single garment image through Bedrock and writes the
    extracted trend data to S3 as a Parquet record.

    Parameters
    ----------
    event   : Step Functions task input (see payload above)
    context : AWS Lambda context object

    Returns
    -------
    dict
        {
            "execution_id":     "<string>",
            "parquet_key":      "<string>",
            "confidence_score": <float>,
            "completed_at":     "<ISO8601>"
        }

    Raises
    ------
    BedrockInvocationError  : Bedrock call failed after retries
    ParquetWriteError       : Parquet serialization or S3 write failed
    """
```

---

### 1.6 Lambda Image Processor → Amazon Bedrock

The image processor fetches the garment image from S3, base64-encodes it, and invokes Amazon Bedrock Nova Pro 2 via the `InvokeModel` API to extract structured trend parameters.

#### Bedrock InvokeModel Request Schema

```python
import boto3, base64, json

bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")

image_bytes = s3_client.get_object(Bucket=bucket, Key=image_key)["Body"].read()
image_b64   = base64.standard_b64encode(image_bytes).decode("utf-8")

request_body = {
    "schemaVersion": "messages-v1",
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
                    "text": "<PROMPT — see below>"
                }
            ]
        }
    ],
    "inferenceConfig": {
        "maxTokens": 512,
        "temperature": 0.0,
        "topP": 1.0
    }
}

response = bedrock.invoke_model(
    modelId="amazon.nova-pro-v1:0",
    body=json.dumps(request_body),
    contentType="application/json",
    accept="application/json"
)
```

**InvokeModel Parameters**

| Parameter     | Value                     | Description                                   |
|---------------|---------------------------|-----------------------------------------------|
| `modelId`     | `amazon.nova-pro-v1:0`    | Amazon Nova Pro 2 model identifier            |
| `contentType` | `application/json`        | Request content type                          |
| `accept`      | `application/json`        | Expected response content type                |
| `maxTokens`   | `512`                     | Sufficient for the structured JSON output     |
| `temperature` | `0.0`                     | Deterministic extraction, no creative variance|
| `topP`        | `1.0`                     | Full probability mass, consistent with temp=0 |

#### Prompt Structure

The prompt is a multimodal instruction combining the image (above) with a text instruction. The text portion of the prompt:

```
You are a fashion trend analyst. Examine the garment in the image and extract the following trend parameters.

Context:
- category:  "{category}"   (one of: Hombre, Mujer, Infantil)
- position:  "{position}"   (one of: Prenda superior, Prenda inferior, Calzado)

Return ONLY a valid JSON object — no prose, no markdown fences — with this exact structure:
{
  "category":          "<string>  — Hombre | Mujer | Infantil",
  "position":          "<string>  — Prenda superior | Prenda inferior | Calzado",
  "subcategory":       "<string>  — Ropa exterior | Ropa interior",
  "garment_type":      "<string>  — specific garment name in Spanish (e.g. Camiseta, Pantalón, Vestido)",
  "predominant_color": "<string>  — main color in Spanish, lowercase (e.g. azul, negro, blanco)",
  "pattern":           "<string>  — one of: liso, rayas, cuadros, floral, animal print, geométrico, estampado, camuflaje, tie-dye, none",
  "design":            ["<string>", ...]  — array containing applicable values from: silhouette, sleeves, neckline, details, length, waist_rise",
  "confidence":        <float>    — your confidence in the extraction, between 0.0 and 1.0
}
```

The `category` and `position` fields in the prompt are substituted at runtime from the image metadata record.

#### Bedrock Response Schema

```json
{
  "output": {
    "message": {
      "role": "assistant",
      "content": [
        {
          "text": "{\n  \"category\": \"Mujer\",\n  \"position\": \"Prenda superior\",\n  \"subcategory\": \"Ropa exterior\",\n  \"garment_type\": \"Camiseta\",\n  \"predominant_color\": \"azul\",\n  \"pattern\": \"rayas\",\n  \"design\": [\"manga corta\", \"cuello redondo\", \"slim fit\"],\n  \"confidence\": 0.92\n}"
        }
      ]
    }
  },
  "stopReason": "end_turn",
  "usage": {
    "inputTokens": 1240,
    "outputTokens": 87
  }
}
```

The processor parses `output.message.content[0].text` as JSON to obtain the structured extraction.

#### Structured JSON Output Expected from Model

```json
{
  "category":          "Mujer",
  "position":          "Prenda superior",
  "subcategory":       "Ropa exterior",
  "garment_type":      "Camiseta",
  "predominant_color": "azul",
  "pattern":           "rayas",
  "design":            ["manga corta", "cuello redondo", "slim fit"],
  "confidence":        0.92
}
```

| Field               | Type          | Allowed Values                                                                          |
|---------------------|---------------|-----------------------------------------------------------------------------------------|
| `category`          | string        | `Hombre`, `Mujer`, `Infantil`                                                           |
| `position`          | string        | `Prenda superior`, `Prenda inferior`, `Calzado`                                         |
| `subcategory`       | string        | `Ropa exterior`, `Ropa interior`                                                        |
| `garment_type`      | string        | Free-form garment name in Spanish                                                       |
| `predominant_color` | string        | Main color name in Spanish, lowercase                                                   |
| `pattern`           | string        | `liso`, `rayas`, `cuadros`, `floral`, `animal print`, `geométrico`, `estampado`, `camuflaje`, `tie-dye`, `none` |
| `design`            | string array  | Zero or more values drawn from: `silhouette`, `sleeves`, `neckline`, `details`, `length`, `waist_rise` |
| `confidence`        | float         | Range `0.0` – `1.0`                                                                     |

---

### 1.7 Lambda Image Processor Output → S3 Parquet

After a successful Bedrock extraction, the processor writes a single-row Parquet file to the processed S3 prefix.

**Output S3 Key Pattern:**
`s3://blacksmith-processed/{week_id}/{portal_id}/{image_id}.parquet`

#### Parquet Record Schema

| Column              | Parquet Type         | Nullable | Description                                                        |
|---------------------|----------------------|----------|--------------------------------------------------------------------|
| `week`              | `STRING`             | No       | ISO week identifier (e.g., `2025-W03`)                            |
| `portal`            | `STRING`             | No       | Source portal identifier (e.g., `zara`)                            |
| `category`          | `STRING`             | No       | Taxonomy category: `Hombre`, `Mujer`, or `Infantil`               |
| `position`          | `STRING`             | No       | Taxonomy position: `Prenda superior`, `Prenda inferior`, `Calzado` |
| `subcategory`       | `STRING`             | Yes      | `Ropa exterior` or `Ropa interior`                                 |
| `garment_type`      | `STRING`             | Yes      | Specific garment name in Spanish                                   |
| `predominant_color` | `STRING`             | Yes      | Main color extracted by Bedrock, lowercase Spanish                 |
| `pattern`           | `STRING`             | Yes      | Textile pattern extracted by Bedrock                               |
| `design`            | `LIST<STRING>`       | Yes      | Array of design attributes extracted by Bedrock                    |
| `image_ref`         | `STRING`             | No       | S3 URI of the source image file                                    |
| `confidence_score`  | `FLOAT`              | No       | Bedrock extraction confidence (0.0–1.0)                            |
| `image_id`          | `STRING`             | No       | Unique image identifier from the metadata record                   |
| `source_url`        | `STRING`             | Yes      | Original URL of the garment image on the portal                    |
| `scraped_at`        | `TIMESTAMP(UTC)`     | No       | Timestamp when the image was downloaded by the scraper             |
| `processed_at`      | `TIMESTAMP(UTC)`     | No       | Timestamp when the Parquet record was written                      |

**Example Record (shown as JSON for readability)**

```json
{
  "week":              "2025-W03",
  "portal":            "zara",
  "category":          "Mujer",
  "position":          "Prenda superior",
  "subcategory":       "Ropa exterior",
  "garment_type":      "Camiseta",
  "predominant_color": "azul",
  "pattern":           "rayas",
  "design":            ["manga corta", "cuello redondo", "slim fit"],
  "image_ref":         "s3://blacksmith-raw-images/raw/2025-W03/zara/zara_2025-W03_mujer_abc123.jpg",
  "confidence_score":  0.92,
  "image_id":          "zara_2025-W03_mujer_abc123",
  "source_url":        "https://www.zara.com/es/en/woman/shirts/image/0123456789.jpg",
  "scraped_at":        "2025-01-20T01:14:32Z",
  "processed_at":      "2025-01-20T01:15:08Z"
}
```

---

## Part 2 — Bedrock Agent Action Group API

### 2.1 Action Group Overview

| Component       | Value                                                              |
|-----------------|--------------------------------------------------------------------|
| Agent           | Amazon Bedrock Agent for fashion trend conversational queries      |
| Action Group    | `TrendQueryActionGroup`                                            |
| Lambda          | `trend-query-action-lambda`                                        |
| Backend         | Amazon Athena (queries the S3 Parquet dataset via Glue catalog)    |
| Invocation mode | `RETURN_CONTROL` is not used; Lambda fulfills queries end-to-end  |

The Bedrock Agent interprets natural language queries from users, selects the appropriate Action Group function, extracts parameters, invokes the `trend-query-action-lambda`, which translates the structured call into an Athena SQL query, executes it, and returns structured results back to the agent for synthesis into a natural language response.

**Supported natural language queries (examples):**
- "What is the predominant color in women's t-shirts this week?"
- "What patterns are trending in men's upper garments?"
- "How has animal print usage changed over the last 4 weeks?"
- "Compare neckline trends between ASOS and Zara for women"
- "Which portals show the most presence of floral patterns?"

---

### 2.2 Action Group Function Definitions

#### queryCurrentTrends()

Returns current week's trend presence for a given attribute type and optional segment filters.

**Description:** Queries the most recent week's processed data to return the ranked prevalence of a specific trend attribute (e.g., colors, patterns, necklines) across garments matching the specified segment filters.

**Input Parameters**

| Parameter        | Type    | Required | Description                                                                                  |
|------------------|---------|----------|----------------------------------------------------------------------------------------------|
| `attribute_type` | string  | Yes      | The trend dimension to query. One of: `color`, `pattern`, `silhouette`, `sleeves`, `neckline`, `details`, `length`, `waist_rise` |
| `category`       | string  | No       | Filter by taxonomy category: `Hombre`, `Mujer`, or `Infantil`                               |
| `position`       | string  | No       | Filter by taxonomy position: `Prenda superior`, `Prenda inferior`, or `Calzado`             |
| `week_id`        | string  | No       | ISO week to query (e.g., `2025-W03`). Defaults to the latest available week.                |
| `portal`         | string  | No       | Restrict to a single portal. One of: `asos`, `revolve`, `zara`, `hm`, `hypebeast`, `vogue`, `mango`, `shein` |

**Output Schema**

```json
{
  "week_id": "2025-W03",
  "attribute_type": "color",
  "filters": {
    "category": "Mujer",
    "position": "Prenda superior"
  },
  "results": [
    {
      "attribute_value": "negro",
      "presence_pct":    38.4,
      "trend_label":     "stable",
      "sample_size":     192
    },
    {
      "attribute_value": "blanco",
      "presence_pct":    22.1,
      "trend_label":     "uptrend",
      "sample_size":     111
    }
  ]
}
```

| Output Field      | Type    | Description                                                                                        |
|-------------------|---------|----------------------------------------------------------------------------------------------------|
| `week_id`         | string  | The week the results are from                                                                      |
| `attribute_type`  | string  | The queried attribute type, echoed from input                                                      |
| `filters`         | object  | Active filters applied, echoed from input                                                          |
| `results`         | array   | Ranked list of attribute values                                                                    |
| `attribute_value` | string  | The specific value (e.g., `"negro"`, `"floral"`, `"manga corta"`)                                 |
| `presence_pct`    | float   | Percentage of matching garments that exhibit this attribute value                                  |
| `trend_label`     | string  | Momentum classification: `emerging`, `strong_uptrend`, `uptrend`, `stable`, `downtrend`, `strong_downtrend` |
| `sample_size`     | integer | Number of garments in the filtered segment for this week                                           |

---

#### queryTrendHistory()

Returns week-by-week trend history for a specific attribute value.

**Description:** Retrieves the historical presence percentage of a specific attribute value over the past N weeks, enabling trend trajectory analysis.

**Input Parameters**

| Parameter        | Type    | Required | Description                                                                                   |
|------------------|---------|----------|-----------------------------------------------------------------------------------------------|
| `attribute_type` | string  | Yes      | The trend dimension. One of: `color`, `pattern`, `silhouette`, `sleeves`, `neckline`, `details`, `length`, `waist_rise` |
| `attribute_value`| string  | Yes      | The specific value to track (e.g., `"animal print"`, `"cuello en V"`, `"wide leg"`)          |
| `category`       | string  | No       | Filter by taxonomy category: `Hombre`, `Mujer`, or `Infantil`                                |
| `position`       | string  | No       | Filter by taxonomy position: `Prenda superior`, `Prenda inferior`, or `Calzado`              |
| `weeks`          | integer | No       | Number of past weeks to include. Range: `1`–`12`. Default: `4`.                              |

**Output Schema**

```json
{
  "attribute_type":  "pattern",
  "attribute_value": "animal print",
  "filters": {
    "category": null,
    "position": null
  },
  "history": [
    {
      "week_id":      "2025-W03",
      "presence_pct": 14.7,
      "trend_label":  "strong_uptrend",
      "delta":        3.2
    },
    {
      "week_id":      "2025-W02",
      "presence_pct": 11.5,
      "trend_label":  "uptrend",
      "delta":        1.8
    },
    {
      "week_id":      "2025-W01",
      "presence_pct": 9.7,
      "trend_label":  "uptrend",
      "delta":        2.1
    },
    {
      "week_id":      "2024-W52",
      "presence_pct": 7.6,
      "trend_label":  "emerging",
      "delta":        null
    }
  ]
}
```

| Output Field      | Type    | Description                                                                        |
|-------------------|---------|------------------------------------------------------------------------------------|
| `history`         | array   | Chronological list, most recent week first                                         |
| `week_id`         | string  | ISO week identifier for this data point                                            |
| `presence_pct`    | float   | Percentage presence for this attribute value in this week                          |
| `trend_label`     | string  | Momentum label for this week                                                       |
| `delta`           | float   | Change in `presence_pct` vs. the previous week. `null` for the oldest data point. |

---

#### comparePortals()

Compares attribute presence across portals for a given segment.

**Description:** Ranks all portals (or a specified subset) by the prevalence of each attribute value for a given attribute type and segment, enabling cross-portal comparison.

**Input Parameters**

| Parameter        | Type     | Required | Description                                                                                   |
|------------------|----------|----------|-----------------------------------------------------------------------------------------------|
| `attribute_type` | string   | Yes      | The trend dimension. One of: `color`, `pattern`, `silhouette`, `sleeves`, `neckline`, `details`, `length`, `waist_rise` |
| `category`       | string   | No       | Filter by taxonomy category: `Hombre`, `Mujer`, or `Infantil`                                |
| `position`       | string   | No       | Filter by taxonomy position: `Prenda superior`, `Prenda inferior`, or `Calzado`              |
| `portals`        | string[] | No       | Array of portal IDs to compare. Defaults to all 8 portals.                                   |
| `week_id`        | string   | No       | ISO week to compare. Defaults to the latest available week.                                   |

**Output Schema**

```json
{
  "week_id":        "2025-W03",
  "attribute_type": "pattern",
  "filters": {
    "category": "Mujer",
    "position": null
  },
  "results": [
    {
      "portal":          "asos",
      "attribute_value": "floral",
      "presence_pct":    28.3,
      "rank":            1
    },
    {
      "portal":          "zara",
      "attribute_value": "floral",
      "presence_pct":    19.6,
      "rank":            2
    },
    {
      "portal":          "hm",
      "attribute_value": "floral",
      "presence_pct":    15.1,
      "rank":            3
    }
  ]
}
```

| Output Field      | Type    | Description                                                       |
|-------------------|---------|-------------------------------------------------------------------|
| `portal`          | string  | Portal identifier                                                 |
| `attribute_value` | string  | The top-ranked attribute value for this portal in the segment     |
| `presence_pct`    | float   | Percentage of garments in the segment with this attribute value   |
| `rank`            | integer | Rank by `presence_pct` across the compared portals (1 = highest) |

---

#### getEmergingTrends()

Returns attributes that crossed the emergence threshold for the first time in the specified week.

**Description:** Identifies trend attributes that newly entered the `emerging` trend label status — meaning their presence exceeded the emergence threshold for the first time. Useful for spotting nascent trends before they peak.

**Input Parameters**

| Parameter  | Type   | Required | Description                                                                             |
|------------|--------|----------|-----------------------------------------------------------------------------------------|
| `category` | string | No       | Filter by taxonomy category: `Hombre`, `Mujer`, or `Infantil`                          |
| `position` | string | No       | Filter by taxonomy position: `Prenda superior`, `Prenda inferior`, or `Calzado`        |
| `week_id`  | string | No       | ISO week to evaluate for new emergences. Defaults to the latest available week.         |

**Output Schema**

```json
{
  "week_id": "2025-W03",
  "filters": {
    "category": null,
    "position": null
  },
  "emerging_trends": [
    {
      "attribute_type":   "pattern",
      "attribute_value":  "tie-dye",
      "presence_pct":     3.8,
      "first_seen_week":  "2025-W03"
    },
    {
      "attribute_type":   "color",
      "attribute_value":  "terracota",
      "presence_pct":     4.1,
      "first_seen_week":  "2025-W03"
    }
  ]
}
```

| Output Field      | Type   | Description                                                                                   |
|-------------------|--------|-----------------------------------------------------------------------------------------------|
| `attribute_type`  | string | The trend dimension for this emergent attribute                                               |
| `attribute_value` | string | The specific newly emergent value                                                             |
| `presence_pct`    | float  | Presence percentage in the specified week                                                     |
| `first_seen_week` | string | The ISO week in which this attribute crossed the emergence threshold for the first time       |

---

### 2.3 Action Group Lambda Contract

#### Bedrock Action Group Event Schema (Input from Agent)

When the Bedrock Agent invokes the `trend-query-action-lambda`, it delivers the following event:

```json
{
  "messageVersion": "1.0",
  "agent": {
    "name":        "blacksmith-fashion-agent",
    "id":          "ABCDEFGHIJ",
    "alias":       "TSTALIASID",
    "version":     "1"
  },
  "sessionId":   "session-abc123",
  "actionGroup": "TrendQueryActionGroup",
  "function":    "queryCurrentTrends",
  "parameters": [
    { "name": "attribute_type", "type": "string",  "value": "color" },
    { "name": "category",       "type": "string",  "value": "Mujer" },
    { "name": "position",       "type": "string",  "value": "Prenda superior" },
    { "name": "week_id",        "type": "string",  "value": "2025-W03" }
  ],
  "inputText": "What is the predominant color in women's t-shirts this week?"
}
```

| Field          | Type   | Description                                                        |
|----------------|--------|--------------------------------------------------------------------|
| `actionGroup`  | string | Always `TrendQueryActionGroup` for this action group               |
| `function`     | string | One of: `queryCurrentTrends`, `queryTrendHistory`, `comparePortals`, `getEmergingTrends` |
| `parameters`   | array  | Extracted parameters; each has `name`, `type`, and `value` fields  |
| `inputText`    | string | The original natural language query from the user                  |
| `sessionId`    | string | Agent session identifier for conversation continuity               |

#### Lambda Response Schema (Output Back to Agent)

```json
{
  "messageVersion": "1.0",
  "response": {
    "actionGroup": "TrendQueryActionGroup",
    "function":    "queryCurrentTrends",
    "functionResponse": {
      "responseState": "REPROMPT",
      "responseBody": {
        "TEXT": {
          "body": "<JSON string of the function output>"
        }
      }
    }
  }
}
```

For a successful response, `responseState` is omitted (defaults to success) and `responseBody.TEXT.body` contains the JSON-serialized function output from Section 2.2:

```json
{
  "messageVersion": "1.0",
  "response": {
    "actionGroup": "TrendQueryActionGroup",
    "function":    "queryCurrentTrends",
    "functionResponse": {
      "responseBody": {
        "TEXT": {
          "body": "{\"week_id\":\"2025-W03\",\"attribute_type\":\"color\",\"filters\":{\"category\":\"Mujer\",\"position\":\"Prenda superior\"},\"results\":[{\"attribute_value\":\"negro\",\"presence_pct\":38.4,\"trend_label\":\"stable\",\"sample_size\":192}]}"
        }
      }
    }
  }
}
```

#### Athena Query Execution Flow

The Lambda executes Athena queries using the following three-step pattern:

```python
import boto3, time

athena = boto3.client("athena", region_name="us-east-1")

# Step 1 — Start query execution
start_resp = athena.start_query_execution(
    QueryString="SELECT ...",
    QueryExecutionContext={"Database": "blacksmith_trends"},
    ResultConfiguration={
        "OutputLocation": "s3://blacksmith-athena-results/queries/"
    }
)
query_execution_id = start_resp["QueryExecutionId"]

# Step 2 — Poll until terminal state
TERMINAL_STATES = {"SUCCEEDED", "FAILED", "CANCELLED"}
MAX_POLLS       = 30
POLL_INTERVAL_S = 1.0

for attempt in range(MAX_POLLS):
    status_resp = athena.get_query_execution(
        QueryExecutionId=query_execution_id
    )
    state = status_resp["QueryExecution"]["Status"]["State"]
    if state in TERMINAL_STATES:
        break
    time.sleep(POLL_INTERVAL_S)
else:
    raise QueryTimeoutError(f"Athena query did not complete within {MAX_POLLS}s")

if state != "SUCCEEDED":
    raise AthenaQueryError(state, status_resp["QueryExecution"]["Status"]["StateChangeReason"])

# Step 3 — Retrieve results
results_resp = athena.get_query_results(
    QueryExecutionId=query_execution_id,
    MaxResults=1000
)
```

#### Error Responses

When the Lambda cannot fulfill the request, it returns a `responseState` of `FAILURE` and includes a structured error body:

```json
{
  "messageVersion": "1.0",
  "response": {
    "actionGroup": "TrendQueryActionGroup",
    "function":    "queryCurrentTrends",
    "functionResponse": {
      "responseState": "FAILURE",
      "responseBody": {
        "TEXT": {
          "body": "{\"error_code\":\"NO_DATA\",\"message\":\"No data available for week 2025-W03 and the specified filters.\",\"details\":{\"week_id\":\"2025-W03\",\"category\":\"Infantil\",\"position\":\"Calzado\"}}"
        }
      }
    }
  }
}
```

**Error Codes**

| Error Code        | HTTP Analog | Description                                                                      |
|-------------------|-------------|----------------------------------------------------------------------------------|
| `NO_DATA`         | 404         | No Parquet records match the specified week and filters                          |
| `INVALID_PARAMS`  | 400         | One or more input parameters have invalid values (e.g., unknown attribute_type)  |
| `QUERY_TIMEOUT`   | 504         | Athena query did not complete within the polling window (30 seconds)             |
| `ATHENA_ERROR`    | 500         | Athena returned a `FAILED` or `CANCELLED` execution state                        |

---

### 2.4 Agent Session API

Applications invoke the Bedrock Agent using the `bedrock-agent-runtime` AWS SDK client. There is no custom HTTP endpoint; all interaction is through the AWS SDK or CLI.

#### AWS SDK Invocation (Python)

```python
import boto3

agent_runtime = boto3.client("bedrock-agent-runtime", region_name="us-east-1")

response = agent_runtime.invoke_agent(
    agentId        = "ABCDEFGHIJ",        # Bedrock Agent ID
    agentAliasId   = "TSTALIASID",        # Agent alias (TSTALIASID for test; prod alias ID for production)
    sessionId      = "user-session-xyz",  # Caller-managed session identifier; reuse to continue a conversation
    inputText      = "What patterns are trending in men's upper garments?"
)
```

#### Request Parameters

| Parameter      | Type   | Required | Description                                                                              |
|----------------|--------|----------|------------------------------------------------------------------------------------------|
| `agentId`      | string | Yes      | The unique identifier of the Bedrock Agent                                               |
| `agentAliasId` | string | Yes      | The alias to invoke. Use `TSTALIASID` for the test alias; use the production alias ID for live traffic |
| `sessionId`    | string | Yes      | A caller-managed session identifier (up to 100 characters). Reuse the same value across turns to maintain conversation context |
| `inputText`    | string | Yes      | The natural language query from the user                                                 |

#### Response: Completion Stream

The `invoke_agent` response contains an `EventStream` under `response["completion"]`. Each chunk is a streaming event:

```python
full_response = ""

for event in response["completion"]:
    if "chunk" in event:
        chunk_text   = event["chunk"]["bytes"].decode("utf-8")
        full_response += chunk_text

print(full_response)
# e.g. "This week, the dominant patterns in men's upper garments are stripes (22.1%,
#        trending upward) and solid colors (liso, 41.3%, stable)..."
```

**Event Stream Types**

| Event Key          | Description                                                             |
|--------------------|-------------------------------------------------------------------------|
| `chunk`            | A streamed text fragment. Concatenate all `chunk.bytes` for the full response |
| `trace`            | Optional agent trace event for debugging (orchestration, observation)   |
| `returnControl`    | Not used in this configuration; Lambda fulfills all queries             |

**Session Continuation**

To continue a multi-turn conversation, reuse the same `sessionId`. The agent maintains context for the session duration (default: 1 hour of inactivity before session expiry).

```python
# Turn 1
response1 = agent_runtime.invoke_agent(
    agentId="ABCDEFGHIJ", agentAliasId="TSTALIASID",
    sessionId="user-session-xyz",
    inputText="What patterns are trending in women's clothing this week?"
)

# Turn 2 — agent retains context from Turn 1
response2 = agent_runtime.invoke_agent(
    agentId="ABCDEFGHIJ", agentAliasId="TSTALIASID",
    sessionId="user-session-xyz",  # same session
    inputText="How does that compare to last month?"
)
```

---

## Part 3 — Error Contracts

### 3.1 Standard Error Envelope

All Lambda functions in the pipeline return errors using a consistent envelope. Errors are never thrown as unhandled exceptions to Step Functions or the agent; they are caught and returned as structured responses.

```json
{
  "statusCode":  500,
  "error": {
    "code":      "PROCESSOR_BEDROCK_ERROR",
    "message":   "Bedrock InvokeModel failed after 2 retries.",
    "component": "image-processor-lambda",
    "request_id": "abc123-lambda-request-id",
    "timestamp":  "2025-01-20T01:15:01Z",
    "details": {
      "model_id":         "amazon.nova-pro-v1:0",
      "last_error":       "ThrottlingException",
      "retries_attempted": 2
    }
  }
}
```

| Field               | Type   | Description                                                              |
|---------------------|--------|--------------------------------------------------------------------------|
| `statusCode`        | integer| HTTP-style status code (`400` for client errors, `500` for system errors)|
| `error.code`        | string | Machine-readable error code (all caps, underscore-separated)            |
| `error.message`     | string | Human-readable error description                                         |
| `error.component`   | string | The Lambda or component where the error originated                       |
| `error.request_id`  | string | AWS Lambda request ID for CloudWatch correlation                         |
| `error.timestamp`   | string | ISO 8601 UTC timestamp of the error                                      |
| `error.details`     | object | Component-specific diagnostic context                                    |

---

### 3.2 Retry Strategies

#### ECS Fargate Scraper Tasks

Scraper tasks are retried by the Lambda Orchestrator using the ECS `RunTask` API. If a task exits with a non-zero exit code, the orchestrator schedules a replacement task.

| Parameter        | Value             |
|------------------|-------------------|
| Max retries      | 3                 |
| Retry condition  | Non-zero exit code or task stop code `TaskFailedToStart` |
| Delay between retries | 60 seconds (fixed) |
| Failure action   | Log to CloudWatch, publish to orchestrator DLQ, continue launching other portals |

#### Lambda Image Processor (Bedrock Invocations)

The image processor retries transient Bedrock errors with exponential backoff.

| Parameter              | Value                                                       |
|------------------------|-------------------------------------------------------------|
| Max retries            | 2                                                           |
| Retry condition        | `ThrottlingException`, `ServiceUnavailableException`, HTTP 5xx from Bedrock |
| Backoff strategy       | Exponential: `base_delay * 2^attempt` seconds               |
| Base delay             | 2 seconds                                                   |
| Jitter                 | Full jitter (multiply delay by `random(0.0, 1.0)`)          |
| Attempt 1 delay (max)  | ~2 seconds                                                  |
| Attempt 2 delay (max)  | ~4 seconds                                                  |
| Non-retryable errors   | `ValidationException`, `AccessDeniedException`, malformed JSON from model |

```python
import time, random

BASE_DELAY = 2.0
MAX_RETRIES = 2

for attempt in range(MAX_RETRIES + 1):
    try:
        response = bedrock.invoke_model(...)
        break
    except bedrock.exceptions.ThrottlingException as e:
        if attempt == MAX_RETRIES:
            raise
        delay = BASE_DELAY * (2 ** attempt) * random.random()
        time.sleep(delay)
```

#### Bedrock Agent Action Group Lambda (Athena Rate Limits)

Athena query submissions use a simple token-bucket approach to stay within concurrent query limits.

| Parameter              | Value                          |
|------------------------|--------------------------------|
| Max concurrent queries | 5 (configurable via env var `ATHENA_MAX_CONCURRENCY`) |
| Retry on `TooManyRequestsException` | Yes, up to 3 retries |
| Retry delay            | Fixed 500 ms                   |
| Query timeout          | 30 seconds (30 poll iterations × 1 s interval) |
| Timeout action         | Cancel Athena query, return `QUERY_TIMEOUT` error to agent |

#### Step Functions State Machine Retry Configuration

```json
{
  "Retry": [
    {
      "ErrorEquals": ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException"],
      "IntervalSeconds": 2,
      "MaxAttempts": 2,
      "BackoffRate": 2.0
    },
    {
      "ErrorEquals": ["States.TaskFailed"],
      "IntervalSeconds": 5,
      "MaxAttempts": 1,
      "BackoffRate": 1.0
    }
  ]
}
```

---

### 3.3 Dead Letter Queue Handling

Failed events and tasks that exhaust all retries are routed to Dead Letter Queues (DLQs) for manual inspection and potential replay.

#### DLQ Architecture

| Component                        | DLQ Name                             | Trigger Condition                                                     |
|----------------------------------|--------------------------------------|-----------------------------------------------------------------------|
| Lambda Orchestrator              | `blacksmith-orchestrator-dlq`        | Orchestrator Lambda itself fails (e.g., IAM error, timeout)           |
| ECS Scraper Task (max retries)   | `blacksmith-scraper-dlq`             | Scraper task fails all 3 retries                                       |
| Step Functions (state machine)   | `blacksmith-processor-dlq`           | State machine execution reaches `FAILED` terminal state               |
| Action Group Lambda              | `blacksmith-action-group-dlq`        | Lambda invocation error (not query errors, which are handled inline)   |

All DLQs are Amazon SQS Standard queues with the following configuration:

| Parameter                    | Value           |
|------------------------------|-----------------|
| Message retention period     | 14 days         |
| Visibility timeout           | 300 seconds     |
| Max receive count (before DLQ) | Per-component retry policy |

#### DLQ Message Schema

Each DLQ message body wraps the original event with failure context:

```json
{
  "original_event": {
    "execution_id": "zara_2025-W03_mujer_abc123",
    "s3_bucket":    "blacksmith-raw-images",
    "image_key":    "raw/2025-W03/zara/zara_2025-W03_mujer_abc123.jpg"
  },
  "failure": {
    "error_code":         "PROCESSOR_BEDROCK_ERROR",
    "message":            "Bedrock InvokeModel failed after 2 retries.",
    "component":          "image-processor-lambda",
    "failed_at":          "2025-01-20T01:15:05Z",
    "retries_exhausted":  2,
    "lambda_request_id":  "abc123-lambda-request-id"
  }
}
```

#### Replay Procedure

To replay a DLQ message after the underlying issue is resolved:

1. Read the message from the SQS DLQ.
2. Extract `original_event` from the message body.
3. Start a new Step Functions execution (for processor failures) or invoke the orchestrator Lambda (for scraper failures) with `original_event` as the input.
4. Delete the message from the DLQ after confirming successful replay.

```python
import boto3, json

sqs = boto3.client("sqs")
sfn = boto3.client("stepfunctions")

messages = sqs.receive_message(
    QueueUrl="https://sqs.us-east-1.amazonaws.com/123456789012/blacksmith-processor-dlq",
    MaxNumberOfMessages=10
)

for msg in messages.get("Messages", []):
    body = json.loads(msg["Body"])
    sfn.start_execution(
        stateMachineArn="arn:aws:states:us-east-1:123456789012:stateMachine:blacksmith-image-processor",
        input=json.dumps(body["original_event"])
    )
    sqs.delete_message(
        QueueUrl="https://sqs.us-east-1.amazonaws.com/123456789012/blacksmith-processor-dlq",
        ReceiptHandle=msg["ReceiptHandle"]
    )
```
