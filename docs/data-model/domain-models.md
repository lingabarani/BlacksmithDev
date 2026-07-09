# Domain Models — Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics  
**Client:** Blacksmith Research  
**Version:** 1.0  
**Date:** 2026-07-09

---

## Table of Contents

1. [Domain Overview](#1-domain-overview)
2. [Core Domain Entities](#2-core-domain-entities)
3. [Value Objects](#3-value-objects)
4. [Aggregation Rules](#4-aggregation-rules)
5. [Domain Events](#5-domain-events)
6. [Controlled Vocabularies](#6-controlled-vocabularies)
7. [Bounded Context Map](#7-bounded-context-map)

---

## 1. Domain Overview

The BRIDGE Fashion Trends Analytics system is a weekly data pipeline that ingests fashion catalog images from curated portals, applies GenAI-based visual analysis to extract structured trend attributes, and aggregates results into queryable trend signals. The domain is partitioned into four bounded contexts:

**Ingestion** is responsible for discovering, downloading, and storing raw catalog images from fashion portals. It owns the portal registry and scraping job lifecycle. Ingestion produces raw image records that are handed off to Classification.

**Classification** applies the garment taxonomy to each raw image, assigning it to a position in the four-level hierarchy (Categoría → Posición → Subcategoría → Tipo de prenda). Classification also invokes the GenAI model to extract trend attributes from the image, producing a fully annotated `ImageAnalysisResult`. This context owns the taxonomy vocabulary and model invocation.

**Trend Analysis** consumes completed image analysis results and computes weekly aggregates. It calculates per-segment presence percentages for each trend attribute, applies normalization across portals, compares rolling windows to detect velocity, and assigns a `TrendLabel` to each signal. This is the primary analytics engine of the system.

**Querying** exposes the aggregated trend data to downstream consumers — dashboards, reports, and API clients. It reads from the weekly aggregates produced by Trend Analysis and provides filtering, sorting, and export capabilities. Querying is read-only and does not mutate domain state.

The weekly cadence ties all four contexts together: each pipeline run is anchored to an ISO week identifier (`WeekId`), and all persisted records carry that identifier to enable longitudinal comparison.

---

## 2. Core Domain Entities

### 2.1 Portal

A `Portal` represents one of the eight fashion sources from which catalog images are scraped. Portals are classified by their editorial role, which influences how their trend signals are weighted during aggregation.

```typescript
type PortalType = "ecommerce" | "influencer_trend" | "editorial_trend";

interface Portal {
  id: string;               // Stable slug, e.g. "asos", "vogue"
  name: string;             // Display name, e.g. "ASOS", "Vogue"
  type: PortalType;
  base_url: string;         // Root URL, e.g. "https://www.asos.com"
  scrape_paths: string[];   // Relative paths to scrape, e.g. ["/women/dresses", "/men/tops"]
  active: boolean;          // Whether this portal is included in the weekly run
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `id` | `string` | Immutable slug used as foreign key throughout the system | Lowercase, no spaces, unique |
| `name` | `string` | Human-readable display name | Non-empty |
| `type` | `PortalType` | Editorial role of the portal | Must be one of the three enum values |
| `base_url` | `string` | Root URL without trailing slash | Valid URL |
| `scrape_paths` | `string[]` | List of URL paths to include in scraping | At least one path required when `active = true` |
| `active` | `boolean` | Controls inclusion in scheduled pipeline runs | Default: `true` |

**Known portals:**

| id | name | type |
|---|---|---|
| `asos` | ASOS | ecommerce |
| `revolve` | Revolve | ecommerce |
| `zara` | Zara | ecommerce |
| `hm` | H&M | ecommerce |
| `mango` | Mango | ecommerce |
| `shein` | Shein | ecommerce |
| `hypebeast` | Hypebeast | influencer_trend |
| `vogue` | Vogue | editorial_trend |

---

### 2.2 ScrapingJob

A `ScrapingJob` represents a single scheduled execution of the scraper for one portal during one week. One job is created per portal per week run.

```typescript
type JobStatus = "pending" | "running" | "completed" | "failed" | "partial";

interface ScrapingJobError {
  url: string;
  error_code: string;
  message: string;
  occurred_at: string; // ISO 8601 datetime
}

interface ScrapingJob {
  job_id: string;          // UUID
  portal_id: string;       // FK → Portal.id
  week_id: string;         // FK → WeekId value object, e.g. "2026-W28"
  status: JobStatus;
  started_at: string;      // ISO 8601 datetime
  completed_at: string | null;
  images_scraped: number;
  errors: ScrapingJobError[];
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `job_id` | `string` | Unique job identifier | UUID v4 |
| `portal_id` | `string` | The portal being scraped | Must reference an active `Portal` |
| `week_id` | `string` | The ISO week this run belongs to | Format: `YYYY-WNN` |
| `status` | `JobStatus` | Lifecycle state of the job | `partial` indicates completion with some errors |
| `started_at` | `string` | Timestamp when the job began | ISO 8601 |
| `completed_at` | `string \| null` | Timestamp when the job ended; null if still running | ISO 8601 or null |
| `images_scraped` | `number` | Count of images successfully downloaded | Non-negative integer |
| `errors` | `ScrapingJobError[]` | List of per-URL failures encountered | May be empty |

---

### 2.3 RawImage

A `RawImage` is an individual catalog image that has been successfully downloaded and stored. It carries the minimum metadata needed for downstream classification — source provenance, temporal anchor, and the pre-assigned category context scraped from the portal's URL structure.

```typescript
interface RawImage {
  image_id: string;         // UUID
  portal_id: string;        // FK → Portal.id
  week_id: string;          // FK → WeekId value object
  source_url: string;       // Original URL of the image on the portal
  s3_path: string;          // Storage path, e.g. "s3://bucket/raw/2026-W28/asos/abc123.jpg"
  category: string;         // Pre-classified Categoría from scrape path context
  position: string | null;  // Pre-classified Posición if determinable from path
  scraped_at: string;       // ISO 8601 datetime
  content_hash: string;     // SHA-256 of image bytes, for deduplication
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `image_id` | `string` | Unique image identifier | UUID v4 |
| `portal_id` | `string` | Source portal | FK → `Portal.id` |
| `week_id` | `string` | Week in which this image was scraped | Format: `YYYY-WNN` |
| `source_url` | `string` | Original image URL | Valid URL; preserved for audit |
| `s3_path` | `string` | Object storage path of the downloaded image | Must be non-empty after successful download |
| `category` | `string` | Categoría inferred from URL path at scrape time | One of: `Hombre`, `Mujer`, `Infantil` |
| `position` | `string \| null` | Posición inferred from URL path, if available | One of: `Prenda superior`, `Prenda inferior`, `Calzado`; null if not determinable |
| `scraped_at` | `string` | Download timestamp | ISO 8601 |
| `content_hash` | `string` | SHA-256 digest of raw image bytes | 64-character hex string; used to skip re-analysis of duplicate images |

---

### 2.4 GarmentClassification

`GarmentClassification` is a value-like entity that represents the full four-level taxonomy assignment for a garment. It is embedded within `ImageAnalysisResult` and forms the primary grouping key for aggregation.

```typescript
interface GarmentClassification {
  category: string;      // Level 1: "Hombre" | "Mujer" | "Infantil"
  position: string;      // Level 2: "Prenda superior" | "Prenda inferior" | "Calzado"
  subcategory: string;   // Level 3: "Ropa exterior" | "Ropa interior" (N/A for Calzado)
  garment_type: string;  // Level 4: specific garment type (see taxonomy)
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `category` | `string` | Top-level gender/age group | Enumerated: `Hombre`, `Mujer`, `Infantil` |
| `position` | `string` | Broad garment position | Enumerated: `Prenda superior`, `Prenda inferior`, `Calzado` |
| `subcategory` | `string` | Clothing layer for apparel | Enumerated: `Ropa exterior`, `Ropa interior`; value is `"N/A"` for `Calzado` position |
| `garment_type` | `string` | Specific garment type | Must be a valid type for the given (category, position, subcategory) combination per the taxonomy |

The valid combinations of (category, position, subcategory, garment_type) are fully enumerated in the [taxonomy tables in Section 6](#61-garment-taxonomy).

---

### 2.5 TrendAttributes

`TrendAttributes` holds the GenAI-extracted visual parameters for one garment image. It is embedded within `ImageAnalysisResult`.

```typescript
interface TrendAttributes {
  predominant_color: string;    // Single dominant color
  pattern: string;              // Surface pattern
  design: DesignDetail[];       // One or more design attributes
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `predominant_color` | `string` | The single most visually dominant color | Must be a value from the `PredominantColor` vocabulary |
| `pattern` | `string` | Surface pattern type | Must be a value from the `Pattern` vocabulary |
| `design` | `DesignDetail[]` | Multi-valued design attributes | At least one entry required; each entry must use a valid (attribute_type, value) pair |

---

### 2.6 DesignDetail

`DesignDetail` represents a single extracted design characteristic. Because a garment can express multiple design attributes simultaneously (e.g., a silhouette and a neckline type and a set of decorative details), design is modeled as a collection of `DesignDetail` items rather than a flat field.

```typescript
type DesignAttributeType =
  | "silhouette"
  | "sleeves"
  | "neckline"
  | "details"
  | "length"
  | "waist_rise";

interface DesignDetail {
  attribute_type: DesignAttributeType;
  value: string;
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `attribute_type` | `DesignAttributeType` | Which design dimension this entry describes | Must be one of the six enum values |
| `value` | `string` | The specific attribute value for that dimension | Must be a valid value for the given `attribute_type` per the `Design` vocabularies in Section 6 |

**Examples:**

```json
[
  { "attribute_type": "silhouette", "value": "Oversized" },
  { "attribute_type": "neckline",   "value": "Cuello V" },
  { "attribute_type": "details",    "value": "Bordado" }
]
```

---

### 2.7 ImageAnalysisResult

`ImageAnalysisResult` is the central output of the Classification context. It combines a raw image with its taxonomy assignment and extracted trend attributes into a single record that feeds the Trend Analysis pipeline.

```typescript
interface ImageAnalysisResult {
  result_id: string;                          // UUID
  image_id: string;                           // FK → RawImage.image_id
  week_id: string;                            // Denormalized for query efficiency
  portal_id: string;                          // Denormalized for query efficiency
  classification: GarmentClassification;
  trend_attributes: TrendAttributes;
  confidence_score: number;                   // 0.0–1.0
  model_id: string;                           // GenAI model version used
  analyzed_at: string;                        // ISO 8601 datetime
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `result_id` | `string` | Unique result identifier | UUID v4 |
| `image_id` | `string` | The source image | FK → `RawImage.image_id`; unique (one result per image) |
| `week_id` | `string` | ISO week of the source image | Denormalized from `RawImage` for join-free reads |
| `portal_id` | `string` | Source portal | Denormalized from `RawImage` for join-free reads |
| `classification` | `GarmentClassification` | Full four-level taxonomy assignment | All four fields required |
| `trend_attributes` | `TrendAttributes` | Extracted visual parameters | All fields required; design must be non-empty |
| `confidence_score` | `number` | Model's self-reported confidence across all extracted fields | `ConfidenceScore` value object: range [0.0, 1.0] |
| `model_id` | `string` | Identifier of the GenAI model version | Non-empty; enables reproducibility auditing |
| `analyzed_at` | `string` | Timestamp of analysis | ISO 8601 |

---

### 2.8 WeeklyTrendAggregate

`WeeklyTrendAggregate` is the primary output of the Trend Analysis context. Each record represents the statistical presence and trend velocity of one attribute value within one segment (portal + taxonomy slice) for one week.

```typescript
interface WeeklyTrendAggregate {
  week_id: string;              // FK → WeekId value object
  portal_id: string;            // FK → Portal.id; "ALL" for cross-portal aggregates
  category: string;             // Garment Categoría
  position: string;             // Garment Posición
  subcategory: string;          // Garment Subcategoría
  garment_type: string;         // Garment Tipo de prenda
  attribute_type: string;       // Which trend dimension (e.g., "predominant_color")
  attribute_value: string;      // The specific value (e.g., "Negro")
  presence_pct: number;         // % of images in segment that exhibit this value
  week_over_week_delta: number; // Change in presence_pct vs. prior week
  trend_label: TrendLabel;      // Classified trend signal
  sample_size: number;          // Number of images in the segment for this week
}
```

| Field | Type | Description | Constraints |
|---|---|---|---|
| `week_id` | `string` | The week this aggregate covers | Format: `YYYY-WNN` |
| `portal_id` | `string` | Scoped portal, or `"ALL"` for cross-portal | FK → `Portal.id` or literal `"ALL"` |
| `category` | `string` | Taxonomy level 1 | Enumerated |
| `position` | `string` | Taxonomy level 2 | Enumerated |
| `subcategory` | `string` | Taxonomy level 3 | Enumerated; `"N/A"` for Calzado |
| `garment_type` | `string` | Taxonomy level 4 | Enumerated per taxonomy |
| `attribute_type` | `string` | Which trend parameter dimension | One of: `predominant_color`, `pattern`, `silhouette`, `sleeves`, `neckline`, `details`, `length`, `waist_rise` |
| `presence_pct` | `number` | Percentage of segment images with this attribute value | `PresencePercentage` value object: range [0.0, 100.0] |
| `week_over_week_delta` | `number` | Difference in `presence_pct` vs. the prior week's aggregate for the same segment | Negative indicates decline; null if no prior week data |
| `trend_label` | `TrendLabel` | Classified trend signal derived from velocity | Enumerated; see `TrendLabel` entity |
| `sample_size` | `number` | Image count underpinning the percentage | Positive integer; aggregates with `sample_size < 10` should be flagged as low-confidence |

---

### 2.9 TrendLabel

`TrendLabel` is an enumerated entity that classifies the directional momentum of a trend signal. Labels are assigned during the aggregation step based on the week-over-week delta and the rolling window pattern.

```typescript
type TrendLabel =
  | "emerging"          // Signal newly appearing; presence_pct low but rising sharply
  | "strong_uptrend"    // Sustained and accelerating upward movement
  | "uptrend"           // Moderate upward movement
  | "stable"            // Minimal change across the observation window
  | "downtrend"         // Moderate downward movement
  | "strong_downtrend"; // Sustained and accelerating downward movement
```

| Value | Description |
|---|---|
| `emerging` | Attribute value appears for the first time or after absence, with a steep initial rise. Presence percentage is relatively low (typically < 15%) but the delta is high. |
| `strong_uptrend` | Consistently increasing presence across the 3–4 week window; delta above threshold. |
| `uptrend` | Increasing presence within the window; below the strong threshold. |
| `stable` | Week-over-week deltas are within ±2 percentage points across the window. |
| `downtrend` | Decreasing presence within the window; above the strong negative threshold. |
| `strong_downtrend` | Consistently decreasing presence across the window; delta below negative threshold. |

---

## 3. Value Objects

Value objects are immutable, identity-less types defined entirely by their value and invariants.

### 3.1 WeekId

Represents an ISO 8601 week identifier. All time-anchored entities in the system use `WeekId` as their temporal key, ensuring consistent cross-entity joins and window calculations.

```typescript
type WeekId = string; // Format: YYYY-WNN, e.g. "2026-W28"
```

| Property | Specification |
|---|---|
| Format | `YYYY-WNN` where `YYYY` is the ISO week-year (4 digits) and `NN` is the week number (01–53), zero-padded |
| Example | `"2026-W01"`, `"2026-W28"`, `"2025-W53"` |
| Constraint | Week number must be valid for the given year per ISO 8601 |
| Usage | Foreign key on `ScrapingJob`, `RawImage`, `ImageAnalysisResult`, `WeeklyTrendAggregate` |

The week boundaries follow ISO 8601: weeks start on Monday and the first week of the year is the one containing the first Thursday of the year. A year may have either 52 or 53 weeks.

### 3.2 ConfidenceScore

Represents the GenAI model's self-reported confidence for the full set of extracted attributes on a single image analysis result.

```typescript
type ConfidenceScore = number; // Range: [0.0, 1.0], inclusive
```

| Property | Specification |
|---|---|
| Type | `float` (64-bit) |
| Range | `0.0` (no confidence) to `1.0` (maximum confidence) |
| Precision | Two decimal places in storage |
| Threshold | Results with `confidence_score < 0.5` should be excluded from aggregation |

### 3.3 PresencePercentage

Represents the proportion of images in a segment that exhibit a given attribute value, expressed as a percentage.

```typescript
type PresencePercentage = number; // Range: [0.0, 100.0], inclusive
```

| Property | Specification |
|---|---|
| Type | `float` (64-bit) |
| Range | `0.0` (absent) to `100.0` (universal) |
| Precision | Two decimal places in storage |
| Computation | `(count of images with attribute_value in segment / total images in segment) × 100` |

---

## 4. Aggregation Rules

The Trend Analysis context computes `WeeklyTrendAggregate` records from `ImageAnalysisResult` records through a five-step process. This process runs once per week after all scraping and classification jobs for that week are marked `completed`.

### Step 1 — Group by Segment

Partition all `ImageAnalysisResult` records for the target `week_id` into segments. A segment is defined by the unique combination of:

```
(portal_id, category, position, subcategory, garment_type)
```

Each attribute dimension (predominant_color, pattern, and each DesignDetail attribute_type) is then further sub-grouped by its specific value within each segment. Only results with `confidence_score >= 0.5` are included.

### Step 2 — Calculate Presence Percentage

Within each (segment, attribute_type, attribute_value) group, compute:

```
presence_pct = (count of results with this attribute_value) / (total results in segment) × 100
```

Record the `sample_size` as the total results in the segment. For `DesignDetail` attributes, note that a single image may contribute to multiple `attribute_value` groups within the same `attribute_type` (e.g., an image with both `Bordado` and `Flecos` design details contributes to both). In this case the denominator remains the total image count, not the total attribute count.

### Step 3 — Normalize by Portal

After per-portal presence percentages are calculated, compute cross-portal aggregates using `portal_id = "ALL"`. Cross-portal `presence_pct` is computed as the weighted average of per-portal values, weighting by each portal's `sample_size` for that segment:

```
presence_pct_ALL = Σ (presence_pct_portal × sample_size_portal) / Σ sample_size_portal
```

Portal type weighting (ecommerce vs. editorial vs. influencer) may be applied as a multiplier during cross-portal normalization if configured; default weights are equal.

### Step 4 — Compare Rolling Window

For each (segment, attribute_type, attribute_value) combination, retrieve the corresponding `WeeklyTrendAggregate` records for the 3 prior weeks (or as many as are available). Compute:

```
week_over_week_delta = presence_pct[current_week] − presence_pct[prior_week]
```

If no prior week record exists (e.g., the system is in its first week of operation), set `week_over_week_delta = null` and assign `trend_label = "stable"` by default.

Also compute the velocity trend across the available window: whether the delta itself is accelerating, decelerating, or stable across 2–3 consecutive week comparisons.

### Step 5 — Assign Trend Label

Apply the following labeling logic using the `week_over_week_delta` and the rolling window velocity:

| Condition | Label |
|---|---|
| `presence_pct < 15` and `week_over_week_delta > 5` (newly appearing) | `emerging` |
| `week_over_week_delta > 5` and velocity is accelerating or flat | `strong_uptrend` |
| `week_over_week_delta` in (2, 5] or rising with decelerating velocity | `uptrend` |
| `abs(week_over_week_delta) <= 2` | `stable` |
| `week_over_week_delta` in [-5, -2) | `downtrend` |
| `week_over_week_delta < -5` | `strong_downtrend` |

Thresholds are configurable and should be reviewed at end of each quarter based on observed distribution of deltas.

---

## 5. Domain Events

Domain events are immutable records of significant state transitions. They are the primary mechanism by which the four bounded contexts communicate.

### ScrapingJobCompleted

Emitted by the **Ingestion** context when a `ScrapingJob` transitions to `completed` or `partial` status.

```typescript
interface ScrapingJobCompleted {
  event_type: "ScrapingJobCompleted";
  job_id: string;
  portal_id: string;
  week_id: string;
  status: "completed" | "partial";
  images_scraped: number;
  error_count: number;
  completed_at: string; // ISO 8601
}
```

Consumed by: **Classification** context, to begin processing the newly scraped images for the given portal and week.

---

### ImageIngested

Emitted by the **Ingestion** context for each individual `RawImage` that is successfully stored.

```typescript
interface ImageIngested {
  event_type: "ImageIngested";
  image_id: string;
  portal_id: string;
  week_id: string;
  s3_path: string;
  content_hash: string;
  scraped_at: string; // ISO 8601
}
```

Consumed by: **Classification** context, to queue individual images for analysis. Enables streaming analysis in parallel with ongoing scraping.

---

### ImageAnalysisCompleted

Emitted by the **Classification** context when an `ImageAnalysisResult` is persisted for a given image.

```typescript
interface ImageAnalysisCompleted {
  event_type: "ImageAnalysisCompleted";
  result_id: string;
  image_id: string;
  portal_id: string;
  week_id: string;
  confidence_score: number;
  analyzed_at: string; // ISO 8601
}
```

Consumed by: **Trend Analysis** context, which tracks per-week/portal completion counts to determine when the full week's analysis is ready to aggregate.

---

### WeeklyAggregationCompleted

Emitted by the **Trend Analysis** context when all five aggregation steps for a given week are finished and `WeeklyTrendAggregate` records are committed.

```typescript
interface WeeklyAggregationCompleted {
  event_type: "WeeklyAggregationCompleted";
  week_id: string;
  portals_included: string[];   // Portal IDs covered in this aggregation run
  aggregate_records_written: number;
  completed_at: string;         // ISO 8601
}
```

Consumed by: **Querying** context (to invalidate or refresh caches), and by any downstream notification or reporting systems.

---

## 6. Controlled Vocabularies

### 6.1 Garment Taxonomy

The full valid values for `GarmentClassification` fields by (category, position, subcategory):

#### Hombre — Prenda superior / Prenda inferior — Ropa exterior

| Garment Types |
|---|
| Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Jeans, Joggers, Leggins, Overol, Pantalones, Polo, Shorts, Sudadera, Vestidos de baño |

#### Hombre — Prenda superior / Prenda inferior — Ropa interior

| Garment Types |
|---|
| Bermudas, Boxer, Buzo, Calcetines, Camisetas, Pantalones, Pijamas, Shorts, Top |

#### Hombre — Calzado

| Garment Types |
|---|
| Botas, Sandalias, Tenis, Zapatos |

#### Mujer — Prenda superior / Prenda inferior — Ropa exterior

| Garment Types |
|---|
| Bermudas, Bodys, Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Crop tops, Faldas, Jeans, Joggers, Leggins, Overol, Pantalones, Polo, Shorts, Sudadera, Top, Vestidos, Vestidos de baño |

#### Mujer — Prenda superior / Prenda inferior — Ropa interior

| Garment Types |
|---|
| Bodys, Boxer, Brassier, Buzo, Calcetines, Camisas, Camisetas, Conjunto, Crop tops, Leggins, Pantalones, Panties, Pijamas, Shorts, Top, Vestidos |

#### Mujer — Calzado

| Garment Types |
|---|
| Botas, Sandalias, Tenis, Zapatos |

#### Infantil — Prenda superior / Prenda inferior — Ropa exterior

| Garment Types |
|---|
| Bermudas, Bodys, Buzo, Camisas, Camisetas, Chaquetas, Conjunto, Crop tops, Faldas, Jeans, Joggers, Leggins, Overol, Pantalones, Pijamas, Polo, Shorts, Sudadera, Top, Vestidos, Vestidos de baño |

#### Infantil — Prenda superior / Prenda inferior — Ropa interior

| Garment Types |
|---|
| Bodys, Boxer, Brassier, Buzo, Calcetines, Camisetas, Conjunto, Overol, Panties, Pijamas, Shorts, Top, Vestidos |

#### Infantil — Calzado

| Garment Types |
|---|
| Botas, Sandalias, Tenis, Zapatos |

---

### 6.2 Predominant Color

```typescript
type PredominantColor =
  | "Negro"
  | "Blanco"
  | "Azul"
  | "Rojo"
  | "Verde"
  | "Beige"
  | "Rosa"
  | "Gris"
  | "Marrón"
  | "Amarillo"
  | "Naranja"
  | "Morado"
  | "Multicolor";
```

Exactly one value is assigned per image. `Multicolor` is used when no single color is clearly dominant over the others.

---

### 6.3 Pattern

```typescript
type Pattern =
  | "Liso"
  | "Rayas"
  | "Cuadros"
  | "Animal print"
  | "Floral"
  | "Geométrico"
  | "Tie-dye"
  | "Abstracto"
  | "Letras/logo"
  | "Camuflaje"
  | "Tropical";
```

Exactly one value is assigned per image.

---

### 6.4 Design Attribute Vocabularies

#### Silhouette (`attribute_type: "silhouette"`)

```typescript
type Silhouette =
  | "Oversized"
  | "Slim fit"
  | "Crop"
  | "Asimétrico"
  | "Peplum"
  | "Acampanado"
  | "Recto"
  | "Entallado";
```

#### Sleeves (`attribute_type: "sleeves"`)

```typescript
type Sleeves =
  | "Abullonadas"
  | "Manga larga"
  | "Manga corta"
  | "Sin mangas"
  | "Manga 3/4"
  | "Manga campana"
  | "Manga ranglan";
```

#### Neckline (`attribute_type: "neckline"`)

```typescript
type Neckline =
  | "Cuello V"
  | "Cuello redondo"
  | "Cuello alto"
  | "Off-shoulder"
  | "Halter"
  | "Escote cuadrado"
  | "Bardot"
  | "Strapless";
```

#### Details (`attribute_type: "details"`)

```typescript
type Details =
  | "Volantes"
  | "Plisado"
  | "Cut-out"
  | "Drapeado"
  | "Fruncido"
  | "Botones vista"
  | "Cremallera vista"
  | "Lazos"
  | "Hombreras"
  | "Flecos"
  | "Bordado"
  | "Encaje";
```

Multiple `details` values may appear in a single image's `design` array.

#### Length (`attribute_type: "length"`)

```typescript
type Length = "Mini" | "Midi" | "Maxi" | "Cropped";
```

#### Waist/Rise (`attribute_type: "waist_rise"`)

```typescript
type WaistRise =
  | "Tiro alto"
  | "Tiro bajo"
  | "Cintura elástica"
  | "Con cinturón";
```

---

## 7. Bounded Context Map

The following diagram shows how the four bounded contexts relate to each other and which domain objects cross context boundaries.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          INGESTION                                      │
│                                                                         │
│  Portal ──► ScrapingJob ──► RawImage ──► [S3 object store]             │
│                                                                         │
│  Publishes:  ScrapingJobCompleted                                       │
│              ImageIngested                                              │
└──────────────────────────────┬──────────────────────────────────────────┘
                               │ ImageIngested
                               │ (image_id, s3_path, week_id, portal_id)
                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        CLASSIFICATION                                   │
│                                                                         │
│  RawImage [ref] ──► GenAI Model ──► GarmentClassification               │
│                                  ──► TrendAttributes (DesignDetail[])   │
│                                  ──► ImageAnalysisResult                │
│                                                                         │
│  Consumes:   ImageIngested                                              │
│  Publishes:  ImageAnalysisCompleted                                     │
└──────────────────────────────┬──────────────────────────────────────────┘
                               │ ImageAnalysisCompleted
                               │ (result_id, week_id, portal_id, confidence_score)
                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        TREND ANALYSIS                                   │
│                                                                         │
│  ImageAnalysisResult [read] ──► Aggregation Engine                     │
│                                       │                                 │
│                              Step 1: Group by segment                   │
│                              Step 2: Calculate presence_pct             │
│                              Step 3: Normalize by portal                │
│                              Step 4: Compare rolling window             │
│                              Step 5: Assign TrendLabel                  │
│                                       │                                 │
│                                       ▼                                 │
│                              WeeklyTrendAggregate                       │
│                                                                         │
│  Consumes:   ImageAnalysisCompleted                                     │
│  Publishes:  WeeklyAggregationCompleted                                 │
└──────────────────────────────┬──────────────────────────────────────────┘
                               │ WeeklyAggregationCompleted
                               │ (week_id, aggregate_records_written)
                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                          QUERYING                                       │
│                                                                         │
│  WeeklyTrendAggregate [read-only] ──► Filter / Sort / Export           │
│                                  ──► Dashboards                         │
│                                  ──► Reports                            │
│                                  ──► API responses                      │
│                                                                         │
│  Consumes:   WeeklyAggregationCompleted (cache invalidation)            │
│  Publishes:  (none — read-only context)                                 │
└─────────────────────────────────────────────────────────────────────────┘

Cross-cutting:
  WeekId ─────────────────────── present in all four contexts
  Portal.id ──────────────────── FK in Ingestion, Classification, Trend Analysis, Querying
  Controlled vocabularies ─────── enforced at Classification write time;
                                   queried by dimension in Trend Analysis and Querying
```

### Context Integration Summary

| Upstream | Downstream | Integration Mechanism | Shared Concept |
|---|---|---|---|
| Ingestion | Classification | `ImageIngested` event | `image_id`, `s3_path`, `week_id`, `portal_id` |
| Ingestion | Trend Analysis | `ScrapingJobCompleted` event (indirect) | `week_id`, `portal_id` completeness signal |
| Classification | Trend Analysis | `ImageAnalysisCompleted` event | `result_id`, `week_id`, `portal_id`, `confidence_score` |
| Trend Analysis | Querying | `WeeklyAggregationCompleted` event + shared read store | `WeeklyTrendAggregate` parquet/table |

The Querying context treats `WeeklyTrendAggregate` as its canonical read model. It does not query `ImageAnalysisResult` directly; all trend-level queries operate on the pre-aggregated records, which correspond directly to the core Parquet schema defined in the SOW:

```
week | portal | category | position | subcategory | garment_type |
predominant_color | pattern | design[] | image_ref
```

The `WeeklyTrendAggregate` extends this schema with the analytics fields (`presence_pct`, `week_over_week_delta`, `trend_label`, `sample_size`) that enable direct consumption by BI tooling without further computation at query time.
