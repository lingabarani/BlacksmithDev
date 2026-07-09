# Entity Relationship Diagram — Blacksmith Fashion Trends Bridge

## Overview

This document describes the **logical data model** for the Blacksmith Fashion Trends Bridge pipeline. The project is a serverless AWS data pipeline with no relational database. There are no SQL tables — all persistent state lives in Amazon S3 as raw image files, Parquet datasets, and JSON metadata objects. The AWS Glue Data Catalog provides a logical schema layer on top of those Parquet files, enabling SQL-style querying via Athena and schema governance via Glue crawlers.

The entities below are therefore **logical constructs** that map to S3 objects or Parquet records rather than to database rows. Relationships are enforced at the application layer (Lambda functions and Glue ETL jobs) rather than by foreign-key constraints. Primary keys and foreign keys are represented as string fields whose values are controlled by the pipeline code.

---

## Mermaid ERD

```mermaid
erDiagram

    portal {
        string portal_id PK
        string name
        string portal_type
        string base_url
        string scrape_paths
        boolean active
    }

    scraping_job {
        string job_id PK
        string portal_id FK
        string week_id
        string status
        timestamp started_at
        timestamp completed_at
        integer images_scraped
        integer errors_count
    }

    raw_image {
        string image_id PK
        string job_id FK
        string portal_id FK
        string week_id
        string source_url
        string s3_path
        string category
        string position
        timestamp scraped_at
    }

    image_analysis_result {
        string result_id PK
        string image_id FK
        string portal_id FK
        string week_id
        string category
        string position
        string subcategory
        string garment_type
        string predominant_color
        string pattern
        string design
        float confidence_score
        string model_id
        timestamp analyzed_at
        string s3_parquet_path
    }

    weekly_trend_aggregate {
        string aggregate_id PK
        string week_id
        string portal_id FK
        string category
        string position
        string subcategory
        string garment_type
        string attribute_type
        string attribute_value
        float presence_pct
        float prev_week_pct
        float week_over_week_delta
        string trend_label
        integer sample_size
        timestamp computed_at
    }

    garment_taxonomy {
        string taxonomy_id PK
        string category
        string position
        string subcategory
        string garment_type
    }

    portal ||--o{ scraping_job : "has"
    scraping_job ||--o{ raw_image : "produces"
    portal ||--o{ raw_image : "sourced from"
    raw_image ||--o| image_analysis_result : "analyzed into"
    portal ||--o{ image_analysis_result : "contributes to"
    portal ||--o{ weekly_trend_aggregate : "aggregated into"
    garment_taxonomy ||--o{ image_analysis_result : "classifies"
```

---

## Entity Descriptions

### portal

**Purpose:** Configuration record for each fashion portal that the scraper targets. Portals are the top-level organisational unit of the pipeline — every other entity traces back to a portal.

**Storage layer:** S3 path `s3://<config-bucket>/portals/<portal_id>.json` (one JSON file per portal). Not stored in Parquet; managed as static configuration objects. Optionally surfaced as a Glue table for join purposes.

**Partition keys:** None — the dataset is small enough to be read in full each run.

**Row lifecycle:** Created manually when a new portal is onboarded. The `active` flag is set to `false` to disable scraping without deleting the record. Portal configs are never deleted; they are archived by setting `active = false`.

---

### scraping_job

**Purpose:** Runtime record tracking one execution of the scraper for a specific portal in a specific ISO week. Captures job health metrics (images scraped, error count) and timing data used for observability and retry logic.

**Storage layer:** S3 path `s3://<state-bucket>/scraping-jobs/<week_id>/<portal_id>/<job_id>.json`. Written by the Lambda scraper at job start and updated on completion.

**Partition keys:** `week_id`, `portal_id`.

**Row lifecycle:** Created when the scraping Lambda is invoked. Status transitions: `pending → running → completed | failed`. Completed and failed records are retained indefinitely for audit and re-run purposes.

---

### raw_image

**Purpose:** Represents one scraped image file and its associated metadata. The `image_id` is a SHA-256 content hash of the image bytes, providing natural deduplication — re-scraping the same image produces the same `image_id`.

**Storage layer:**
- Image binary: `s3://<raw-bucket>/raw-images/<week_id>/<portal_id>/<category>/<image_id>.jpg`
- Metadata sidecar: `s3://<raw-bucket>/raw-images/<week_id>/<portal_id>/<category>/<image_id>.json`
- Also recorded as rows in the Glue table `raw_images_metadata` (see Glue Catalog section).

**Partition keys:** `week_id`, `portal_id`, `category`.

**Row lifecycle:** Written once by the scraping Lambda. Images are never modified after write. Retention policy: raw images are moved to S3 Glacier after 90 days; metadata Parquet is retained indefinitely.

---

### image_analysis_result

**Purpose:** The output of the AI vision model (Amazon Nova Pro) for one raw image. Records the structured garment attributes extracted from the image — colour, pattern, design details, garment type, subcategory — together with the model's confidence score and the model version used.

**Storage layer:** Parquet files under `s3://<processed-bucket>/image-analysis-results/week_id=<W>/portal_id=<P>/category=<C>/part-*.parquet`. One Parquet partition per (week, portal, category) combination. Surfaced via the Glue table `image_analysis_results`.

**Partition keys:** `week_id`, `portal_id`, `category`.

**Row lifecycle:** Written by the analysis Lambda after the AI model returns a response. Results are immutable after write. If a re-analysis run is triggered (e.g. model upgrade), a new `result_id` is written rather than overwriting the old record; downstream aggregation jobs select the latest `analyzed_at` per `image_id`.

---

### weekly_trend_aggregate

**Purpose:** Pre-computed trend summary for one (week, portal, category, position, attribute type, attribute value) combination. Stores the percentage presence of each attribute value across all images in that slice, the delta versus the prior week, and a human-readable trend label.

**Storage layer:** Parquet files under `s3://<processed-bucket>/weekly-trend-aggregates/week_id=<W>/portal_id=<P>/category=<C>/part-*.parquet`. Surfaced via the Glue table `weekly_trend_aggregates`.

**Partition keys:** `week_id`, `portal_id`, `category`.

**Row lifecycle:** Written by the aggregation Glue job every Monday after all analysis jobs for the previous week have completed. If the aggregation job is re-run, the Parquet partition is overwritten in full (write-replace semantics). Historical aggregate partitions are immutable once their week has closed.

---

### garment_taxonomy

**Purpose:** A controlled vocabulary / lookup table that defines the valid combinations of (category, position, subcategory, garment_type). Used by the analysis Lambda to validate and normalise the garment classification output from the AI model before writing the result record.

**Storage layer:** `s3://<config-bucket>/garment-taxonomy/taxonomy.parquet` — a single Parquet file read at Lambda cold-start and cached in memory. Also available as a Glue table for Athena join queries.

**Partition keys:** None — the taxonomy is small and read in full.

**Row lifecycle:** Managed as a versioned config artifact. When new garment types are added, a new version of the file is published. Lambda deployments are coordinated with taxonomy updates so that analysis results always reference the current taxonomy version.

---

## Partitioning Strategy

All Parquet datasets in the pipeline are partitioned by **`week_id` → `portal_id` → `category`**, in that order. This three-level hierarchy is chosen for the following reasons:

1. **`week_id` (outermost partition):** The primary query dimension for trend analysis is the ISO week. Partitioning by week first means that Athena and Glue jobs scanning a single week skip all other week partitions entirely, reducing both cost and latency. Weekly aggregation jobs write to a single `week_id` partition, so writes never touch existing partitions.

2. **`portal_id` (middle partition):** Trend reports are always scoped to a single portal (Asos trends vs Zara trends are not mixed). Placing `portal_id` as the second level means portal-scoped queries scan only the relevant portal sub-tree.

3. **`category` (innermost partition):** Fashion analysis is always split by demographic category (Hombre / Mujer / Infantil). This final partition level allows category-level queries to skip irrelevant data and matches the natural unit of analysis in downstream dashboards.

Partition values are embedded in the S3 key using Hive-style naming (`week_id=2024-W01/portal_id=asos/category=Mujer/`) so that Glue crawlers automatically discover and register new partitions.

---

## Glue Catalog Tables

The following three Glue tables provide the logical schema layer over the Parquet datasets. All tables are registered in the Glue database `blacksmith_fashion`.

### `raw_images_metadata`

| Property | Value |
|---|---|
| Glue database | `blacksmith_fashion` |
| S3 location | `s3://<raw-bucket>/raw-images/` |
| Format | Parquet (metadata sidecars only; image binaries are not included) |
| Partition columns | `week_id`, `portal_id`, `category` |
| Primary key (logical) | `image_id` |
| Updated by | Scraping Lambda (per image write) |

This table records one row per scraped image. It is the entry point for all downstream processing — the analysis Lambda queries this table to find images that have not yet been analysed.

---

### `image_analysis_results`

| Property | Value |
|---|---|
| Glue database | `blacksmith_fashion` |
| S3 location | `s3://<processed-bucket>/image-analysis-results/` |
| Format | Parquet |
| Partition columns | `week_id`, `portal_id`, `category` |
| Primary key (logical) | `result_id` |
| Updated by | Analysis Lambda (per image, after model inference) |

This table holds the structured garment attributes extracted by the AI vision model. It joins to `raw_images_metadata` on `image_id` and is the source table for the aggregation Glue job.

---

### `weekly_trend_aggregates`

| Property | Value |
|---|---|
| Glue database | `blacksmith_fashion` |
| S3 location | `s3://<processed-bucket>/weekly-trend-aggregates/` |
| Format | Parquet |
| Partition columns | `week_id`, `portal_id`, `category` |
| Primary key (logical) | `aggregate_id` |
| Updated by | Aggregation Glue job (weekly batch, write-replace per partition) |

This is the final output table consumed by the reporting API and dashboards. Each row represents one trend data point for a specific attribute value within a (week, portal, category, position) slice.

---

## Key Relationships Explained

### portal → scraping_job (one-to-many)

Each portal can have many scraping jobs over time — one per week per run, plus any retry runs. A scraping job always belongs to exactly one portal. This relationship drives the scheduling logic: the orchestrator checks which active portals have no `completed` job for the current `week_id` and creates new `pending` jobs for them.

### scraping_job → raw_image (one-to-many)

One scraping job produces zero or many raw images. The zero case occurs when a job fails before any images are saved. The `images_scraped` counter on the job record reflects how many raw_image records were successfully written. Each raw_image belongs to exactly one scraping job, capturing the provenance of when and how the image was collected.

### portal → raw_image (one-to-many, denormalised)

`portal_id` is stored directly on `raw_image` as a convenience denormalisation — it is derivable via `scraping_job`, but embedding it directly on `raw_image` avoids a join in the analysis Lambda and in Athena queries. Every raw_image is associated with exactly one portal.

### raw_image → image_analysis_result (one-to-zero-or-one)

Each raw image is analysed at most once per analysis run, producing zero or one `image_analysis_result` records. Zero results occur when the AI model call fails or returns a low-confidence response below the acceptance threshold. The analysis Lambda uses this relationship to implement idempotency — before calling the model, it checks whether a result already exists for the `image_id` in the current week's partition.

### portal → image_analysis_result (one-to-many, denormalised)

As with `raw_image`, `portal_id` is embedded on `image_analysis_result` to enable efficient partition pruning when querying results by portal without joining through `raw_image`.

### portal → weekly_trend_aggregate (one-to-many)

Each portal has many aggregate rows — one per (week, category, position, attribute type, attribute value) combination. The aggregation Glue job groups `image_analysis_results` by portal and computes presence percentages within each portal independently, so trend data is always portal-scoped.

### garment_taxonomy → image_analysis_result (one-to-many)

The garment taxonomy acts as a controlled-vocabulary reference. Each `image_analysis_result` row references one taxonomy entry implicitly via the (category, position, subcategory, garment_type) combination. The analysis Lambda validates that the AI model output matches a known taxonomy entry before persisting the result, ensuring referential integrity at the application layer. One taxonomy entry can appear across many result records (many images can be classified as the same garment type).

---

## Data Lifecycle

Data in the Blacksmith pipeline flows through three stages: ingestion, enrichment, and aggregation.

**Stage 1 — Ingestion (raw_image)**

The scraping Lambda is triggered on a weekly schedule (Monday 00:00 UTC) for each active portal. It crawls the portal's `scrape_paths`, downloads product images, computes a SHA-256 hash per image, and writes the image binary plus a JSON metadata sidecar to S3. A `raw_image` record is created for each successful download. The `scraping_job` record is updated with the running count of images scraped and any errors encountered. At this stage, images have no garment attributes — they are unstructured binary data with basic metadata (URL, category, position, timestamp).

**Stage 2 — Enrichment (image_analysis_result)**

After all scraping jobs for a given week complete (or after a configurable deadline), the analysis Lambda is triggered per portal per category. It queries the `raw_images_metadata` Glue table to identify all `image_id` values for the current week that do not yet have a corresponding record in `image_analysis_results`. For each unanalysed image, it calls the Amazon Nova Pro vision model with a structured prompt requesting garment classification. The model response is validated against the `garment_taxonomy`, and a new `image_analysis_result` record is written to the Parquet dataset. Images that fail validation or fall below the confidence threshold are logged but not written — they remain as raw_images with no analysis result.

**Stage 3 — Aggregation (weekly_trend_aggregate)**

Once all analysis results for a given week are written, the aggregation Glue job runs. For each (portal, category, position, subcategory, garment_type, attribute_type) slice, it counts the number of result records that contain each `attribute_value`, divides by the total sample size for that slice, and computes `presence_pct`. It then joins against the previous week's `weekly_trend_aggregate` partition to compute `prev_week_pct` and `week_over_week_delta`. Based on the delta magnitude, a `trend_label` is assigned (emerging, strong_uptrend, uptrend, stable, downtrend, strong_downtrend). The output is written as a new Parquet partition, completing the data lifecycle for that week. The downstream reporting API reads exclusively from the `weekly_trend_aggregates` table — it never queries raw images or analysis results directly.
