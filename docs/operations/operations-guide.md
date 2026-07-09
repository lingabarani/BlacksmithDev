# Operations and Maintenance Guide
## Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics  
**Client:** Blacksmith Research  
**AWS Region:** us-east-1  
**Document Version:** 1.0  
**Date:** July 9, 2026

---

## Table of Contents

1. [Weekly Operations Checklist](#1-weekly-operations-checklist)
2. [Monitoring Setup](#2-monitoring-setup)
3. [Runbook: Scraping Failures](#3-runbook-scraping-failures)
4. [Runbook: Processing Failures](#4-runbook-processing-failures)
5. [Runbook: Query and Agent Failures](#5-runbook-query-and-agent-failures)
6. [Cost Monitoring](#6-cost-monitoring)
7. [Log Locations](#7-log-locations)
8. [Escalation Path](#8-escalation-path)

---

## 1. Weekly Operations Checklist

The pipeline runs automatically every Monday at 06:00 UTC. The checks below should be completed by end of day Monday (18:00 UTC at the latest). Each step assumes CloudWatch console access in `us-east-1` and S3 console or CLI access to the Blacksmith buckets.

### 1.1 CloudWatch Dashboard Check

Open the `blacksmith-trends-pipeline` CloudWatch dashboard.

Verify:

- The EventBridge Scheduler fired at 06:00 UTC (±15 minutes). Confirm by checking for a Lambda invocation metric spike on the `blacksmith-orchestrator` function at that time.
- The Lambda Orchestrator returned `statusCode: 200` and `task_count: 8`. This appears in the orchestrator's structured log output. Search the log group `/aws/lambda/blacksmith-orchestrator` for `task_count`.
- No red alarms are active on the dashboard. Any alarm in `ALARM` state requires investigation before closing the checklist.

### 1.2 Image Count per Portal

For each of the 8 portals, verify that raw images were deposited in S3 during the run.

Run the following AWS CLI command, replacing `YYYY-Www` with the current ISO week:

```bash
aws s3 ls s3://blacksmith-raw-images/raw/YYYY-Www/ --recursive --summarize \
  | grep -E "(asos|revolve|zara|hm|hypebeast|vogue|mango|shein|Total Objects)"
```

Expected: each portal directory should contain a non-zero number of `.jpg` files and an equal count of `.json` sidecar files. A portal showing zero `.jpg` files has failed scraping and must be investigated immediately (see [Section 3](#3-runbook-scraping-failures)).

Typical healthy ranges per portal (adjust as baselines are established over time):

| Portal | Minimum expected images |
|---|---|
| asos | 300 |
| revolve | 150 |
| zara | 200 |
| hm | 200 |
| hypebeast | 50 |
| vogue | 50 |
| mango | 150 |
| shein | 300 |

Counts significantly below these minimums (more than 50% below) indicate a partial scrape. Check the portal's ECS task logs before marking the run complete.

### 1.3 Processing Completion

Check that all Step Functions executions for the current week completed successfully.

```bash
aws stepfunctions list-executions \
  --state-machine-arn arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor \
  --status-filter FAILED \
  --query 'executions[?startDate>=`YYYY-MM-DDT06:00:00`]'
```

Zero FAILED executions is the expected result. Any FAILED executions require investigation (see [Section 4](#4-runbook-processing-failures)).

Also verify processed Parquet files landed in the processed bucket:

```bash
aws s3 ls s3://blacksmith-processed/YYYY-Www/ --recursive --summarize \
  | grep "Total Objects"
```

The total object count should be close to the total raw image count from step 1.2. A large discrepancy (more than 5% unprocessed) indicates processing failures to investigate.

### 1.4 Trend Aggregate Freshness

Verify that the Glue Catalog and Athena reflect the current week's data.

Run this Athena query in the `blacksmith-trends` workgroup:

```sql
SELECT week, COUNT(*) AS record_count
FROM blacksmith_fashion_trends.trend_parameters
WHERE week = 'YYYY-Www'
GROUP BY week;
```

Expected: one row for the current week with a record count that matches the processed Parquet count from step 1.3.

If the query returns no rows, the Glue partition has not been registered. Run the Glue Crawler manually or execute the partition registration call (see [Section 5.4](#54-refresh-the-glue-catalog)).

### 1.5 Agent Smoke Test Query

Send a test query to the Bedrock Agent to confirm the conversational layer is operational end-to-end.

Using the AWS CLI:

```bash
aws bedrock-agent-runtime invoke-agent \
  --agent-id AGENT_ID \
  --agent-alias-id TSTALIASID \
  --session-id "ops-smoketest-$(date +%Y%m%d)" \
  --input-text "What is the most common predominant color in women's clothing this week?" \
  --region us-east-1
```

A healthy response returns a natural-language answer citing a color name and a percentage. If the agent returns an error, times out, or responds with "I don't have data for that," investigate the Action Group Lambda and Athena layer (see [Section 5](#5-runbook-query-and-agent-failures)).

### 1.6 Checklist Sign-Off

| Check | Status | Notes |
|---|---|---|
| Scheduler fired on time | | |
| Orchestrator launched 8 tasks | | |
| Image count in range for all 8 portals | | |
| Zero failed Step Functions executions | | |
| Parquet count matches image count | | |
| Athena returns current week data | | |
| Agent smoke test passed | | |

---

## 2. Monitoring Setup

All alarms send notifications to the `blacksmith-ops` SNS topic, which should be subscribed to the operations team email address and any PagerDuty or Slack integration in use.

### 2.1 ECS Task Failure Rate per Portal

**What it measures:** Number of ECS Fargate task failures per scraping run, broken down by portal. A task failure means the container exited with a non-zero exit code or was stopped by ECS due to resource constraints.

**Metric source:** CloudWatch metric `blacksmith/scraping/TaskFailures`, emitted as a custom metric by the Lambda Orchestrator with a `portal` dimension.

**Alarm configuration:**

| Parameter | Value |
|---|---|
| Metric | `blacksmith/scraping/TaskFailures` |
| Statistic | Sum |
| Period | 1 hour |
| Threshold | >= 1 (any failure triggers alarm) |
| Evaluation periods | 1 |
| Alarm actions | SNS: `blacksmith-ops` |
| Treat missing data | Not breaching (pipeline only runs once per week) |

**AWS CLI to create:**

```bash
aws cloudwatch put-metric-alarm \
  --alarm-name "blacksmith-ecs-task-failure" \
  --metric-name "TaskFailures" \
  --namespace "blacksmith/scraping" \
  --statistic Sum \
  --period 3600 \
  --evaluation-periods 1 \
  --threshold 1 \
  --comparison-operator GreaterThanOrEqualToThreshold \
  --alarm-actions arn:aws:sns:us-east-1:ACCOUNT_ID:blacksmith-ops \
  --treat-missing-data notBreaching
```

### 2.2 Step Functions Execution Failure Count

**What it measures:** The count of Step Functions executions that reached a FAILED terminal state. Each failed image processing invocation results in one FAILED execution.

**Metric source:** AWS-provided metric `ExecutionsFailed` in the `AWS/States` namespace.

**Alarm configuration:**

| Parameter | Value |
|---|---|
| Metric | `AWS/States` / `ExecutionsFailed` |
| Dimension | `StateMachineArn` = ARN of `blacksmith-image-processor` |
| Statistic | Sum |
| Period | 1 hour |
| Threshold | >= 10 |
| Evaluation periods | 1 |
| Rationale | Up to 9 isolated image failures per run may be acceptable noise; 10 or more indicates a systemic issue |
| Alarm actions | SNS: `blacksmith-ops` |

```bash
aws cloudwatch put-metric-alarm \
  --alarm-name "blacksmith-sfn-failures" \
  --metric-name "ExecutionsFailed" \
  --namespace "AWS/States" \
  --dimensions Name=StateMachineArn,Value=arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor \
  --statistic Sum \
  --period 3600 \
  --evaluation-periods 1 \
  --threshold 10 \
  --comparison-operator GreaterThanOrEqualToThreshold \
  --alarm-actions arn:aws:sns:us-east-1:ACCOUNT_ID:blacksmith-ops \
  --treat-missing-data notBreaching
```

### 2.3 Bedrock Throttling Errors

**What it measures:** The count of `ThrottlingException` errors returned by Amazon Bedrock Nova Pro 2 during image processing. Persistent throttling means the pipeline is exceeding the model's RPM quota.

**Metric source:** Custom metric `blacksmith/processing/BedrockThrottles` emitted by the Lambda Processor function with dimensions for the run's `week_id`.

**Alarm configuration:**

| Parameter | Value |
|---|---|
| Metric | `blacksmith/processing/BedrockThrottles` |
| Statistic | Sum |
| Period | 15 minutes |
| Threshold | >= 50 |
| Evaluation periods | 2 consecutive |
| Rationale | The Step Functions Map state retries throttle errors with backoff; 50+ throttles in 15 minutes sustained over 30 minutes suggests the concurrency setting needs reduction |
| Alarm actions | SNS: `blacksmith-ops` |

If this alarm fires, reduce `MaxConcurrency` on the Map state from 20 to 10 while the issue is active (see [Section 4.3](#43-handle-bedrock-throttlingexception)).

### 2.4 S3 Object Count Delta (Images This Week vs. Last Week)

**What it measures:** The percentage change in total raw images ingested compared to the previous week. A large drop signals scraping failures across multiple portals.

**Metric source:** Custom metric `blacksmith/scraping/WeeklyImageCount` emitted by the Lambda Orchestrator at the end of each run after counting all uploaded objects.

**Alarm configuration:**

| Parameter | Value |
|---|---|
| Metric | Math expression comparing current and prior week counts |
| Expression | `(current_week_count - prior_week_count) / prior_week_count * 100` |
| Threshold | <= -30 (a 30% or greater drop week-over-week) |
| Evaluation periods | 1 |
| Rationale | Normal variation is within ±15%; a 30% drop indicates at least 2–3 portals producing significantly fewer images |
| Alarm actions | SNS: `blacksmith-ops` |

As an alternative to a metric math alarm, run this S3 count comparison as part of the weekly checklist (Section 1.2) and alert manually if the delta exceeds 30%.

### 2.5 Athena Query Failure Rate

**What it measures:** The rate at which Athena queries submitted by the Action Group Lambda are failing (FAILED or CANCELLED state).

**Metric source:** AWS-provided metric `ProcessedBytes` combined with execution state from `AWS/Athena`; or a custom metric `blacksmith/query/AthenaQueryFailures` emitted by the Action Group Lambda on each FAILED query execution.

**Alarm configuration:**

| Parameter | Value |
|---|---|
| Metric | `blacksmith/query/AthenaQueryFailures` |
| Statistic | Sum |
| Period | 5 minutes |
| Threshold | >= 3 |
| Evaluation periods | 1 |
| Rationale | The Action Group Lambda processes one query per agent invocation; 3 failures in 5 minutes means analyst queries are consistently failing |
| Alarm actions | SNS: `blacksmith-ops` |

### 2.6 Lambda Error Rate (Processor and Action Group)

**What it measures:** Uncaught Lambda errors that result in function-level errors (distinct from structured error responses).

**Metric source:** AWS-provided `Errors` metric in the `AWS/Lambda` namespace.

| Lambda | Alarm threshold |
|---|---|
| `blacksmith-orchestrator` | >= 1 error per invocation window (the function runs once per week) |
| `blacksmith-image-processor` | >= 50 errors per hour during the processing window |
| `trend-query-action-lambda` | >= 5 errors per 5-minute window |

---

## 3. Runbook: Scraping Failures

### 3.1 Identify Which Portal Failed

**Step 1 — Check the Orchestrator log for task launch outcomes.**

In CloudWatch Logs Insights, query the log group `/aws/lambda/blacksmith-orchestrator`:

```
fields @timestamp, portal_id, task_arn, error_message
| filter @message like /TaskFailedToStart|error|FAILED/
| sort @timestamp desc
| limit 50
```

This shows any portal whose ECS task failed to start. Note the `portal_id` values.

**Step 2 — Check ECS task stopped reason for each suspect portal.**

```bash
aws ecs describe-tasks \
  --cluster blacksmith-cluster \
  --tasks TASK_ARN \
  --query 'tasks[0].{status: lastStatus, stopCode: stopCode, stoppedReason: stoppedReason}'
```

Common `stopCode` values and their meaning:

| stopCode | Meaning |
|---|---|
| `TaskFailedToStart` | Container failed to launch; check ECR pull or resource allocation |
| `EssentialContainerExited` | Scraper container exited; check container exit code and logs |
| `OutOfMemoryError` | Container was OOM-killed; check portal's memory usage |

**Step 3 — Read the container logs for the failed task.**

```bash
aws logs get-log-events \
  --log-group-name /ecs/blacksmith-scraper \
  --log-stream-name PORTAL_ID/scraper/TASK_ID \
  --start-from-head
```

Look for the last error logged before the container exited.

### 3.2 Diagnose: Anti-Scraping vs. Structure Change vs. Network Error

Use the container logs retrieved in step 3.1 to categorize the failure:

**Anti-scraping (403/429/CAPTCHA)**

Log indicators:
- `HTTP 403` or `HTTP 429` response codes in the log
- References to "CAPTCHA", "bot detection", "access denied"
- Session or cookie errors after navigation

Action: See [Section 3.4](#34-handle-anti-scraping-blocks).

**Portal structure change (0 images found)**

Log indicators:
- `images_scraped: 0` or `No elements found for selector`
- CSS selector or XPath errors such as `ElementNotFound`, `TimeoutError waiting for selector`
- The scraper completed without an error exit but wrote 0 images to S3

Action: See [Section 3.5](#35-update-selectors-after-portal-html-change).

**Network error (timeout, DNS, connection reset)**

Log indicators:
- `TimeoutError`, `net::ERR_CONNECTION_RESET`, `net::ERR_NAME_NOT_RESOLVED`
- `socket hang up`, `ECONNREFUSED`
- Playwright navigation timeout messages

Action: Verify NAT Gateway is healthy (check VPC flow logs for the task's subnet). If network appears healthy, wait 30 minutes and re-run the task (see [Section 3.3](#33-re-run-a-single-portal-scraping-task)). If the network error persists, escalate to OneData (see [Section 8](#8-escalation-path)).

### 3.3 Re-Run a Single Portal Scraping Task

To re-run the scraper for one portal without re-triggering all 8, use `ecs:RunTask` directly with the same environment variable overrides the Orchestrator would use.

Replace `PORTAL_ID`, `YYYY-Www`, `BUCKET_NAME`, and `ACCOUNT_ID` with actual values:

```bash
aws ecs run-task \
  --cluster blacksmith-cluster \
  --task-definition blacksmith-scraper-task \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[PRIVATE_SUBNET_ID],securityGroups=[SCRAPER_SG_ID],assignPublicIp=DISABLED}" \
  --overrides '{
    "containerOverrides": [{
      "name": "scraper",
      "environment": [
        {"name": "PORTAL_ID",   "value": "PORTAL_ID"},
        {"name": "WEEK_ID",     "value": "YYYY-Www"},
        {"name": "S3_BUCKET",   "value": "blacksmith-raw-images"},
        {"name": "S3_PREFIX",   "value": "raw/YYYY-Www/PORTAL_ID/"},
        {"name": "CATEGORIES",  "value": "[\"Hombre\",\"Mujer\",\"Infantil\"]"}
      ]
    }]
  }' \
  --region us-east-1
```

The subnet ID and security group ID are found in the ECS task definition or the VPC console. After the task completes, verify images appeared in S3 (Section 1.2 check for that portal).

Note: Re-running a portal task will overwrite any existing images for the same week and portal prefix. This is safe — S3 puts are idempotent and the Step Functions trigger will process any newly written `.json` sidecar files.

### 3.4 Handle Anti-Scraping Blocks

Portal anti-scraping measures typically manifest as one of three responses: a 403 HTTP error, a redirect to a CAPTCHA page, or a JavaScript challenge that blocks Playwright from completing navigation.

**Immediate mitigation — user-agent rotation**

The scraper container reads the user-agent string from the `USER_AGENT` environment variable. To rotate to a different user-agent without redeploying the container, pass a new value in the `RunTask` override:

```bash
# Add to the environment array in the RunTask command above:
{"name": "USER_AGENT", "value": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"}
```

Current recommended user-agents are maintained in the Secrets Manager secret `blacksmith/scraping/user-agents`. Rotate through these values in order before escalating.

**Delay tuning**

The scraper reads page delay settings from the environment variables `PAGE_LOAD_DELAY_MS` and `SCROLL_DELAY_MS`. Increasing these values reduces the request rate and can bypass rate-limit-based blocks:

```bash
{"name": "PAGE_LOAD_DELAY_MS",  "value": "3000"},
{"name": "SCROLL_DELAY_MS",     "value": "1500"}
```

Default values are 1500ms and 800ms respectively. Start with 2x the current values.

**Proxy options**

If user-agent rotation and delay tuning do not resolve the block within two retries, the IP range of the NAT Gateway may be blocked. In this case:

1. Check the Secrets Manager secret `blacksmith/scraping/proxy-config` for any configured proxy endpoints.
2. If a proxy is configured, add the `PROXY_URL` environment variable to the RunTask override.
3. If no proxy is configured, escalate to OneData to provision a residential proxy or rotating proxy service for the affected portal (see [Section 8](#8-escalation-path)).

Do not attempt to change the NAT Gateway IP without involving the infrastructure team, as it will affect all 8 scrapers and other services sharing the VPC.

### 3.5 Update Selectors After a Portal HTML Change

When a portal changes its page structure, the scraper finds no images because its CSS selectors no longer match. The fix requires updating the scraper source code and redeploying the container image.

**Step 1 — Confirm the selector is broken.**

Open the portal URL in a browser and use DevTools (F12) to inspect the current HTML structure. Identify the correct selector for product image elements and compare with the selector currently used by the scraper.

The scraper selector configurations are stored in the ECR container image under `src/scrapers/{portal_id}/config.py`. The current image tag can be retrieved with:

```bash
aws ecr describe-images \
  --repository-name blacksmith-scraper \
  --query 'sort_by(imageDetails, &imagePushedAt)[-1].imageTags[0]' \
  --output text
```

Pull and inspect the image locally or read the configuration from the source repository.

**Step 2 — Update the selector.**

In the source repository, edit `src/scrapers/{portal_id}/config.py` and update the relevant selector constants. Selectors follow the Python Playwright CSS selector syntax.

**Step 3 — Build and push the updated container image via CDK.**

After updating the selector in the source repository, run:

```bash
cdk deploy IngestionStack
```

CDK rebuilds the Docker image from the updated Dockerfile, pushes the new image to ECR, and updates the ECS task definition to reference the new image digest automatically. Do not manually build, tag, and push the image — running `cdk deploy IngestionStack` is the single command that handles all three steps and keeps the task definition in sync.

**Step 4 — Re-run the scraper task** using the command in [Section 3.3](#33-re-run-a-single-portal-scraping-task). The updated task definition will be used for the new run.

**Step 5 — Verify the output.** Confirm that images are now appearing in S3 under the portal prefix. If the task still exits with 0 images, the selector update may be incomplete; return to step 1.

---

## 4. Runbook: Processing Failures

### 4.1 Identify Failed Images in Step Functions Execution History

**Step 1 — List failed executions for the current week.**

```bash
aws stepfunctions list-executions \
  --state-machine-arn arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor \
  --status-filter FAILED \
  --region us-east-1 \
  --output table
```

Note the `executionArn` values for any FAILED executions.

**Step 2 — Retrieve the execution failure details.**

```bash
aws stepfunctions describe-execution \
  --execution-arn EXECUTION_ARN \
  --query '{status: status, cause: cause, error: error}'
```

The `cause` field contains the structured error JSON from the Lambda Processor (see error envelope in the API References document). The `error.code` field identifies the failure category.

**Step 3 — Identify the specific images that failed.**

Failed Map state iterations log the image key that was being processed. Query the CloudWatch log group for the Processor Lambda:

```
fields @timestamp, execution_id, image_key, error.code, error.message
| filter @message like /error_code/
| filter @timestamp >= 1 day ago
| sort @timestamp desc
| limit 200
```

This returns the `image_key` (S3 path) for each failed image, which you need for re-processing.

### 4.2 Re-Process a Batch of Images

To re-trigger processing for a set of images without re-running the scrapers, start new Step Functions executions directly using the S3 keys of the failed images.

For a single image:

```bash
aws stepfunctions start-execution \
  --state-machine-arn arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor \
  --input '{
    "execution_id":  "IMAGE_ID",
    "metadata_key":  "raw/YYYY-Www/PORTAL_ID/IMAGE_ID.json",
    "image_key":     "raw/YYYY-Www/PORTAL_ID/IMAGE_ID.jpg",
    "s3_bucket":     "blacksmith-raw-images",
    "portal_id":     "PORTAL_ID",
    "week_id":       "YYYY-Www",
    "triggered_at":  "'"$(date -u +%Y-%m-%dT%H:%M:%SZ)"'"
  }' \
  --region us-east-1
```

For a batch re-run from a failed portal prefix, use the following shell script pattern to iterate over all `.json` sidecar files in the prefix:

```bash
WEEK="YYYY-Www"
PORTAL="PORTAL_ID"
BUCKET="blacksmith-raw-images"
SFN_ARN="arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor"

aws s3 ls "s3://${BUCKET}/raw/${WEEK}/${PORTAL}/" \
  | grep '\.json$' \
  | awk '{print $4}' \
  | while read key; do
      IMAGE_ID="${key%.json}"
      aws stepfunctions start-execution \
        --state-machine-arn "$SFN_ARN" \
        --input "{
          \"execution_id\":  \"${IMAGE_ID}\",
          \"metadata_key\":  \"raw/${WEEK}/${PORTAL}/${IMAGE_ID}.json\",
          \"image_key\":     \"raw/${WEEK}/${PORTAL}/${IMAGE_ID}.jpg\",
          \"s3_bucket\":     \"${BUCKET}\",
          \"portal_id\":     \"${PORTAL}\",
          \"week_id\":       \"${WEEK}\",
          \"triggered_at\":  \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"
        }" \
        --region us-east-1
      sleep 0.1   # avoid StartExecution rate limits
    done
```

After the executions complete, verify Parquet files appeared in the processed bucket and run the Athena freshness check from Section 1.4.

### 4.3 Handle Bedrock ThrottlingException

Bedrock Nova Pro 2 has a default quota of 100 requests per minute (RPM) in `us-east-1`. With `MaxConcurrency: 20` on the Map state, the pipeline can sustain approximately 20 concurrent Bedrock calls, each taking 2–5 seconds per image. Under normal load this stays within quota. Throttling occurs when:

- Image batch sizes are larger than usual (new portal added, category expansion)
- Multiple pipeline runs overlap (e.g., a re-run is happening while a new weekly run starts)
- The Bedrock quota has been reduced or shared with another workload

**Immediate action — reduce Map state concurrency**

Edit the Step Functions state machine definition and reduce `MaxConcurrency` from 20 to 10. This halves the Bedrock call rate.

In the AWS Console: open the state machine, click Edit, locate the Map state definition, and change the `MaxConcurrency` value. Alternatively, via CLI:

```bash
# Download current definition
aws stepfunctions describe-state-machine \
  --state-machine-arn arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor \
  --query 'definition' --output text > /tmp/sfn-definition.json

# Edit MaxConcurrency in the file, then update
aws stepfunctions update-state-machine \
  --state-machine-arn arn:aws:states:us-east-1:ACCOUNT_ID:stateMachine:blacksmith-image-processor \
  --definition file:///tmp/sfn-definition.json
```

**Medium-term action — request quota increase**

If throttling recurs across multiple weeks, request a Bedrock quota increase in the AWS Service Quotas console:

- Service: Amazon Bedrock
- Quota: `InvokeModel request rate` for `amazon.nova-pro-v2:0`
- Request: increase from 100 RPM to 200 RPM (or higher based on your peak load calculation)

The Lambda Processor already implements exponential backoff for `ThrottlingException` (2 retries, base delay 2 seconds with full jitter). Most transient throttles resolve within the retry window. Sustained throttling beyond 3 attempts will result in Step Functions failures, which is when the concurrency reduction above is needed.

### 4.4 Handle Invalid or Partial JSON Responses from the Model

Bedrock Nova Pro 2 occasionally returns a response that cannot be parsed as valid JSON, or returns a JSON object that is missing required fields (e.g., `predominant_color` is absent). The Lambda Processor logs these as `PROCESSOR_VALIDATION_ERROR`.

**Identifying the affected images**

Query the Processor Lambda log group:

```
fields @timestamp, image_key, error.code, error.details.raw_response
| filter error.code = "PROCESSOR_VALIDATION_ERROR"
| sort @timestamp desc
| limit 100
```

The `error.details.raw_response` field contains the truncated raw model output that failed parsing, which helps diagnose whether the issue is a JSON format error, missing fields, or an unexpected response structure.

**Immediate remediation — re-process with adjusted prompt**

For isolated cases (1–5 images), re-process the images manually as described in Section 4.2. The model response is non-deterministic at temperature 0.2 and a second invocation will typically produce a valid JSON response.

For systematic failures (10+ images with the same error pattern), the model prompt may need adjustment. Prompt changes require code review and redeployment of the Lambda Processor. Escalate to OneData if systematic prompt failures are observed (see [Section 8](#8-escalation-path)).

**Images excluded from aggregation**

Records with `confidence_score < 0.5` are excluded from trend aggregations by the pipeline design. Partial JSON responses that pass schema validation but contain low-confidence values will be written to Parquet but will not affect trend outputs. Completely failed records (not written to Parquet) will leave gaps in the processed count, which shows up in the Section 1.3 completeness check.

---

## 5. Runbook: Query and Agent Failures

### 5.1 Test the Bedrock Agent with a Direct Invocation

To isolate whether a reported agent failure is in the Bedrock Agent layer, the Action Group Lambda, or Athena, first test the agent directly using the AWS CLI:

```bash
aws bedrock-agent-runtime invoke-agent \
  --agent-id AGENT_ID \
  --agent-alias-id TSTALIASID \
  --session-id "debug-$(date +%s)" \
  --input-text "How many records are available for the most recent week?" \
  --region us-east-1 \
  --output json
```

This question is deliberately simple — it maps to a COUNT query against a single partition. If this query succeeds but more complex queries fail, the issue is likely in query construction or Athena performance. If this query also fails, the issue is in the agent, Lambda, or Athena connectivity.

To enable agent trace output (which shows the agent's internal reasoning and API calls):

```bash
aws bedrock-agent-runtime invoke-agent \
  --agent-id AGENT_ID \
  --agent-alias-id TSTALIASID \
  --session-id "debug-$(date +%s)" \
  --input-text "What is the most common color this week?" \
  --enable-trace \
  --region us-east-1
```

The trace output includes `orchestrationTrace` and `observationTrace` events that show exactly which Action Group function was invoked and what parameters were passed to the Lambda.

### 5.2 Diagnose Action Group Lambda Errors

**Step 1 — Find the Lambda invocation in CloudWatch Logs.**

Query the log group `/aws/lambda/trend-query-action-lambda`:

```
fields @timestamp, @requestId, function, error_code, error_message, athena_query_id
| filter @message like /error|FAILED|TIMEOUT/
| sort @timestamp desc
| limit 50
```

Note the `@requestId` for correlation with any Step Functions or agent trace.

**Step 2 — Identify the error category.**

| Error code in logs | Meaning | Next step |
|---|---|---|
| `QUERY_TIMEOUT` | Athena query did not complete within 30 seconds | See Section 5.3 |
| `ATHENA_ERROR` | Athena returned FAILED state | Check Athena query execution details |
| `NO_DATA` | No Parquet records match the query filters | Verify data freshness (Section 1.4) |
| `INVALID_PARAMS` | Agent passed invalid parameter values | Check agent instruction prompt configuration |
| Lambda timeout (504 from agent) | The Lambda itself hit its 60-second timeout | Athena query is taking too long; see Section 5.3 |

**Step 3 — Retrieve the Athena query that failed.**

The Lambda logs the `athena_query_id` for every query it submits. Use this ID to inspect the query in Athena:

```bash
aws athena get-query-execution \
  --query-execution-id ATHENA_QUERY_ID \
  --query 'QueryExecution.{State: Status.State, Reason: Status.StateChangeReason, SQL: Query, DataScanned: Statistics.DataScannedInBytes}'
```

The `SQL` field shows the exact query that was submitted. The `Reason` field for FAILED executions often contains a useful diagnostic message (e.g., schema mismatch, partition not found).

### 5.3 Re-Run a Failed Athena Query Manually

Copy the SQL from the failed query execution (retrieved in Section 5.2 step 3) and run it manually in the Athena console under the `blacksmith-trends` workgroup.

Using AWS CLI:

```bash
aws athena start-query-execution \
  --query-string "SELECT week, portal, predominant_color, COUNT(*) as cnt FROM blacksmith_fashion_trends.trend_parameters WHERE week = '2026-W28' GROUP BY week, portal, predominant_color ORDER BY cnt DESC LIMIT 20" \
  --query-execution-context Database=blacksmith_fashion_trends \
  --result-configuration OutputLocation=s3://blacksmith-athena-results/manual-queries/ \
  --work-group blacksmith-trends \
  --region us-east-1
```

Wait for the query to complete (typically 2–15 seconds), then retrieve results:

```bash
aws athena get-query-results \
  --query-execution-id QUERY_EXECUTION_ID \
  --region us-east-1
```

If the manual query succeeds but the Lambda-submitted query is failing, check:

- Whether the Lambda's IAM role (`bridge-actiongroup-role`) has `athena:StartQueryExecution` permission on the `blacksmith-trends` workgroup
- Whether the Lambda's result output location matches the one configured on the workgroup
- Lambda timeout configuration (currently 60 seconds; queries consistently taking more than 45 seconds will hit the Lambda timeout before Athena completes)

If the manual query also fails, the issue is in the Athena or Glue layer — proceed to Section 5.4.

### 5.4 Refresh the Glue Catalog If Schema Drifts

Schema drift occurs when the Parquet files written by the Lambda Processor contain columns or types that differ from the schema registered in the Glue Data Catalog. This produces Athena query errors like `HIVE_PARTITION_SCHEMA_MISMATCH` or `Cannot read value of type INT64 as STRING`.

**Step 1 — Identify the schema mismatch.**

Run the Athena query from Section 5.2 manually. If it fails with a schema-related error, compare the current Glue table schema with the actual Parquet file schema.

To inspect the Glue table schema:

```bash
aws glue get-table \
  --database-name blacksmith_fashion_trends \
  --name trend_parameters \
  --query 'Table.StorageDescriptor.Columns'
```

To inspect the Parquet schema of a recent file:

```bash
aws s3 cp s3://blacksmith-processed/YYYY-Www/PORTAL_ID/SAMPLE_FILE.parquet /tmp/sample.parquet
python3 -c "import pyarrow.parquet as pq; print(pq.read_schema('/tmp/sample.parquet'))"
```

**Step 2 — Update the Glue table schema.**

If a new column was added to the Parquet output, add it to the Glue table:

```bash
aws glue update-table \
  --database-name blacksmith_fashion_trends \
  --table-input '{
    "Name": "trend_parameters",
    "StorageDescriptor": {
      "Columns": [
        ... existing columns ...,
        {"Name": "new_column_name", "Type": "string"}
      ],
      "Location": "s3://blacksmith-processed/",
      "InputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat",
      "OutputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat",
      "SerdeInfo": {
        "SerializationLibrary": "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
      }
    }
  }'
```

For significant schema changes (column type changes or column removals), contact OneData before making updates — type changes can silently corrupt query results.

**Step 3 — Refresh partition registration.**

If partitions for the current week are missing (Athena returns zero rows even though Parquet files exist in S3), run the Glue Crawler:

```bash
aws glue start-crawler --name blacksmith-trends-crawler
```

Wait for the crawler to complete (typically 2–5 minutes):

```bash
aws glue get-crawler --name blacksmith-trends-crawler \
  --query 'Crawler.{State: State, LastCrawl: LastCrawl}'
```

Alternatively, if partition projection is configured on the Glue table, partitions are automatically generated from the configured pattern and no crawler run is needed. Verify partition projection is active with:

```bash
aws glue get-table \
  --database-name blacksmith_fashion_trends \
  --name trend_parameters \
  --query 'Table.Parameters' \
  | grep projection
```

If `projection.enabled = true` is present and Athena still cannot find data, the issue is with the Parquet file location or naming, not the Glue schema.

---

## 6. Cost Monitoring

### 6.1 Monthly Cost Breakdown by Service

The following table shows estimated monthly costs at the current scraping volume (approximately 5,000 images per week across all portals). Actual costs depend on image volume and Athena query frequency.

| Service | Estimated monthly cost | Primary cost driver |
|---|---|---|
| Amazon Bedrock (Nova Pro 2) | $40–$120 | Image count × tokens per invocation (~1,300 input + 90 output tokens per image) |
| Amazon ECS Fargate | $2–$5 | 8 tasks × ~2 hours per run × 4 runs/month × vCPU and memory rates |
| AWS Lambda | $1–$3 | ~10,000 invocations/month across Orchestrator, Processor, and Action Group |
| Amazon S3 | $5–$15 | Storage for raw images (lifecycle-limited to 365 days) and Parquet files |
| AWS Step Functions | $2–$5 | Standard Workflow state transitions (~5,000 images × ~5 transitions each) |
| Amazon Athena | $1–$5 | Bytes scanned; Parquet + partition pruning reduces effective scan volume by ~80% |
| AWS Glue | $1 | DPU-hours for weekly crawler run (if not using partition projection) |
| Amazon Bedrock Agent | $5–$15 | Nova Pro 2 tokens for agent reasoning traces per analyst session |
| NAT Gateway | $5–$10 | Data transfer for 8 Fargate tasks downloading portal images |
| **Total** | **$62–$179/month** | Scales with image volume; Bedrock is the dominant cost lever |

### 6.2 How to Check Actual Spend vs. Estimate

**AWS Cost Explorer — service-level breakdown**

```bash
aws ce get-cost-and-usage \
  --time-period Start=$(date -d "first day of last month" +%Y-%m-%d),End=$(date -d "first day of this month" +%Y-%m-%d) \
  --granularity MONTHLY \
  --metrics "UnblendedCost" \
  --group-by Type=SERVICE \
  --filter '{"Dimensions": {"Key": "REGION", "Values": ["us-east-1"]}}' \
  --query 'ResultsByTime[0].Groups[].{Service: Keys[0], Cost: Metrics.UnblendedCost.Amount}' \
  --output table
```

**Bedrock-specific cost breakdown**

Amazon Bedrock costs appear under the service name "Amazon Bedrock" in Cost Explorer. To see the token-level breakdown, enable Cost Allocation Tags and apply the tag `project=blacksmith-bridge` to all Lambda functions, ECS task definitions, and Step Functions state machines.

**AWS Budgets alert**

A monthly budget alert at $500 should be active (configured during deployment). Verify:

```bash
aws budgets describe-budgets \
  --account-id ACCOUNT_ID \
  --query 'Budgets[?BudgetName==`blacksmith-monthly`]'
```

If the budget alert is not configured, create one:

```bash
aws budgets create-budget \
  --account-id ACCOUNT_ID \
  --budget '{
    "BudgetName": "blacksmith-monthly",
    "BudgetLimit": {"Amount": "500", "Unit": "USD"},
    "TimeUnit": "MONTHLY",
    "BudgetType": "COST"
  }' \
  --notifications-with-subscribers '[{
    "Notification": {
      "NotificationType": "ACTUAL",
      "ComparisonOperator": "GREATER_THAN",
      "Threshold": 80,
      "ThresholdType": "PERCENTAGE"
    },
    "Subscribers": [{"SubscriptionType": "EMAIL", "Address": "ops@blacksmith.example.com"}]
  }]'
```

### 6.3 Cost Control Levers

The following knobs are available to reduce cost without changing pipeline behavior:

**Bedrock batch size (primary lever)**

The Step Functions Map state `MaxConcurrency` controls how many Bedrock calls run in parallel but does not affect total token cost. The total token cost is determined solely by image count. To reduce Bedrock costs:

- Reduce the number of scrape paths per portal (fewer pages scraped = fewer images). Edit the portal's `scrape_paths` configuration in the portal registry secret `blacksmith/portals/{portal}/credentials`.
- Increase the `content_hash` deduplication threshold in the scraper. Currently, images with identical SHA-256 hashes are skipped. Enabling near-duplicate detection (perceptual hashing) would eliminate visually similar images from multiple portal pages.
- Temporarily disable a low-value portal by setting `active: false` in the portal registry.

**S3 lifecycle policies**

Raw images transition to S3 Glacier Instant Retrieval after 90 days and are deleted after 365 days. If the 90-day transition is too long (costs for Standard storage are accumulating), reduce the transition threshold:

```bash
aws s3api put-bucket-lifecycle-configuration \
  --bucket blacksmith-raw-images \
  --lifecycle-configuration '{
    "Rules": [{
      "ID": "raw-images-lifecycle",
      "Status": "Enabled",
      "Filter": {"Prefix": "raw/"},
      "Transitions": [{"Days": 30, "StorageClass": "GLACIER_IR"}],
      "Expiration": {"Days": 180}
    }]
  }'
```

Processed Parquet files (the `blacksmith-processed` bucket) should not be aggressively lifecycled, as they are the primary analytical dataset. Keep at least 52 weeks (1 year) of Parquet data for trend comparisons.

**Athena workgroup query limits**

The `blacksmith-trends` workgroup has a 1 GB per-query data-scanned limit. If analysts are running broad, full-table queries that are inflating costs, reduce this limit to 512 MB and add the partition filters `WHERE week = 'YYYY-Www'` to all queries. Queries that exceed the limit fail immediately without scanning data, prompting the user to add filters.

**Lambda reserved concurrency**

If a runaway re-processing job starts invoking the Lambda Processor at full concurrency, set a reserved concurrency cap:

```bash
aws lambda put-function-concurrency \
  --function-name blacksmith-image-processor \
  --reserved-concurrent-executions 25
```

This caps Bedrock spending during unplanned runs. Remove or increase the cap before the next scheduled Monday run.

---

## 7. Log Locations

The following table lists all CloudWatch log groups used by the pipeline.

**Note on Lambda log group names:** CDK auto-generates Lambda log group names in the format `/aws/lambda/StackName-FunctionName-xxxx` unless an explicit name is set. In this deployment, explicit log group names are set in CDK via the `logGroup` prop on each Lambda function construct, which is why the names below are stable and human-readable. If you add a new Lambda function via CDK without setting a `logGroup` prop, the log group name will include a CDK-generated suffix — check the CloudWatch console or run `aws logs describe-log-groups --log-group-name-prefix /aws/lambda/` to find the actual name.

| Log group | Component | What it contains | Recommended retention |
|---|---|---|---|
| `/aws/lambda/blacksmith-orchestrator` | Lambda Orchestrator | ECS RunTask outcomes per portal, `task_count`, `week_id`, any IAM or Secrets Manager errors | 30 days |
| `/ecs/blacksmith-scraper` | ECS Fargate Scrapers | Playwright browser output, image download progress, S3 put confirmations, per-URL errors, exit codes; one log stream per task (`PORTAL_ID/scraper/TASK_ID`) | 30 days |
| `/aws/states/blacksmith-image-processor` | Step Functions State Machine | Execution input/output per state, Map state iteration details, retry events, terminal state transitions | 60 days |
| `/aws/lambda/blacksmith-image-processor` | Lambda Processor | Bedrock invocation request/response summaries, Parquet write confirmations, structured error envelopes with `image_key` and `error.code`; one log stream per Lambda instance | 60 days |
| `/aws/lambda/trend-query-action-lambda` | Action Group Lambda | Athena query IDs, SQL queries submitted, query execution times, result row counts, error codes returned to the agent | 30 days |
| `/aws/bedrock/agents` | Bedrock Agent | Agent reasoning traces, Action Group invocations, session IDs; enabled when `enable-trace` is passed to `invoke-agent` | 30 days |
| `/aws/glue/crawlers` | Glue Crawler | Crawler run summaries, tables updated, partition counts added, any schema inference errors | 14 days |

**Setting a retention policy on a log group (example for the Processor Lambda):**

```bash
aws logs put-retention-policy \
  --log-group-name /aws/lambda/blacksmith-image-processor \
  --retention-in-days 60
```

**Finding logs for a specific portal and week**

To find scraper logs for a specific portal and run, filter by log stream name:

```bash
aws logs filter-log-events \
  --log-group-name /ecs/blacksmith-scraper \
  --log-stream-name-prefix "PORTAL_ID/scraper/" \
  --start-time $(date -d "YYYY-MM-DD 06:00:00 UTC" +%s000) \
  --filter-pattern "images_scraped" \
  --query 'events[].message'
```

**Finding logs for a specific image**

To trace a specific image through the full pipeline, search across log groups using the `image_id` or `execution_id` value (e.g., `zara_2026-W28_mujer_abc123`):

```bash
aws logs filter-log-events \
  --log-group-name /aws/lambda/blacksmith-image-processor \
  --filter-pattern "zara_2026-W28_mujer_abc123" \
  --query 'events[].message'
```

---

## 8. Escalation Path

### 8.1 When to Escalate to OneData

Escalate to the OneData implementation team when:

- A scraping failure cannot be resolved by user-agent rotation, delay tuning, or selector update within 2 business days. This includes confirmed IP blocks requiring proxy infrastructure.
- Bedrock throttling persists across 2 or more consecutive weekly runs after reducing `MaxConcurrency` to 10.
- The Lambda Processor is returning `PROCESSOR_VALIDATION_ERROR` for more than 10% of images in a run, indicating a systemic prompt issue.
- Glue schema drift requires a column type change or structural schema update to the `trend_parameters` table.
- A new portal needs to be added to the pipeline (requires new scraper container code, selector configuration, and portal registry entry).
- Any IAM permission error (`AccessDeniedException`) that prevents a component from accessing S3, Bedrock, or Secrets Manager.
- Any VPC or network infrastructure issue affecting Fargate task connectivity (NAT Gateway failures, security group changes).
- The Bedrock Agent ID or alias needs to be updated (agent re-deployment after prompt change).
- Cost has exceeded the $500/month budget threshold and the source of the spike is not obvious from Cost Explorer.

### 8.2 Infrastructure Changes

Any AWS resource change — adding environment variables, modifying ECS task definitions, updating Glue table schemas, adjusting Lambda configuration, or changing EventBridge schedules — must go through CDK (`cdk deploy`), not the AWS console. Applying changes directly in the console causes configuration drift: the CDK-managed CloudFormation stack will overwrite console changes on the next deploy, silently reverting the intended fix.

The standard workflow for any infrastructure change is:

1. Edit the relevant CDK stack TypeScript file.
2. Run `cdk diff <StackName>` to preview the changeset.
3. Run `cdk deploy <StackName>` to apply.

If a console change has already been made in an emergency, document it immediately and open a task to propagate it into the CDK source before the next scheduled deploy.

### 8.3 What Information to Include in an Escalation

Before contacting OneData, collect the following information. Include it in the escalation message or ticket to avoid diagnostic back-and-forth.

**For scraping failures:**

- Affected portal(s) and week ID
- Container exit code and the last 20 log lines from `/ecs/blacksmith-scraper` for the failed task
- The `stopCode` from `ecs describe-tasks`
- Steps already attempted (user-agent values tried, delay values used)

**For processing failures:**

- Number of failed Step Functions executions
- The `error.code` and `error.details` fields from the failed execution (from `describe-execution` output)
- A list of up to 10 affected `image_key` values
- Whether re-processing individual images manually succeeded or also failed

**For query/agent failures:**

- The natural-language query that triggered the failure
- The Athena query ID logged by the Action Group Lambda (from CloudWatch Logs)
- The error from `get-query-execution` for that query ID
- Whether a manually constructed equivalent Athena query succeeds or fails

**For cost anomalies:**

- The AWS Cost Explorer screenshot or CSV for the current month broken down by service
- The specific service or dimension showing the unexpected spend
- Whether any unplanned re-runs or load tests occurred during the billing period

### 8.4 OneData Contact Information

| Contact method | Details |
|---|---|
| Primary email | onedata-support@onedata.example.com |
| Ticket system | Use the `blacksmith-bridge` project tag in the shared issue tracker |
| Emergency (pipeline down) | Contact the OneData project lead directly; do not wait for ticket response |

Include `[BLACKSMITH-BRIDGE]` in the subject line of all escalation emails so they are routed to the correct support queue.

---

*Document prepared for Blacksmith Research — BRIDGE Program. Operations and maintenance procedures reflect the architecture described in `docs/architecture/solution-architecture.md` version 1.0.*
