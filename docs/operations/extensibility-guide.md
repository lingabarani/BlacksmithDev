# Extensibility Guide — Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics  
**Client:** Blacksmith Research  
**AWS Region:** us-east-1  
**Document Version:** 1.0  
**Date:** July 9, 2026

---

## Table of Contents

1. [Overview](#1-overview)
2. [How to Add a New Portal](#2-how-to-add-a-new-portal)
3. [How to Modify the Garment Taxonomy](#3-how-to-modify-the-garment-taxonomy)
4. [How to Add or Modify Trend Parameters](#4-how-to-add-or-modify-trend-parameters)
5. [How to Extend the Conversational Agent](#5-how-to-extend-the-conversational-agent)
6. [Configuration Reference](#6-configuration-reference)
7. [CDK Deployment for Extensions](#7-cdk-deployment-for-extensions)

---

## 1. Overview

This guide describes how to extend the Blacksmith Fashion Trends Bridge pipeline without redesigning the core architecture. It is written for a developer who is familiar with AWS services but did not build the original system. Read the solution architecture document and domain models document before starting any extension work.

### What can be extended

The following dimensions of the system are designed to be changed through configuration or incremental code additions:

- **Portals** — New fashion sources can be added by writing a scraper module, registering the portal, and adding it to the orchestrator's run list. The processing pipeline picks up any new portal automatically because it is event-driven from S3.
- **Garment taxonomy** — New garment types and subcategories can be added by updating the controlled vocabulary and the Bedrock prompt. The `garment_type` column in the Parquet schema is a free string and does not require a schema migration for type-level additions.
- **Trend parameters** — New design sub-attributes can be appended to the existing `design` array. New top-level parameters (e.g., `fabric_type`) require a new nullable column added to the Parquet schema and Glue Catalog, but the schema evolution strategy is purely additive.
- **Conversational agent** — New question types can be supported by adding Action Group functions and updating the agent's system prompt. All changes can be tested against a staging alias before promotion to production.

### What cannot be changed without pipeline redesign

The following changes require full re-evaluation of the architecture, not just incremental extension:

- **Changing the S3 partition scheme.** The Hive-style `year=/week=/category=` partition keys are baked into Glue Catalog partition projection rules, all Athena query patterns, and the Action Group Lambda's SQL templates. Renaming or restructuring partitions requires a coordinated migration of all three.
- **Renaming or removing existing Parquet columns.** All downstream Athena queries, the aggregation Lambda, and the Bedrock Agent's system prompt reference specific column names by string. Removing or renaming a column breaks every query that references it. See the schema evolution rules in Section 4.
- **Replacing Bedrock Nova Pro 2 with a different model family.** The multimodal prompt format, the `image` content block structure, and the `schemaVersion: messages-v1` request envelope are specific to the Amazon Nova model API. Switching model families requires rewriting the prompt construction and response parsing code in the Lambda Processor.
- **Moving from ECS Fargate to Lambda for scraping.** The headless Playwright browser workloads require more than Lambda's execution limit allows. This is an architectural constraint, not a configuration one.

---

## 2. How to Add a New Portal

Adding a portal involves five areas: understanding the target site's structure, writing the scraper, configuring the ECS task, registering the portal, and updating the orchestrator. Complete these steps in order.

### Step 1 — Analyze the portal's HTML structure

Before writing any code, spend time mapping the portal's page structure. The scraper must solve three navigation problems: finding the category entry points, paginating through product grids, and extracting stable image URLs and position metadata.

Open the portal in a browser with DevTools and work through the following checklist:

**Category navigation**

- Identify the URL patterns for the three taxonomy categories: Hombre, Mujer, and Infantil. Portals typically expose these under paths like `/men/`, `/women/`, `/kids/` or query parameters like `?gender=male`. Map each category to its URL path and record it as the `scrape_paths` array for the portal registry entry.
- Determine whether category filtering is done through URL path, query parameter, or JavaScript state. URL-based filtering is straightforward for Playwright navigation; JavaScript state may require clicking UI elements.

**Product grid**

- Find the CSS selector that identifies individual product cards on a category listing page. Common patterns: `[data-testid="product-card"]`, `.product-item`, `article.product`.
- Confirm that the grid is paginated and identify the pagination mechanism: a "next page" button, infinite scroll triggered by scroll position, or a URL page parameter. Infinite scroll requires the scraper to scroll the page in a loop and wait for new items to load before each extraction pass.
- Determine the maximum number of products per page and estimate the total page count per category. This sets the expected image volume per portal per week.

**Image URLs**

- Locate the primary catalog image within a product card. Check whether the image `src` attribute is a relative path, an absolute CDN URL, or a lazy-loaded `data-src`. Playwright's `page.evaluate()` can extract both `src` and `data-src` from all matching elements in a single call.
- Verify that the extracted URL points to the full-resolution product image, not a thumbnail. Compare the URL patterns of the thumbnail and the product detail page's main image to find the appropriate resolution parameter if the CDN supports resizing via URL.
- Confirm that the image URL is stable over time — i.e., the same product image will have the same URL in future weeks. This is important for deduplication via SHA-256 `content_hash`.

**Position metadata**

- Determine whether the portal's URL structure encodes garment position. For example, `/women/dresses/` maps to `Prenda inferior`, `/men/t-shirts/` maps to `Prenda superior`. If position is not in the URL, check whether it appears in a product data attribute, breadcrumb element, or structured data (`application/ld+json` on the product page).
- If position is determinable, extract it alongside the image URL so the metadata sidecar can include `position`. If not, leave it null; the Bedrock prompt will classify it from the image.

**Authentication**

- Determine whether the portal requires a logged-in session to access catalog pages. If it does, create a dedicated scraper account for Blacksmith, store the credentials in Secrets Manager under the naming convention `blacksmith/portals/{portal-id}/credentials`, and add session setup logic (login form submission or cookie injection) to the scraper's initialization.

---

### Step 2 — Create the scraper module

The scraper is a Python module that runs inside the shared `blacksmith-scraper` container image. It reads its portal identity and configuration from environment variables and writes output to S3.

**Interface contract**

Every scraper module must implement the following interface so it can be launched by the shared container entrypoint without modification:

```python
def run(portal_id: str, week_id: str, s3_bucket: str, s3_prefix: str, categories: list[str]) -> dict:
    """
    Scrape the portal and write images + metadata sidecars to S3.

    Parameters
    ----------
    portal_id   : The stable portal slug, e.g. "newportal"
    week_id     : ISO week string, e.g. "2026-W29"
    s3_bucket   : Destination S3 bucket name
    s3_prefix   : S3 key prefix for this run, e.g. "raw/2026-W29/newportal/"
    categories  : List of taxonomy category strings, e.g. ["Hombre", "Mujer", "Infantil"]

    Returns
    -------
    dict  { "images_scraped": int, "errors": list[dict] }
    """
```

**Navigating categories**

Iterate over the `categories` parameter. For each category, look up the corresponding `scrape_paths` entry from the portal registry (injected at runtime as an additional environment variable `SCRAPE_PATHS`, JSON-encoded) and navigate to each path in sequence.

Use Playwright's `expect(page.locator(product_selector)).to_have_count()` with a generous timeout after each navigation to confirm the product grid has loaded before starting extraction. Set a reasonable page-level timeout (90 seconds) to handle slow-loading portals.

**Extracting images and metadata**

For each product card on each page:

1. Extract the image URL (resolving `data-src` to `src` if applicable).
2. Derive a stable `image_id` using the format `{portal_id}_{week_id}_{category_slug}_{uuid4_short}`.
3. Download the image bytes. Compute the SHA-256 hash. If a record with the same `content_hash` already exists in S3 for this week (checked via a lightweight DynamoDB deduplication table or an S3 HEAD request), skip the write and move on.
4. Write the image bytes to `s3://{s3_bucket}/{s3_prefix}{image_id}.jpg`.
5. Write the metadata JSON sidecar to `s3://{s3_bucket}/{s3_prefix}{image_id}.json`.

**Metadata sidecar format**

The sidecar must conform to the schema from the API references document:

```json
{
  "image_id":     "{portal_id}_{week_id}_{category}_{uuid}",
  "portal_id":    "{portal_id}",
  "week_id":      "{week_id}",
  "source_url":   "https://...",
  "s3_path":      "s3://{s3_bucket}/{s3_prefix}{image_id}.jpg",
  "category":     "Mujer",
  "position":     "Prenda superior",
  "scraped_at":   "2026-07-09T07:14:32Z",
  "content_hash": "sha256:..."
}
```

Set `position` to `null` if the portal's URL structure does not encode it.

**Rate limiting and politeness**

Add a configurable per-request delay between image downloads (default: 1.5 seconds). Store this as an environment variable `SCRAPE_DELAY_SECONDS` in the task definition so it can be tuned per portal without code changes. Some portals (e.g., editorial sites with low traffic) need longer delays; high-volume ecommerce portals can typically tolerate shorter delays.

Respect `robots.txt` during development. The scraper should not be modified to bypass explicit `Disallow` rules.

**Error handling**

Catch per-URL exceptions (network timeouts, HTTP 4xx/5xx, image decode failures) and append them to the `errors` list in the return value. Do not let a single failed product abort the entire category. Log each error to CloudWatch with the portal_id, week_id, category, and failed URL.

---

### Step 3 — Configure the ECS task definition

All scrapers share a single ECS task definition named `blacksmith-scraper-task`. You do not create a new task definition per portal. Instead, the Lambda Orchestrator passes per-portal parameters as container environment variable overrides when it calls `RunTask`.

The task definition already includes the following environment variable slots: `PORTAL_ID`, `WEEK_ID`, `S3_BUCKET`, `S3_PREFIX`, and `CATEGORIES`. You may need to add a `SCRAPE_PATHS` variable if your scraper uses path-based category routing that differs from the default.

**Adding a new environment variable slot to the task definition**

If the new portal requires a new variable not already defined in the task definition:

1. Open `IngestionStack` in the CDK source (TypeScript) and locate the Fargate task definition construct for `blacksmith-scraper-task`.
2. Add the new environment variable name with a placeholder value under the container definition's `environment` map. The actual value will be provided as an override at `RunTask` time; do not hardcode a portal-specific value here.
3. Run `cdk deploy IngestionStack` to create a new task definition revision and register it. CDK will update the task definition ARN automatically.
4. Note that CDK manages the task definition revision — do not create revisions manually in the ECS console, as CDK will overwrite them on the next deploy.

**CPU and memory**

The default task definition allocates 1 vCPU and 2 GB memory. If the new portal loads unusually heavy pages (many high-resolution images per product card, heavy JavaScript rendering), you may need to increase these values. Create a separate task definition revision with increased resources and register it under a portal-specific task definition name only if the performance profile genuinely differs. For most portals, the default allocation is sufficient.

**Network configuration**

Fargate tasks run in the private VPC subnets already defined in the cluster's default network configuration. The NAT Gateway provides outbound internet access. No additional network configuration is needed for a new portal unless it requires a static egress IP for allowlisting, in which case an Elastic IP on the NAT Gateway must be used and registered with the portal.

---

### Step 4 — Register the portal in the portal registry

The portal registry is the authoritative list of active portals. It is stored as an AWS SSM Parameter Store parameter at the path `/blacksmith/config/portal-registry` as a JSON string.

The parameter's value is a JSON array of portal objects conforming to the `Portal` interface from the domain models document:

```json
[
  {
    "id": "newportal",
    "name": "New Portal",
    "type": "ecommerce",
    "base_url": "https://www.newportal.com",
    "scrape_paths": {
      "Hombre": ["/men/", "/men/accessories/"],
      "Mujer":  ["/women/", "/women/accessories/"],
      "Infantil": ["/kids/"]
    },
    "active": true
  }
]
```

To update the registry:

```bash
# Read the current value
aws ssm get-parameter \
  --name "/blacksmith/config/portal-registry" \
  --with-decryption \
  --query "Parameter.Value" \
  --output text > /tmp/portal-registry.json

# Edit /tmp/portal-registry.json to add the new portal entry

# Write the updated value back
aws ssm put-parameter \
  --name "/blacksmith/config/portal-registry" \
  --type "SecureString" \
  --overwrite \
  --value "$(cat /tmp/portal-registry.json)"
```

Use `"active": false` during development to prevent the portal from being included in the live weekly run until testing is complete.

If the portal requires authentication, create its credentials secret before setting `"active": true`:

```bash
aws secretsmanager create-secret \
  --name "blacksmith/portals/newportal/credentials" \
  --secret-string '{"username": "scraper@example.com", "password": "..."}'
```

---

### Step 5 — Update the Lambda Orchestrator

The Lambda Orchestrator reads the portal registry from SSM and calls `ecs.run_task()` for each active portal. Once you have set `"active": true` in the registry, the orchestrator will include the new portal automatically on the next weekly run.

However, if the new portal requires non-standard environment variable overrides (e.g., a custom `SCRAPE_PATHS` variable or a different task definition revision), you must update the orchestrator's override construction logic.

Locate the section of the orchestrator Lambda that builds the `containerOverrides` block. It will look similar to:

```python
def build_overrides(portal: dict, week_id: str, s3_bucket: str) -> dict:
    env = [
        {"name": "PORTAL_ID",   "value": portal["id"]},
        {"name": "WEEK_ID",     "value": week_id},
        {"name": "S3_BUCKET",   "value": s3_bucket},
        {"name": "S3_PREFIX",   "value": f"raw/{week_id}/{portal['id']}/"},
        {"name": "CATEGORIES",  "value": json.dumps(["Hombre", "Mujer", "Infantil"])},
    ]
    return {"containerOverrides": [{"name": "scraper", "environment": env}]}
```

If your new portal needs `SCRAPE_PATHS`, add it here:

```python
env.append({
    "name": "SCRAPE_PATHS",
    "value": json.dumps(portal.get("scrape_paths", {}))
})
```

Deploy the updated orchestrator Lambda by uploading the new code package or pushing a new container image and updating the Lambda function configuration. There is no EventBridge rule change needed.

---

### Step 6 — Test in isolation before enabling live runs

Do not set `"active": true` in the portal registry until the scraper passes all of the following tests.

**Run the scraper in isolation**

Trigger the scraper for a single portal by invoking the Lambda Orchestrator manually with a test payload, or by running the scraper container locally with the same environment variables the task definition would pass:

```bash
docker run --rm \
  -e PORTAL_ID=newportal \
  -e WEEK_ID=2026-W29 \
  -e S3_BUCKET=blacksmith-raw-images-dev \
  -e S3_PREFIX=raw/2026-W29/newportal/ \
  -e CATEGORIES='["Hombre","Mujer","Infantil"]' \
  -e AWS_DEFAULT_REGION=us-east-1 \
  blacksmith-scraper:latest
```

Use a development S3 bucket (`blacksmith-raw-images-dev`) for this test so you do not pollute the production dataset.

**Verify S3 output**

After the scraper exits, check that both image files and metadata sidecars are present and correctly structured:

```bash
# List all files written by the test run
aws s3 ls s3://blacksmith-raw-images-dev/raw/2026-W29/newportal/ --recursive

# Download and inspect a metadata sidecar
aws s3 cp s3://blacksmith-raw-images-dev/raw/2026-W29/newportal/<image_id>.json - | python3 -m json.tool
```

Confirm: the JSON is valid, all required fields are present, `category` is one of `Hombre/Mujer/Infantil`, and `s3_path` points to a file that actually exists.

**Trigger the processing pipeline on test output**

Manually start a Step Functions execution for one of the test images to confirm the full downstream pipeline works with images from the new portal:

```bash
aws stepfunctions start-execution \
  --state-machine-arn arn:aws:states:us-east-1:<account>:stateMachine:blacksmith-image-processor \
  --input '{
    "execution_id":  "newportal_2026-W29_mujer_test001",
    "s3_bucket":     "blacksmith-raw-images-dev",
    "image_key":     "raw/2026-W29/newportal/<image_id>.jpg",
    "metadata":      { ... }
  }'
```

Confirm that the execution succeeds and that a Parquet record is written to the processed bucket with `portal = "newportal"` and a valid `confidence_score`.

**Query the test record in Athena**

Run a quick Athena query to confirm the record is queryable:

```sql
SELECT portal, category, garment_type, predominant_color, confidence_score
FROM blacksmith_trends.trend_parameters
WHERE portal = 'newportal'
  AND week  = '2026-W29'
LIMIT 10;
```

---

### Validation checklist before going live

Before setting `"active": true` in the portal registry, confirm each of the following:

- [ ] Scraper exits with code 0 and returns zero errors for all three categories.
- [ ] At least 50 images and metadata sidecars per category are present in the test S3 prefix.
- [ ] Every metadata sidecar passes JSON schema validation (all required fields present, correct types).
- [ ] No metadata sidecar has `category` set to a value outside `Hombre`, `Mujer`, `Infantil`.
- [ ] SHA-256 `content_hash` values are present and correctly computed (spot-check three manually).
- [ ] A Step Functions execution for a sample image from each category succeeds end-to-end.
- [ ] Confidence scores from Bedrock are above 0.5 for at least 80% of processed images (low scores suggest the portal's images are unsuitable — heavily watermarked, composite images, etc.).
- [ ] Parquet records for the new portal are queryable via Athena.
- [ ] No rate-limit or CAPTCHA responses are appearing in CloudWatch logs for the scraper task.
- [ ] Portal credentials (if applicable) are stored in Secrets Manager and the scraper reads them successfully at runtime.

---

## 3. How to Modify the Garment Taxonomy

The garment taxonomy is a four-level hierarchy: Categoría (Hombre/Mujer/Infantil), Posición (Prenda superior/Prenda inferior/Calzado), Subcategoría (Ropa exterior/Ropa interior), and Tipo de prenda (specific garment names). The taxonomy governs both the Bedrock prompt's classification instructions and the aggregation pipeline's grouping logic.

The single source of truth for the taxonomy is `docs/data-model/garment-taxonomy.md`. Any change to the taxonomy must begin with an edit to that document, followed by propagation to the Bedrock prompt and, where applicable, the aggregation logic.

### Adding a new garment type (Tipo de prenda)

Adding a new `Tipo de prenda` to an existing (Categoría, Posición, Subcategoría) combination is the lowest-risk taxonomy change. The `garment_type` column in the Parquet schema is a free-form string, so no Glue Catalog or Athena schema change is needed.

**Step 1 — Verify the type does not already exist under a synonym.** Search `garment-taxonomy.md` for the concept you want to add. Check that no existing type represents the same garment under a different Spanish name (e.g., "Chaleco" vs. "Vest" vs. "Gilet").

**Step 2 — Add the type to the taxonomy document.** Open `docs/data-model/garment-taxonomy.md` and add the new value to the correct table row. Then increment the taxonomy minor version (e.g., 1.0 → 1.1) and add a row to the version history table.

**Step 3 — Update the Bedrock prompt.** The Lambda Processor constructs the multimodal prompt at runtime from a prompt template. Locate the prompt template — it is either embedded in the Lambda Processor source code or stored as an SSM Parameter under `/blacksmith/config/bedrock-prompt` (see the Configuration Reference in Section 6 for which approach is live in your deployment).

The prompt contains an inline list of valid `garment_type` values. Add the new type to that list in the appropriate (Categoría, Posición, Subcategoría) section. Increment the prompt version (see the prompt versioning note at the end of this section).

**Step 4 — Deploy the updated prompt.** If the prompt is embedded in the Lambda source, deploy a new Lambda function version. If it is stored in SSM, update the SSM parameter value.

No backfill is needed. Historical records that were classified before this type was added will not retroactively match the new type; they will retain whatever value Bedrock originally assigned. If retrospective reclassification is required, use the backfill procedure described in Section 4.

---

### Adding a new subcategory

Adding a new `Subcategoría` is a medium-impact change because the aggregation pipeline treats subcategory as a filter dimension, and all Athena queries that group by subcategory will start returning the new value as a separate bucket.

Follow the same steps as adding a garment type, but also:

- Review all Athena queries in the Action Group Lambda's SQL templates and confirm that the new subcategory value will be handled correctly (not excluded by a hard-coded `WHERE subcategory IN (...)` filter).
- Review the Bedrock Agent's system prompt (see Section 5) and add a description of the new subcategory so the agent can formulate correct queries when users reference it in natural language.
- Update the valid-combinations matrix in `garment-taxonomy.md` to document which Categoría and Posición combinations the new subcategory applies to.

Increment the taxonomy minor version.

---

### Adding a new category (a fourth demographic)

Adding a fourth `Categoría` (e.g., a "Sport" category or an "Embarazada" category) is the most disruptive taxonomy change and must be treated as a minor version increment (1.x → 2.0).

**What changes:**

1. **Taxonomy document** — Add the new category with its complete set of Posición, Subcategoría, and Tipo de prenda combinations. Define the valid-combinations matrix entries.
2. **Bedrock prompt** — Add the new category name to the `category` field enum in the prompt. Add the complete type list for the new category.
3. **Aggregation Lambda** — The aggregation logic that computes `WeeklyTrendAggregate` iterates over known categories. If the categories are hardcoded (e.g., `for category in ["Hombre", "Mujer", "Infantil"]:`), add the new value to that list. If they are dynamically read from the taxonomy config, no code change is needed.
4. **Bedrock Agent system prompt** — Add a description of the new category to the agent's instruction prompt so it can correctly interpret user questions about it.
5. **Scraper `CATEGORIES` variable** — The Lambda Orchestrator passes `CATEGORIES` as a JSON array. If the new category should be scraped, update the orchestrator to include it in the override. This may require per-portal scrape path mappings if portals do not have a direct URL equivalent for the new category.

Increment the taxonomy major version. All new records classified under the new category will carry the new taxonomy version; historical records retain their original version number.

---

### Deprecating a garment type

Deprecation means the type will no longer be assigned to new images but historical data retains the original value.

**Step 1 — Mark as inactive in the taxonomy document.** Add `(deprecated)` as a suffix to the garment type name in the table, or move it to a "Deprecated types" section at the bottom of the taxonomy file. Add a deprecation note in the version history.

**Step 2 — Remove the type from the Bedrock prompt.** Delete the value from the valid-values list in the prompt so the model will no longer assign it to new images.

**Step 3 — Decide on query handling.** Decide whether Athena queries and aggregations should continue to surface the deprecated type in results or exclude it. If excluding, add a filter in the relevant Athena SQL templates. Historical Parquet records are never modified.

Increment the taxonomy minor version.

---

### Prompt versioning

The Bedrock prompt version is tracked to enable reproducibility auditing. Each classified `ImageAnalysisResult` record includes a `model_id` field that is written to the Parquet `processed_at`-adjacent columns. When you update the taxonomy in the prompt, you must also:

1. Increment the `PROMPT_VERSION` constant in the Lambda Processor source code (e.g., `v1.0` → `v1.1`). This value is written to the Parquet record's metadata.
2. Note the prompt version in the taxonomy document's version history row so that future engineers can cross-reference which taxonomy was active for any given week's data.
3. Deploy the Lambda Processor with the updated prompt and version constant before the next weekly run.

If you need to maintain two prompt versions simultaneously (e.g., running A/B tests or migrating gradually), create two Lambda aliases pointing to different function versions, and update the Step Functions state machine to call the correct alias. This is an advanced pattern; for routine taxonomy updates, a single-version sequential rollout is sufficient.

---

## 4. How to Add or Modify Trend Parameters

Trend parameters are the visual attributes extracted by Bedrock from each garment image. The current parameters are `predominant_color` (single-value), `pattern` (single-value), and `design` (multi-value array of sub-attributes including silhouette, sleeves, neckline, details, length, waist_rise).

### Adding a new design sub-attribute

A design sub-attribute is a new entry in the `DesignAttributeType` enum — a new value alongside `silhouette`, `sleeves`, `neckline`, `details`, `length`, `waist_rise`. For example, adding `collar_type`.

Because `design` is stored as `LIST<STRING>` in Parquet, a new sub-attribute is a new possible value in that list, not a new column. The Parquet schema does not change; the Glue Catalog table definition does not change. Only the prompt and the aggregation logic need updating.

**Step 1 — Update the Bedrock prompt.** In the Lambda Processor's prompt template, add the new attribute type to the `design` field's instruction. List the controlled vocabulary values for the new attribute type. For example:

```
"design": array of design attributes. Include applicable values from:
  silhouette (Oversized, Slim fit, Crop, Asimétrico, Peplum, Acampanado, Recto, Entallado)
  sleeves    (Abullonadas, Manga larga, Manga corta, Sin mangas, Manga 3/4, Manga campana, Manga ranglan)
  neckline   (Cuello V, Cuello redondo, Cuello alto, Off-shoulder, Halter, Escote cuadrado, Bardot, Strapless)
  details    (Volantes, Plisado, Cut-out, Drapeado, Fruncido, Botones vista, Cremallera vista, Lazos,
              Hombreras, Flecos, Bordado, Encaje)
  length     (Mini, Midi, Maxi, Cropped)
  waist_rise (Tiro alto, Tiro bajo, Cintura elástica, Con cinturón)
  collar_type (Cuello mao, Cuello solapa, Cuello tortuga, Sin cuello)   ← new
```

**Step 2 — Update the domain models document.** Add the new `DesignAttributeType` value and its vocabulary to `docs/data-model/domain-models.md` under Section 2.6.

**Step 3 — Update the aggregation Lambda.** The aggregation Lambda groups results by `attribute_type`. If it has a hardcoded list of known attribute types (e.g., for building the `WeeklyTrendAggregate` records), add the new type to that list. If it reads the list dynamically from a config source, update the config source.

**Step 4 — Update the Bedrock Agent system prompt.** The agent uses its system prompt to understand what values are valid for each attribute type. Add the new attribute type and its values to the system prompt so the agent can correctly parse user questions referencing it and generate valid Athena queries.

**Step 5 — Deploy in sequence.** Deploy the Lambda Processor first (so new images are classified with the new attribute). Deploy the aggregation Lambda second. Deploy the updated agent system prompt last (after the first week's data with the new attribute is available).

Increment the prompt version as described in Section 3.

---

### Adding a new top-level parameter

A new top-level parameter (e.g., `fabric_type`) is a new column in the Parquet schema — distinct from appending to the existing `design` array. This requires a schema evolution step.

**Step 1 — Update the Bedrock prompt.** Add the new field to the structured JSON output template in the prompt. Define the controlled vocabulary. Increment the prompt version.

**Step 2 — Update the Lambda Processor's Parquet write logic.** Add the new field to the pyarrow schema definition and the row construction code. Set the column as nullable (not required) so that historical records, which will not have this field, can coexist with new records without error.

```python
# In the pyarrow schema definition, add:
pa.field("fabric_type", pa.string(), nullable=True)

# In the row construction, add:
"fabric_type": extraction_result.get("fabric_type", None)
```

**Step 3 — Evolve the Glue Catalog table schema.** The Glue Catalog table schema is defined in the CDK `StorageStack` using the Glue Table construct. Add the new column there:

1. Open `StorageStack` in the CDK source (TypeScript) and locate the `CfnTable` or `glue.Table` construct for `trend_parameters`.
2. Add the new column to the `columns` array, marking it as nullable (no `NOT NULL` constraint), for example: `{ name: 'fabric_type', type: glue.Schema.STRING }`.
3. Run `cdk deploy StorageStack` to apply the change. CDK updates the Glue table definition in place; this does not require recreating the table or migrating any existing data.

This approach is additive and does not modify existing Parquet files. Athena will return `NULL` for `fabric_type` when reading pre-existing files that do not have that field.

Do not add the column manually via `aws glue update-table` or an Athena `ALTER TABLE` DDL statement — CDK will overwrite any out-of-band schema changes on the next deploy.

**Step 4 — Update the aggregation Lambda.** Add the new parameter as an aggregation dimension. The aggregation step that computes `WeeklyTrendAggregate` needs to know which columns are trend parameters to aggregate over. Add `fabric_type` to that list.

**Step 5 — Update the Bedrock Agent system prompt.** Describe the new parameter so the agent can route questions about it to the correct Athena column.

---

### Schema evolution rules

These rules are non-negotiable. Violating them breaks existing queries and the Bedrock Agent.

| Rule | Rationale |
|---|---|
| Only add new columns; never remove or rename existing columns. | Every Athena query, the Action Group Lambda's SQL templates, and the agent's system prompt reference columns by name. |
| New columns must be nullable. | All existing Parquet files will be read with `NULL` for any column that did not exist when they were written. Making a new column NOT NULL would cause Athena to error on historical partitions. |
| Never change a column's data type. | Athena schema-on-read will fail or silently miscast values if a column's type changes. |
| Partition columns (`week`, `category`) are immutable. | Changing partition key names or formats requires recreating the Glue table and potentially re-partitioning all existing data. |

---

### How to backfill historical data for a new parameter

After adding a new parameter to the prompt and schema, historical records in the processed bucket will have `NULL` for the new column. If backfill is required:

1. Write a standalone backfill script that iterates over the raw images S3 prefix for the target week range, re-invokes the Lambda Processor's Bedrock call for each image with the updated prompt, and overwrites only the new column's value in the existing Parquet record (or writes a new supplementary Parquet file with the image_id as a join key).
2. The simplest approach is to re-run the Step Functions state machine for the target week's S3 keys. This rewrites the full Parquet record with all fields populated. Use the Step Functions console to start a batch of executions, or write a script that calls `StartExecution` for each image key in the target prefix.
3. After backfill, run an Athena query to confirm the new column is populated for the target weeks:

```sql
SELECT week, COUNT(*) AS total, COUNT(fabric_type) AS with_fabric_type
FROM blacksmith_fashion_trends.trend_parameters
WHERE week BETWEEN '2026-W01' AND '2026-W28'
GROUP BY week
ORDER BY week;
```

Backfill is Bedrock-cost-intensive. Estimate token usage before starting: approximately 300 input tokens + 100 output tokens per image. At the rate of 5,000 images/week, a 12-week backfill costs roughly 48,000 Bedrock invocations.

---

## 5. How to Extend the Conversational Agent

The Bedrock Agent exposes a conversational interface over the trend data through an Action Group named `TrendQueryActionGroup`. The Action Group is backed by a Lambda function (`trend-query-action-lambda`) that executes Athena queries and returns results.

### Adding a new Action Group function

A new Action Group function adds a new type of question the agent can answer — for example, `getGarmentTypeBreakdown()` to retrieve the distribution of garment types within a segment.

**Step 1 — Define the function in Bedrock Agent console.**

Open the AWS Bedrock console and navigate to your agent. Select the `TrendQueryActionGroup` action group. Under "Action group function details," add a new function:

- **Function name:** `getGarmentTypeBreakdown` (use camelCase, no spaces)
- **Description:** A clear sentence describing what the function returns and when the agent should invoke it. The agent uses this description to decide which function to call, so it must accurately reflect the query intent. For example: "Returns the distribution of garment types (tipo de prenda) within a segment, ranked by image count. Use this when the user asks which garment types are most common or asks for a breakdown by clothing type."
- **Parameters:** Define each input parameter with a name, type, description, and whether it is required. Mark optional parameters explicitly as not required so the agent can invoke the function without them when the user does not specify a filter.

Example parameter definitions for `getGarmentTypeBreakdown`:

| Parameter | Type | Required | Description |
|---|---|---|---|
| `category` | string | No | Taxonomy category filter: Hombre, Mujer, or Infantil |
| `position` | string | No | Taxonomy position filter: Prenda superior, Prenda inferior, or Calzado |
| `week_id` | string | No | ISO week to query. Defaults to the latest available week. |
| `portal` | string | No | Restrict results to a single portal. |

Save the function definition. Bedrock will automatically add it to the action group's function schema.

**Step 2 — Implement the Lambda handler branch.**

The `trend-query-action-lambda` dispatches to per-function logic based on the `function` field in the event payload. Add a new branch to the dispatch logic:

```python
def handler(event: dict, context) -> dict:
    function_name = event["function"]
    params = {p["name"]: p["value"] for p in event.get("parameters", [])}

    if function_name == "queryCurrentTrends":
        result = query_current_trends(params)
    elif function_name == "queryTrendHistory":
        result = query_trend_history(params)
    elif function_name == "comparePortals":
        result = compare_portals(params)
    elif function_name == "getEmergingTrends":
        result = get_emerging_trends(params)
    elif function_name == "getGarmentTypeBreakdown":        # new
        result = get_garment_type_breakdown(params)         # new
    else:
        return build_error_response(event, "INVALID_PARAMS", f"Unknown function: {function_name}")

    return build_success_response(event, result)
```

**Step 3 — Write the Athena query.**

Implement `get_garment_type_breakdown(params)` to construct and execute the appropriate Athena SQL. Always use parameterized WHERE clauses derived from the input params rather than string interpolation:

```python
def get_garment_type_breakdown(params: dict) -> dict:
    filters = []
    if params.get("category"):
        filters.append(f"category = '{params['category']}'")
    if params.get("position"):
        filters.append(f"position = '{params['position']}'")
    if params.get("portal"):
        filters.append(f"portal = '{params['portal']}'")

    week_filter = params.get("week_id") or get_latest_week()
    filters.append(f"week = '{week_filter}'")

    where_clause = " AND ".join(filters)

    sql = f"""
        SELECT garment_type, COUNT(*) AS image_count,
               ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS presence_pct
        FROM blacksmith_fashion_trends.trend_parameters
        WHERE {where_clause}
          AND confidence_score >= 0.5
          AND garment_type IS NOT NULL
        GROUP BY garment_type
        ORDER BY image_count DESC
        LIMIT 20
    """

    rows = run_athena_query(sql)
    return {
        "week_id": week_filter,
        "filters": {k: params.get(k) for k in ["category", "position", "portal"]},
        "results": rows
    }
```

**Step 4 — Test with sample invocations.**

Before enabling the new function in the production agent alias, test it by invoking the Lambda directly with a synthetic Bedrock Agent event:

```bash
aws lambda invoke \
  --function-name trend-query-action-lambda \
  --payload '{
    "messageVersion": "1.0",
    "agent": {"name": "blacksmith-fashion-agent", "id": "ABCDEFGHIJ", "alias": "TSTALIASID", "version": "1"},
    "sessionId": "test-session-001",
    "actionGroup": "TrendQueryActionGroup",
    "function": "getGarmentTypeBreakdown",
    "parameters": [
      {"name": "category", "type": "string", "value": "Mujer"},
      {"name": "week_id",  "type": "string", "value": "2026-W28"}
    ],
    "inputText": "What are the most common garment types for women this week?"
  }' \
  /tmp/response.json && cat /tmp/response.json
```

Confirm the response contains a valid `functionResponse.responseBody.TEXT.body` with the expected result shape.

---

### Expanding supported query types

If the new function covers a new question intent that the agent needs to recognize — rather than an extension of an existing intent — you must also update the agent's instruction (system) prompt.

The agent instruction prompt tells the model what data it has access to, what functions are available, and gives examples of how natural language questions map to function invocations. Open the Bedrock Agent console, navigate to your agent, and edit the agent instructions.

Add a section that describes:
- The new question pattern in plain language (e.g., "When a user asks which clothing types are most common, or asks for a garment type breakdown, use the `getGarmentTypeBreakdown` function.")
- Any parameter-inference rules the agent should follow (e.g., "If the user mentions a demographic like 'women' or 'niñas', map it to category='Mujer' or 'Infantil' respectively.")
- A one or two example question/function-invocation pair to guide the model's behavior.

After editing the instruction, you must prepare a new agent version and alias before the change takes effect in production.

---

### How to test agent changes without affecting production

The Bedrock Agent uses a versioning model with aliases. The production alias (`prod`) points to a specific agent version. You test changes against the built-in test alias (`TSTALIASID`) or a dedicated staging alias.

**Testing workflow:**

1. Make your changes to the agent (new function definition, updated instruction prompt, or both) in the Bedrock console. These changes exist in the agent's `DRAFT` version.
2. Test thoroughly using the Bedrock console's built-in test chat panel, which invokes the `DRAFT` version via the `TSTALIASID` alias. Confirm that the agent routes questions correctly to the new function and produces coherent answers.
3. When satisfied, create a new agent version by clicking **Prepare** (or calling `bedrock-agent:PrepareAgent` via the CLI). This snapshots the current `DRAFT` into a numbered immutable version (e.g., version 3).
4. Update the staging alias (`staging`) to point to the new version:

```bash
aws bedrock-agent update-agent-alias \
  --agent-id ABCDEFGHIJ \
  --agent-alias-id <staging-alias-id> \
  --agent-alias-name staging \
  --routing-configuration '[{"agentVersion": "3"}]'
```

5. Run an integration test suite against the staging alias using a dedicated `sessionId` prefix (e.g., `staging-test-*`) to confirm end-to-end behavior including Athena queries and result formatting.
6. Promote to production by updating the `prod` alias to point to the new version:

```bash
aws bedrock-agent update-agent-alias \
  --agent-id ABCDEFGHIJ \
  --agent-alias-id <prod-alias-id> \
  --agent-alias-name prod \
  --routing-configuration '[{"agentVersion": "3"}]'
```

Production traffic switches instantly. If issues appear, roll back by pointing the `prod` alias back to the previous version number — no redeployment required.

The previous agent version remains available indefinitely until explicitly deleted. Do not delete old versions until the new version has been stable in production for at least two weekly pipeline cycles.

---

## 6. Configuration Reference

The following table lists every configurable parameter in the system. "Where stored" is the authoritative location — always read and write via that location, not by hardcoding values in Lambda source or task definitions.

| Parameter | Current Value | Where Stored | How to Change |
|---|---|---|---|
| **Portal list** | asos, revolve, zara, hm, hypebeast, vogue, mango, shein | SSM Parameter Store: `/blacksmith/config/portal-registry` (SecureString, JSON array) | `aws ssm put-parameter --name "/blacksmith/config/portal-registry" --overwrite --value "..."` |
| **Taxonomy file location** | `docs/data-model/garment-taxonomy.md` in the code repository | Git repository (source of truth); deployed as read-only at Lambda startup via Lambda Layer or S3 asset | Update the markdown file, increment taxonomy version, redeploy Lambda Layer |
| **Taxonomy version** | 1.0 | Embedded in the taxonomy markdown document and as a constant `TAXONOMY_VERSION` in the Lambda Processor source | Increment in both locations simultaneously; deploy Lambda Processor |
| **Bedrock prompt** | Multimodal classification prompt v1.0 | SSM Parameter Store: `/blacksmith/config/bedrock-prompt` (SecureString) | `aws ssm put-parameter --name "/blacksmith/config/bedrock-prompt" --overwrite --value "..."` — increment `PROMPT_VERSION` in Lambda Processor simultaneously |
| **Prompt version** | v1.0 | `PROMPT_VERSION` constant in Lambda Processor source code | Update the constant and deploy a new Lambda function version |
| **Bedrock model ID** | `amazon.nova-pro-v2:0` | Lambda Processor environment variable: `BEDROCK_MODEL_ID` — set as a CDK stack prop / CDK context value in the relevant stack | Update in CDK stack props or CDK context, then run `cdk deploy <StackName>`; requires prompt format validation if switching model families |
| **Bedrock temperature** | 0.0 | Lambda Processor environment variable: `BEDROCK_TEMPERATURE` — set via CDK stack props | Update in CDK stack props or CDK context, then run `cdk deploy <StackName>` |
| **Bedrock max tokens** | 512 | Lambda Processor environment variable: `BEDROCK_MAX_TOKENS` — set via CDK stack props | Update in CDK stack props or CDK context, then run `cdk deploy <StackName>` |
| **Confidence threshold** | 0.5 | Lambda Processor environment variable: `CONFIDENCE_THRESHOLD` — set via CDK stack props | Update in CDK stack props or CDK context, then run `cdk deploy <StackName>`; affects which records are written vs. routed to the review queue |
| **Step Functions MaxConcurrency** | 20 | Step Functions state machine definition (Map state property) | Edit the Map state's `maxConcurrency` in the CDK stack definition, then run `cdk deploy <StackName>` |
| **Scraping delay** | 1.5 seconds | ECS task definition environment variable: `SCRAPE_DELAY_SECONDS` — set via CDK `IngestionStack` | Update in CDK `IngestionStack` props, then run `cdk deploy IngestionStack`; CDK creates a new task definition revision automatically |
| **S3 raw images bucket** | `blacksmith-raw-images` | Lambda Orchestrator environment variable: `RAW_IMAGES_BUCKET` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>`; ensure IAM roles and S3 event notifications are updated consistently |
| **S3 processed bucket** | `blacksmith-processed` | Lambda Processor environment variable: `PROCESSED_BUCKET` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>`; ensure Glue Crawler and Athena workgroup result locations are updated consistently |
| **S3 Athena results location** | `s3://blacksmith-athena-results/queries/` | Athena workgroup configuration and Action Group Lambda environment variable: `ATHENA_RESULTS_BUCKET` — both set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` to update both the Athena workgroup and the Lambda environment variable together |
| **Athena workgroup** | `blacksmith-trends` | Action Group Lambda environment variable: `ATHENA_WORKGROUP` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` |
| **Athena database** | `blacksmith_fashion_trends` | Action Group Lambda environment variable: `ATHENA_DATABASE` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` |
| **Athena max concurrency** | 5 | Action Group Lambda environment variable: `ATHENA_MAX_CONCURRENCY` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` |
| **Athena query timeout** | 30 seconds | Action Group Lambda source code constant `MAX_POLLS` (30 polls × 1 s interval) | Update in source code and redeploy |
| **Athena per-query data limit** | 1 GB | Athena workgroup configuration: `BytesScannedCutoffPerQuery` | `aws athena update-work-group --work-group blacksmith-trends --configuration '{"BytesScannedCutoffPerQuery": 1073741824}'` |
| **Bedrock Agent ID** | Set at deployment time | Action Group Lambda environment variable: `BEDROCK_AGENT_ID` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` after re-creating the agent |
| **Bedrock Agent alias ID (prod)** | Set at deployment time | Action Group Lambda environment variable: `BEDROCK_AGENT_ALIAS_ID` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` when promoting a new agent version |
| **EventBridge schedule** | `cron(0 6 ? * MON *)` — Mondays at 06:00 UTC | EventBridge Scheduler rule — defined in CDK | Edit the schedule expression in the CDK stack definition, then run `cdk deploy <StackName>` |
| **ECS cluster name** | `blacksmith-cluster` | Lambda Orchestrator environment variable: `ECS_CLUSTER` — set via CDK stack props | Update in CDK stack props, then run `cdk deploy <StackName>` |
| **ECS task definition ARN** | `blacksmith-scraper-task` (latest active revision) | Lambda Orchestrator environment variable: `ECS_TASK_DEFINITION` — managed by CDK `IngestionStack` | CDK automatically tracks the latest task definition ARN on each `cdk deploy IngestionStack`; update the CDK stack if the task definition changes |
| **Scraper container image** | `<account>.dkr.ecr.us-east-1.amazonaws.com/blacksmith-scraper:latest` | ECS task definition container image field — defined in CDK `IngestionStack` | Update the image asset reference in CDK `IngestionStack` and run `cdk deploy IngestionStack`; CDK rebuilds and pushes the Docker image to ECR and updates the task definition automatically |
| **Portal credentials** | Per-portal secrets | AWS Secrets Manager: `blacksmith/portals/{portal-id}/credentials` | `aws secretsmanager update-secret --secret-id "blacksmith/portals/{portal-id}/credentials" --secret-string '{"username":"...","password":"..."}'` |
| **KMS CMK ARN** | `arn:aws:kms:us-east-1:<account>:key/<key-id>` | IAM role policies and S3 bucket encryption configuration | Changes to the CMK require coordinated updates across all resource encryption configs and IAM key policies — treat as an infrastructure change |
| **Raw image S3 lifecycle — Glacier transition** | 90 days | S3 bucket lifecycle rule on `blacksmith-raw-images` | Edit the lifecycle rule in the S3 console or via `aws s3api put-bucket-lifecycle-configuration` |
| **Raw image S3 lifecycle — deletion** | 365 days | S3 bucket lifecycle rule on `blacksmith-raw-images` | Same as above |
| **Trend label thresholds** | emerging: pct<15 & delta>5; strong_uptrend: delta>5; uptrend: delta in (2,5]; stable: abs(delta)<=2; downtrend: delta in [-5,-2); strong_downtrend: delta<-5 | Aggregation Lambda environment variables: `THRESHOLD_EMERGING_MAX_PCT`, `THRESHOLD_STRONG_UPTREND_DELTA`, etc. | Update Lambda environment variables; review quarterly against observed delta distributions |
| **AWS budget alert threshold** | $500/month | AWS Budgets configuration | Update via AWS Budgets console or CLI |

---

## 7. CDK Deployment for Extensions

All infrastructure changes — new portals, new Lambda environment variables, new Glue columns, new ECS task definition revisions — are managed through AWS CDK v2 (TypeScript). Never modify resources directly in the AWS console; CDK will overwrite any out-of-band changes on the next deploy.

### Workflow for any infrastructure extension

1. **Edit the relevant CDK stack file.** The three stacks most relevant to extensions are:
   - `IngestionStack` — ECS Fargate task definitions, Lambda Orchestrator, Docker image assets, EventBridge schedule.
   - `ProcessingStack` — Lambda Processor, Step Functions state machine, Bedrock configuration environment variables.
   - `StorageStack` — S3 buckets, Glue Database and Table definitions, Athena workgroup.

2. **Preview changes before deploying.**

   ```bash
   cdk diff <StackName>
   ```

   Review the diff output to confirm only the expected resources are changing. Pay particular attention to any resource replacement (shown as `-/+`) which can cause downtime.

3. **Deploy the stack.**

   ```bash
   cdk deploy <StackName>
   ```

   CDK synthesizes the CloudFormation template, deploys the changeset, and streams progress to the terminal. For Docker-based Lambda or ECS changes, CDK also builds and pushes the container image to ECR as part of the deploy.

4. **Verify the deployment.** After the deploy completes, run the relevant checks from the Operations Guide (Section 1 checklist) or the validation steps in this guide.

### Why console changes are unsafe

CDK generates CloudFormation-managed resources. Any change made directly in the AWS console (e.g., editing an ECS task definition, adding a Lambda environment variable, or modifying a Glue table column) is not reflected in the CDK source. On the next `cdk deploy`, CloudFormation will reconcile the stack back to the CDK-defined state, silently overwriting the console change. Always make changes in code and deploy through CDK.

---

*Document prepared for Blacksmith Research — BRIDGE Program. Questions and correction requests should be filed as issues in the project repository.*
