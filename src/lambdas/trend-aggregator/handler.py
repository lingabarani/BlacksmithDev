"""Trend Aggregator Lambda — computes weekly trend aggregations.

Implements the SOW Phase 3 aggregation pipeline:
1. Group records by segment (portal, category, position, subcategory, garment_type)
2. Calculate presence percentage per attribute value
3. Normalize by portal for equal weight (cross-portal aggregates)
4. Compare against previous weeks (3-4 week rolling window)
5. Generate summary table with percentages, variations, and trend labels

Triggered after all image processing for a week completes.
"""
import os
import io
import json
import time
import logging
from datetime import datetime, timezone
from typing import Optional
from collections import defaultdict

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from aws_lambda_powertools import Logger

logger = Logger(service="trend-aggregator")
s3 = boto3.client("s3", region_name="us-east-1")
athena = boto3.client("athena", region_name="us-east-1")

# ─── Trend Label Thresholds (configurable via env vars) ───────────────────────
THRESHOLD_EMERGING_MAX_PCT = float(os.environ.get("THRESHOLD_EMERGING_MAX_PCT", "15"))
THRESHOLD_EMERGING_MIN_DELTA = float(os.environ.get("THRESHOLD_EMERGING_MIN_DELTA", "5"))
THRESHOLD_STRONG_UPTREND_DELTA = float(os.environ.get("THRESHOLD_STRONG_UPTREND_DELTA", "5"))
THRESHOLD_UPTREND_MIN_DELTA = float(os.environ.get("THRESHOLD_UPTREND_MIN_DELTA", "2"))
THRESHOLD_STABLE_MAX_DELTA = float(os.environ.get("THRESHOLD_STABLE_MAX_DELTA", "2"))
THRESHOLD_DOWNTREND_MIN_DELTA = float(os.environ.get("THRESHOLD_DOWNTREND_MIN_DELTA", "-2"))
THRESHOLD_STRONG_DOWNTREND_DELTA = float(os.environ.get("THRESHOLD_STRONG_DOWNTREND_DELTA", "-5"))
MIN_SAMPLE_SIZE = int(os.environ.get("MIN_SAMPLE_SIZE", "5"))
MIN_NOISE_THRESHOLD_PCT = float(os.environ.get("MIN_NOISE_THRESHOLD_PCT", "1.0"))

# ─── Parquet Schema for WeeklyTrendAggregate ──────────────────────────────────
AGGREGATE_SCHEMA = pa.schema([
    ("week_id", pa.string()),
    ("portal_id", pa.string()),
    ("category", pa.string()),
    ("position", pa.string()),
    ("subcategory", pa.string()),
    ("garment_type", pa.string()),
    ("attribute_type", pa.string()),
    ("attribute_value", pa.string()),
    ("presence_pct", pa.float64()),
    ("prev_week_pct", pa.float64()),
    ("week_over_week_delta", pa.float64()),
    ("trend_label", pa.string()),
    ("sample_size", pa.int64()),
    ("computed_at", pa.string()),
])


def assign_trend_label(
    current_pct: float,
    delta: Optional[float],
    prev_week_pct: Optional[float],
) -> str:
    """Assign a trend label based on current presence, delta, and history.

    Labels:
    - emerging: attribute newly appearing (low pct but rising sharply)
    - strong_uptrend: delta > 5
    - uptrend: delta in (2, 5]
    - stable: abs(delta) <= 2
    - downtrend: delta in [-5, -2)
    - strong_downtrend: delta < -5
    """
    if delta is None:
        return "stable"

    # Emerging: low presence but strong growth
    if (current_pct < THRESHOLD_EMERGING_MAX_PCT
            and delta > THRESHOLD_EMERGING_MIN_DELTA
            and (prev_week_pct is None or prev_week_pct < MIN_NOISE_THRESHOLD_PCT)):
        return "emerging"

    if delta > THRESHOLD_STRONG_UPTREND_DELTA:
        return "strong_uptrend"
    elif delta > THRESHOLD_UPTREND_MIN_DELTA:
        return "uptrend"
    elif delta < THRESHOLD_STRONG_DOWNTREND_DELTA:
        return "strong_downtrend"
    elif delta < THRESHOLD_DOWNTREND_MIN_DELTA:
        return "downtrend"
    else:
        return "stable"


def execute_athena_query(sql: str, database: str, workgroup: str) -> list[dict]:
    """Execute Athena query and return results as list of dicts."""
    response = athena.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": database},
        WorkGroup=workgroup,
    )
    query_id = response["QueryExecutionId"]

    # Poll for completion
    max_wait = 120
    waited = 0
    while waited < max_wait:
        status = athena.get_query_execution(QueryExecutionId=query_id)
        state = status["QueryExecution"]["Status"]["State"]
        if state == "SUCCEEDED":
            break
        if state in ("FAILED", "CANCELLED"):
            reason = status["QueryExecution"]["Status"].get("StateChangeReason", "unknown")
            raise RuntimeError(f"Athena query failed: {reason}")
        time.sleep(2)
        waited += 2

    if waited >= max_wait:
        raise RuntimeError("Athena query timed out")

    # Get results with pagination
    results = []
    next_token = None
    while True:
        params = {"QueryExecutionId": query_id, "MaxResults": 1000}
        if next_token:
            params["NextToken"] = next_token
        resp = athena.get_query_results(**params)
        rows = resp["ResultSet"]["Rows"]

        if not results and rows:
            # First page: first row is header
            headers = [col.get("VarCharValue", "") for col in rows[0]["Data"]]
            data_rows = rows[1:]
        else:
            data_rows = rows

        for row in data_rows:
            record = {}
            for i, cell in enumerate(row["Data"]):
                record[headers[i]] = cell.get("VarCharValue", "")
            results.append(record)

        next_token = resp.get("NextToken")
        if not next_token:
            break

    return results


def get_current_week_data(week_id: str, database: str, workgroup: str) -> list[dict]:
    """Fetch all image_analysis_results for a given week above confidence threshold."""
    sql = f"""
    SELECT
        portal_id,
        category,
        position,
        subcategory,
        garment_type,
        predominant_color,
        pattern,
        design,
        confidence_score
    FROM {database}.image_analysis_results
    WHERE week_id = '{week_id}'
      AND CAST(confidence_score AS DOUBLE) >= 0.5
    """
    return execute_athena_query(sql, database, workgroup)


def get_previous_week_aggregates(
    prev_week_id: str,
    processed_bucket: str,
) -> dict[tuple, float]:
    """Load previous week's aggregates from S3 Parquet into a lookup dict.

    Returns dict keyed by (portal_id, category, position, subcategory,
    garment_type, attribute_type, attribute_value) -> presence_pct
    """
    prefix = f"weekly-trend-aggregates/week_id={prev_week_id}/"
    lookup = {}

    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=processed_bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if not key.endswith(".parquet"):
                    continue
                response = s3.get_object(Bucket=processed_bucket, Key=key)
                table = pq.read_table(io.BytesIO(response["Body"].read()))
                df = table.to_pydict()
                for i in range(len(df.get("week_id", []))):
                    k = (
                        df["portal_id"][i],
                        df["category"][i],
                        df["position"][i],
                        df["subcategory"][i],
                        df["garment_type"][i],
                        df["attribute_type"][i],
                        df["attribute_value"][i],
                    )
                    lookup[k] = df["presence_pct"][i]
    except Exception as e:
        logger.warning({"action": "prev_week_load_failed", "error": str(e)})

    return lookup


def compute_iso_prev_week(week_id: str) -> str:
    """Compute the previous ISO week string from a YYYY-WNN format."""
    try:
        year_str, week_str = week_id.split("-W")
        year = int(year_str)
        week = int(week_str)
        if week <= 1:
            # Go to last week of previous year
            year -= 1
            # ISO year can have 52 or 53 weeks
            from datetime import date
            dec_28 = date(year, 12, 28)
            week = dec_28.isocalendar()[1]
        else:
            week -= 1
        return f"{year}-W{week:02d}"
    except Exception:
        return ""


def parse_design_array(design_str: str) -> list[str]:
    """Parse design array from Athena string representation."""
    if not design_str or design_str in ("[]", "null", ""):
        return []
    # Athena returns arrays as [val1, val2, ...] strings
    cleaned = design_str.strip("[]")
    if not cleaned:
        return []
    return [v.strip().strip('"').strip("'") for v in cleaned.split(",") if v.strip()]


def compute_aggregates(
    records: list[dict],
    week_id: str,
    prev_week_lookup: dict[tuple, float],
) -> list[dict]:
    """Compute weekly trend aggregates from image analysis records.

    Steps:
    1. Group by segment (portal, category, position, subcategory, garment_type)
    2. For each segment, count attribute value occurrences
    3. Calculate presence_pct = (count / segment_total) * 100
    4. Compare with previous week to compute delta
    5. Assign trend labels
    6. Filter statistical noise (below minimum threshold)
    """
    # Step 1: Group records by segment
    # A segment is (portal_id, category, position, subcategory, garment_type)
    segment_records = defaultdict(list)
    for record in records:
        portal = record.get("portal_id", "")
        category = record.get("category", "")
        position = record.get("position", "")
        subcategory = record.get("subcategory", "")
        garment_type = record.get("garment_type", "")
        segment_key = (portal, category, position, subcategory, garment_type)
        segment_records[segment_key].append(record)

    computed_at = datetime.now(tz=timezone.utc).isoformat()
    aggregates = []

    for segment_key, seg_records in segment_records.items():
        portal, category, position, subcategory, garment_type = segment_key
        sample_size = len(seg_records)

        # Skip segments with too few images
        if sample_size < MIN_SAMPLE_SIZE:
            continue

        # Step 2: Count attribute values per attribute_type
        attribute_counts = defaultdict(lambda: defaultdict(int))

        for rec in seg_records:
            # predominant_color (single value)
            color = rec.get("predominant_color", "")
            if color:
                attribute_counts["predominant_color"][color] += 1

            # pattern (single value)
            pattern = rec.get("pattern", "")
            if pattern:
                attribute_counts["pattern"][pattern] += 1

            # design (multi-value array)
            design_raw = rec.get("design", "")
            design_values = parse_design_array(design_raw)
            for dv in design_values:
                if not dv:
                    continue
                # Classify design value into attribute_type
                attr_type = classify_design_attribute_type(dv)
                attribute_counts[attr_type][dv] += 1

        # Step 3: Calculate presence_pct for each (attribute_type, attribute_value)
        for attr_type, value_counts in attribute_counts.items():
            for attr_value, count in value_counts.items():
                # Presence percentage
                presence_pct = round((count / sample_size) * 100.0, 2)

                # Step 6: Filter statistical noise
                if presence_pct < MIN_NOISE_THRESHOLD_PCT:
                    continue

                # Step 4: Compare with previous week
                prev_key = (portal, category, position, subcategory,
                            garment_type, attr_type, attr_value)
                prev_pct = prev_week_lookup.get(prev_key)
                delta = round(presence_pct - prev_pct, 2) if prev_pct is not None else None

                # Step 5: Assign trend label
                label = assign_trend_label(presence_pct, delta, prev_pct)

                aggregates.append({
                    "week_id": week_id,
                    "portal_id": portal,
                    "category": category,
                    "position": position,
                    "subcategory": subcategory,
                    "garment_type": garment_type,
                    "attribute_type": attr_type,
                    "attribute_value": attr_value,
                    "presence_pct": presence_pct,
                    "prev_week_pct": prev_pct if prev_pct is not None else 0.0,
                    "week_over_week_delta": delta if delta is not None else 0.0,
                    "trend_label": label,
                    "sample_size": sample_size,
                    "computed_at": computed_at,
                })

    return aggregates


def compute_cross_portal_aggregates(
    per_portal_aggregates: list[dict],
    week_id: str,
    prev_week_lookup: dict[tuple, float],
) -> list[dict]:
    """Step 3 of SOW: Normalize by portal for equal weight.

    Compute cross-portal aggregates using weighted average of per-portal
    presence percentages, weighted by sample_size. This prevents a portal
    with more products from artificially inflating an attribute.
    """
    computed_at = datetime.now(tz=timezone.utc).isoformat()

    # Group by (category, position, subcategory, garment_type, attribute_type, attribute_value)
    cross_portal_groups = defaultdict(list)
    for agg in per_portal_aggregates:
        key = (
            agg["category"], agg["position"], agg["subcategory"],
            agg["garment_type"], agg["attribute_type"], agg["attribute_value"],
        )
        cross_portal_groups[key].append(agg)

    cross_portal_aggs = []
    for key, portal_entries in cross_portal_groups.items():
        category, position, subcategory, garment_type, attr_type, attr_value = key

        # Weighted average: each portal contributes equally regardless of volume
        # Weight = 1/num_portals (equal weight normalization)
        num_portals = len(portal_entries)
        if num_portals == 0:
            continue

        # Simple average across portals (equal weight per portal)
        avg_pct = round(
            sum(e["presence_pct"] for e in portal_entries) / num_portals, 2
        )
        total_sample = sum(e["sample_size"] for e in portal_entries)

        # Skip if total sample too small
        if total_sample < MIN_SAMPLE_SIZE:
            continue

        # Filter noise
        if avg_pct < MIN_NOISE_THRESHOLD_PCT:
            continue

        # Compare with previous "ALL" portal aggregate
        prev_key = ("ALL", category, position, subcategory,
                    garment_type, attr_type, attr_value)
        prev_pct = prev_week_lookup.get(prev_key)
        delta = round(avg_pct - prev_pct, 2) if prev_pct is not None else None

        label = assign_trend_label(avg_pct, delta, prev_pct)

        cross_portal_aggs.append({
            "week_id": week_id,
            "portal_id": "ALL",
            "category": category,
            "position": position,
            "subcategory": subcategory,
            "garment_type": garment_type,
            "attribute_type": attr_type,
            "attribute_value": attr_value,
            "presence_pct": avg_pct,
            "prev_week_pct": prev_pct if prev_pct is not None else 0.0,
            "week_over_week_delta": delta if delta is not None else 0.0,
            "trend_label": label,
            "sample_size": total_sample,
            "computed_at": computed_at,
        })

    return cross_portal_aggs


def classify_design_attribute_type(value: str) -> str:
    """Classify a design attribute value into its attribute_type category."""
    SILHOUETTE = {
        "Oversized", "Slim fit", "Crop", "Asimétrico", "Peplum",
        "Acampanado", "Recto", "Entallado",
    }
    SLEEVES = {
        "Abullonadas", "Manga larga", "Manga corta", "Sin mangas",
        "Manga 3/4", "Manga campana", "Manga ranglan",
    }
    NECKLINE = {
        "Cuello V", "Cuello redondo", "Cuello alto", "Off-shoulder",
        "Halter", "Escote cuadrado", "Bardot", "Strapless",
    }
    DETAILS = {
        "Volantes", "Plisado", "Cut-out", "Drapeado", "Fruncido",
        "Botones vista", "Cremallera vista", "Lazos", "Hombreras",
        "Flecos", "Bordado", "Encaje",
    }
    LENGTH = {"Mini", "Midi", "Maxi", "Cropped"}
    WAIST_RISE = {"Tiro alto", "Tiro bajo", "Cintura elástica", "Con cinturón"}

    if value in SILHOUETTE:
        return "silhouette"
    if value in SLEEVES:
        return "sleeves"
    if value in NECKLINE:
        return "neckline"
    if value in DETAILS:
        return "details"
    if value in LENGTH:
        return "length"
    if value in WAIST_RISE:
        return "waist_rise"
    return "details"  # fallback


def write_aggregates_to_s3(
    aggregates: list[dict],
    bucket: str,
    week_id: str,
) -> str:
    """Write aggregate records as Parquet to S3 with Hive-style partitioning."""
    if not aggregates:
        return ""

    # Build PyArrow table
    table = pa.table({
        "week_id": [a["week_id"] for a in aggregates],
        "portal_id": [a["portal_id"] for a in aggregates],
        "category": [a["category"] for a in aggregates],
        "position": [a["position"] for a in aggregates],
        "subcategory": [a["subcategory"] for a in aggregates],
        "garment_type": [a["garment_type"] for a in aggregates],
        "attribute_type": [a["attribute_type"] for a in aggregates],
        "attribute_value": [a["attribute_value"] for a in aggregates],
        "presence_pct": [a["presence_pct"] for a in aggregates],
        "prev_week_pct": [a["prev_week_pct"] for a in aggregates],
        "week_over_week_delta": [a["week_over_week_delta"] for a in aggregates],
        "trend_label": [a["trend_label"] for a in aggregates],
        "sample_size": [a["sample_size"] for a in aggregates],
        "computed_at": [a["computed_at"] for a in aggregates],
    }, schema=AGGREGATE_SCHEMA)

    # Write single Parquet file per week
    key = f"weekly-trend-aggregates/week_id={week_id}/aggregates.parquet"
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    buf.seek(0)

    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=buf.getvalue(),
        ContentType="application/octet-stream",
    )

    logger.info({"action": "aggregates_written", "key": key, "records": len(aggregates)})
    return f"s3://{bucket}/{key}"


def detect_emerging_trends(aggregates: list[dict]) -> list[dict]:
    """Detect emerging trends — attributes crossing presence threshold for first time.

    An attribute is emerging if:
    - Its current presence_pct just crossed the MIN_NOISE_THRESHOLD
    - Its previous week presence was below MIN_NOISE_THRESHOLD or didn't exist
    - Its delta is positive and significant (> THRESHOLD_EMERGING_MIN_DELTA)
    """
    emerging = [a for a in aggregates if a["trend_label"] == "emerging"]
    return emerging


@logger.inject_lambda_context
def lambda_handler(event: dict, context) -> dict:
    """Compute weekly trend aggregations for a completed week.

    Input event:
    {
        "week_id": "2026-W28",
        "trigger": "scheduled" | "manual"
    }
    """
    week_id = event.get("week_id", "")
    if not week_id:
        # Compute current week
        now = datetime.now(tz=timezone.utc)
        week_id = now.strftime("%Y-W%W")

    database = os.environ.get("GLUE_DATABASE", "fashion_trends_dev")
    workgroup = os.environ.get("ATHENA_WORKGROUP", "blacksmith-dev")
    processed_bucket = os.environ.get("PROCESSED_BUCKET", "blacksmith-processed-dev")

    logger.info({"action": "aggregation_start", "week_id": week_id})

    # Step 0: Get previous week ID
    prev_week_id = compute_iso_prev_week(week_id)
    logger.info({"action": "prev_week_computed", "prev_week_id": prev_week_id})

    # Load previous week's aggregates for delta comparison
    prev_week_lookup = {}
    if prev_week_id:
        prev_week_lookup = get_previous_week_aggregates(prev_week_id, processed_bucket)
        logger.info({"action": "prev_week_loaded", "entries": len(prev_week_lookup)})

    # Fetch current week's image analysis results from Athena
    records = get_current_week_data(week_id, database, workgroup)
    logger.info({"action": "current_week_fetched", "records": len(records)})

    if not records:
        logger.warning({"action": "no_records", "week_id": week_id})
        return {
            "status": "no_data",
            "week_id": week_id,
            "message": "No image analysis results found for this week",
        }

    # Steps 1-2, 4-6: Compute per-portal aggregates
    per_portal_aggregates = compute_aggregates(records, week_id, prev_week_lookup)
    logger.info({
        "action": "per_portal_computed",
        "aggregate_count": len(per_portal_aggregates),
    })

    # Step 3: Compute cross-portal normalized aggregates (portal_id = "ALL")
    cross_portal_aggregates = compute_cross_portal_aggregates(
        per_portal_aggregates, week_id, prev_week_lookup
    )
    logger.info({
        "action": "cross_portal_computed",
        "aggregate_count": len(cross_portal_aggregates),
    })

    # Combine all aggregates
    all_aggregates = per_portal_aggregates + cross_portal_aggregates

    # Detect emerging trends
    emerging = detect_emerging_trends(all_aggregates)
    logger.info({"action": "emerging_detected", "count": len(emerging)})

    # Write to S3
    s3_path = write_aggregates_to_s3(all_aggregates, processed_bucket, week_id)

    result = {
        "status": "success",
        "week_id": week_id,
        "prev_week_id": prev_week_id,
        "total_input_records": len(records),
        "per_portal_aggregates": len(per_portal_aggregates),
        "cross_portal_aggregates": len(cross_portal_aggregates),
        "total_aggregates": len(all_aggregates),
        "emerging_trends_count": len(emerging),
        "s3_path": s3_path,
        "computed_at": datetime.now(tz=timezone.utc).isoformat(),
    }

    logger.info({"action": "aggregation_complete", **result})
    return result
