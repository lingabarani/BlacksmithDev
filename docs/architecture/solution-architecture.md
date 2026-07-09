# Solution Architecture: Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics  
**Client:** Blacksmith Research 
**AWS Region:** us-east-1   
**Document Version:** 1.0   
**Date:** July 9, 2026

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [System Overview](#2-system-overview)
3. [Architecture Diagram](#3-architecture-diagram)
4. [Component Descriptions](#4-component-descriptions)
5. [Data Flow](#5-data-flow)
6. [Security Architecture](#6-security-architecture)
7. [Scalability & Cost](#7-scalability--cost)
8. [Deployment Phases](#8-deployment-phases)
9. [CDK Stack Structure](#9-cdk-stack-structure)

---

## 1. Executive Summary

The Blacksmith Fashion Trends Bridge is a fully serverless, event-driven analytics pipeline on AWS that delivers weekly trend intelligence from eight major fashion portals. The system automatically scrapes catalog images, applies multimodal generative AI analysis via Amazon Bedrock (Nova Pro 2) to extract structured trend parameters from each image, and persists results in an S3-based Parquet data lake queryable through Athena. A Bedrock Agent with a natural-language interface sits at the front of the data tier, enabling analysts to ask free-form trend questions without writing SQL. The architecture is composed of four loosely coupled serverless layers — Ingestion, Processing, Data, and Conversational — each independently scalable and aligned to AWS-managed services, eliminating the need for persistent infrastructure management while providing predictable, usage-based cost characteristics.

---

## 2. System Overview

The pipeline is organized into four architectural layers that data traverses sequentially from raw image ingestion through structured storage to conversational retrieval.

### Ingestion Layer

A weekly EventBridge Scheduler rule fires a Lambda Orchestrator function that fans out one ECS Fargate scraping task per fashion portal. Each Fargate task runs a headless Playwright browser container, navigates the assigned portal, downloads catalog images and product metadata, and deposits the raw artifacts into a partitioned S3 prefix. Fargate is chosen here deliberately: headless browser workloads exceed Lambda's 15-minute execution limit and 10 GB memory ceiling, making container-based compute the appropriate fit.

### Processing Layer

Each S3 object arrival in the raw-images prefix fires an S3 event notification that triggers a Step Functions state machine. The state machine iterates over newly ingested images, invoking a Lambda Processor function for each one. The processor calls Amazon Bedrock (Nova Pro 2) with a multimodal prompt that includes the image bytes and instructs the model to extract three fashion trend parameters per image. Structured responses are accumulated and written to the data layer.

### Data Layer

Processed trend results land in S3 as Parquet files, partitioned by ingestion week and product category to support efficient, predicate-pushed Athena queries. An AWS Glue Data Catalog database holds the table definitions and schema, providing a metastore that Athena uses to plan queries without requiring a running database server.

### Conversational Layer

A Bedrock Agent orchestrates natural-language trend queries from analysts. The agent is configured with an Action Group that invokes a Lambda function to run parameterized Athena queries against the Glue-cataloged Parquet tables. The agent translates freeform questions (e.g., "What colors dominated womenswear across fast-fashion portals last month?") into structured Athena SQL calls, collects results, and synthesizes a narrative response.

### Security Foundation

IAM roles follow least-privilege patterns at each layer boundary. Secrets Manager holds portal credentials and any API keys. Where network isolation is warranted, Fargate tasks and sensitive Lambda functions run inside a VPC with private subnets, using VPC endpoints to reach S3, Bedrock, and Secrets Manager without traversing the public internet.

---

## 3. Architecture Diagram

```
                         ┌──────────────────────────────┐
                         │  AWS CDK v2 (TypeScript)     │
                         │  cdk deploy → CloudFormation │
                         │  Docker images → ECR (auto)  │
                         └──────────────┬───────────────┘
                                        │ deploys
                                        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          INGESTION LAYER                                    │
│                                                                             │
│  ┌──────────────────┐     ┌──────────────────────────────────┐             │
│  │  EventBridge     │────▶│  Lambda Orchestrator             │             │
│  │  Scheduler       │     │  (Docker / ECR)                  │             │
│  │  (weekly cron)   │     │  DockerImageFunction             │             │
│  └──────────────────┘     └────────────────┬─────────────────┘             │
│                                            │  launches one task per portal │
│              ┌─────────────────────────────┼──────────────────────────┐    │
│              ▼                             ▼                          ▼    │
│    ┌──────────────────┐ ┌──────────────────┐             ┌──────────────────┐   │
│    │ ECS Fargate      │ │ ECS Fargate      │    ...      │ ECS Fargate      │   │
│    │ Scraper: ASOS    │ │ Scraper: Revolve │             │ Scraper: Shein   │   │
│    │ (Playwright)     │ │ (Playwright)     │             │ (Playwright)     │   │
│    └────────┬─────────┘ └────────┬─────────┘             └────────┬─────────┘   │
│             └───────────────────┬┘──────────────────────────────┘          │
│                                 ▼                                           │
│                    ┌────────────────────────┐                               │
│                    │  S3 Raw Images Bucket  │                               │
│                    │  raw-images/           │                               │
│                    │  {week}/{portal}/      │                               │
│                    │  {category}/           │                               │
│                    └────────────┬───────────┘                               │
└────────────────────────────────┼────────────────────────────────────────┘
                                 │  S3 Event Notification
                                 ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          PROCESSING LAYER                                   │
│                                                                             │
│                    ┌────────────────────────┐                               │
│                    │  Step Functions        │                               │
│                    │  State Machine         │                               │
│                    │  (per-image iterator)  │                               │
│                    └────────────┬───────────┘                               │
│                                 │  for each image                           │
│                                 ▼                                           │
│                    ┌────────────────────────────────┐                       │
│                    │  Lambda Processor              │                       │
│                    │  (Docker / ECR)                │                       │
│                    │  DockerImageFunction           │                       │
│                    └────────────┬───────────────────┘                       │
│                                 │  multimodal prompt + image bytes          │
│                                 ▼                                           │
│                    ┌────────────────────────┐                               │
│                    │  Amazon Bedrock        │                               │
│                    │  Nova Pro 2            │                               │
│                    │  (visual analysis)     │                               │
│                    └────────────┬───────────┘                               │
│                                 │  3 trend parameters extracted             │
└────────────────────────────────┼────────────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                             DATA LAYER                                      │
│                                                                             │
│                    ┌────────────────────────┐                               │
│                    │  S3 Processed Bucket   │                               │
│                    │  Parquet files         │                               │
│                    │  partitioned by        │                               │
│                    │  week / category       │                               │
│                    └────────────┬───────────┘                               │
│                                 │  table registration                       │
│                                 ▼                                           │
│                    ┌────────────────────────┐                               │
│                    │  AWS Glue Data Catalog │                               │
│                    │  (table definitions,   │                               │
│                    │   schema, partitions)  │                               │
│                    └────────────┬───────────┘                               │
│                                 │  SQL query engine                         │
│                                 ▼                                           │
│                    ┌────────────────────────┐                               │
│                    │  Amazon Athena         │                               │
│                    │  (serverless SQL)      │                               │
│                    └────────────┬───────────┘                               │
└────────────────────────────────┼────────────────────────────────────────┘
                                 │  query results
                                 ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                       CONVERSATIONAL LAYER                                  │
│                                                                             │
│  ┌──────────────────┐     ┌──────────────────┐     ┌──────────────────────┐│
│  │  User / Analyst  │────▶│  Bedrock Agent   │────▶│  Action Group Lambda ││
│  │  (NL question)   │◀────│  (reasoning +    │◀────│  (Docker / ECR)      ││
│  │                  │     │   synthesis)      │     │  DockerImageFunction ││
│  └──────────────────┘     └──────────────────┘     └──────────────────────┘│
└─────────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────────┐
│                         SECURITY FOUNDATION                                 │
│  IAM Roles (least-privilege, CDK grants)  │  Secrets Manager               │
│  VPC + Private Subnets (Fargate, Lambda)  │  VPC Endpoints (S3/Bedrock)    │
│  cdk-nag security checks (pre-deploy)     │  ECR (one repo per Lambda)     │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Component Descriptions

### 4.1 EventBridge Scheduler

| Attribute | Detail |
|---|---|
| **Purpose** | Initiates the weekly ingestion cycle |
| **AWS Service** | Amazon EventBridge Scheduler |
| **Schedule Expression** | `cron(0 6 ? * MON *)` — every Monday at 06:00 UTC |
| **Target** | Lambda Orchestrator function (via IAM execution role) |
| **Key Configuration** | Flexible time window of ±15 minutes to reduce thundering-herd pressure; dead-letter queue (SQS) for missed executions |

### 4.2 Lambda Orchestrator

| Attribute | Detail |
|---|---|
| **Purpose** | Reads the portal registry and launches one Fargate scraping task per portal |
| **AWS Service** | AWS Lambda |
| **Packaging** | Docker image via `lambda.DockerImageFunction` |
| **Image Source** | `lambda.DockerImageCode.fromImageAsset('./src/lambdas/lambda-orchestrator')` |
| **Dockerfile** | `./src/lambdas/lambda-orchestrator/Dockerfile` |
| **ECR Repository** | Dedicated ECR private repository (`lambda-orchestrator`); created by CDK and pushed automatically on `cdk deploy` |
| **Memory / Timeout** | 256 MB / 5 minutes |
| **Key Configuration** | Reads portal configuration (URLs, login credentials references) from Secrets Manager; calls `ecs:RunTask` for each of the 8 portals; passes portal name, seed URL, and S3 output prefix as container environment overrides |

### 4.3 ECS Fargate Scrapers (× 8)

| Attribute | Detail |
|---|---|
| **Purpose** | Navigate each fashion portal, download catalog images and metadata, write artifacts to S3 |
| **AWS Service** | Amazon ECS on AWS Fargate |
| **Container Image** | Custom Python container with Playwright + Chromium, stored in ECR |
| **CPU / Memory** | 1 vCPU / 2 GB per task (configurable per portal's page weight) |
| **Concurrency** | All 8 tasks launched in parallel by the Orchestrator |
| **Output** | Raw JPEG/PNG images and a JSON metadata sidecar per image, written to `s3://bucket/raw-images/{week}/{portal}/{category}/` |
| **Key Configuration** | Task role grants `s3:PutObject` on the raw-images prefix only; Secrets Manager references injected at task launch for portals requiring authentication; tasks run in private VPC subnets with NAT Gateway egress |

### 4.4 S3 Raw Images Bucket

| Attribute | Detail |
|---|---|
| **Purpose** | Durable, event-source storage for scraped artifacts |
| **AWS Service** | Amazon S3 |
| **Prefix Structure** | `raw-images/{YYYY-Www}/{portal}/{category}/{filename}` |
| **Event Notification** | `s3:ObjectCreated:*` on the `raw-images/` prefix triggers Step Functions execution |
| **Lifecycle Policy** | Raw images transitioned to S3 Glacier Instant Retrieval after 90 days; deleted after 365 days to control storage costs |
| **Key Configuration** | Versioning enabled; server-side encryption with AWS KMS (SSE-KMS); bucket policy blocks public access |

### 4.5 Step Functions State Machine

| Attribute | Detail |
|---|---|
| **Purpose** | Orchestrates per-image analysis with retry logic, error handling, and parallelism control |
| **AWS Service** | AWS Step Functions (Standard Workflow) |
| **Trigger** | S3 event notification via EventBridge Pipes |
| **State Machine Logic** | Map state iterates over a batch of new S3 keys; each iteration invokes the Lambda Processor; failed states captured to a DLQ-equivalent error branch for manual review |
| **Concurrency** | `MaxConcurrency` set to 20 to throttle Bedrock API calls within service quota |
| **Key Configuration** | Express Workflows considered but Standard chosen for execution history visibility during initial phases; retry configuration uses exponential backoff for Bedrock throttling errors |

### 4.6 Lambda Processor

| Attribute | Detail |
|---|---|
| **Purpose** | Fetches an image from S3, constructs a multimodal prompt, calls Bedrock, parses the structured response, and writes a Parquet record to S3 |
| **AWS Service** | AWS Lambda |
| **Packaging** | Docker image via `lambda.DockerImageFunction` |
| **Image Source** | `lambda.DockerImageCode.fromImageAsset('./src/lambdas/image-processor')` |
| **Dockerfile** | `./src/lambdas/image-processor/Dockerfile` |
| **ECR Repository** | Dedicated ECR private repository (`image-processor`); created by CDK and pushed automatically on `cdk deploy` |
| **Runtime** | Python 3.12 with `boto3`, `pyarrow` (installed in Docker image) |
| **Memory / Timeout** | 1024 MB / 3 minutes |
| **Prompt Strategy** | System prompt defines the three target trend parameters (e.g., dominant color palette, silhouette type, stylistic category); image bytes encoded as Base64 and passed in the `image` content block of the Nova Pro 2 multimodal API |
| **Output** | Single-row Parquet file written to `s3://bucket/processed/{YYYY-Www}/{category}/{uuid}.parquet`; schema: `portal`, `week`, `category`, `image_key`, `param_1`, `param_2`, `param_3`, `confidence`, `processed_at` |

### 4.7 Amazon Bedrock — Nova Pro 2

| Attribute | Detail |
|---|---|
| **Purpose** | Multimodal foundation model for visual trend parameter extraction |
| **AWS Service** | Amazon Bedrock (on-demand inference) |
| **Model ID** | `amazon.nova-pro-v2:0` |
| **Input** | System prompt + user message containing image bytes and structured extraction instructions |
| **Output** | JSON-structured response with three labeled trend parameters and a confidence indicator |
| **Key Configuration** | Temperature set to 0.2 for deterministic extraction; `max_tokens` capped at 512 (response is structured JSON, not prose); invoked via `bedrock-runtime:InvokeModel` |

### 4.8 S3 Processed Bucket (Parquet)

| Attribute | Detail |
|---|---|
| **Purpose** | Queryable, columnar storage for structured trend data |
| **AWS Service** | Amazon S3 |
| **Format** | Apache Parquet with Snappy compression |
| **Partition Scheme** | Hive-style partitioning: `year=YYYY/week=Www/category={category}/` enabling Athena partition pruning |
| **Key Configuration** | Separate bucket from raw images; SSE-KMS encryption; Glue partition projection enabled to avoid `MSCK REPAIR TABLE` on every load |

### 4.9 AWS Glue Data Catalog

| Attribute | Detail |
|---|---|
| **Purpose** | Central metastore providing table definitions and schema to Athena |
| **AWS Service** | AWS Glue Data Catalog |
| **Database** | `blacksmith_fashion_trends` |
| **Table** | `trend_parameters` — schema-on-read over the Parquet prefix |
| **Partition Registration** | AWS Glue Crawler runs weekly after Step Functions completes, or partition projection is configured on the table to avoid crawler dependency |
| **Key Configuration** | Table properties set with `TBLPROPERTIES ('has_encrypted_data'='false', 'parquet.compression'='SNAPPY')` |

### 4.10 Amazon Athena

| Attribute | Detail |
|---|---|
| **Purpose** | Serverless SQL query engine over the Parquet data lake |
| **AWS Service** | Amazon Athena (Engine version 3) |
| **Workgroup** | Dedicated `blacksmith-trends` workgroup with per-query data-scanned limit (1 GB) and result location `s3://bucket/athena-results/` |
| **Key Configuration** | Query result reuse enabled (24-hour TTL) to reduce repeated scans for identical analytical queries; used both by the Action Group Lambda and by direct analyst access |

### 4.11 Bedrock Agent

| Attribute | Detail |
|---|---|
| **Purpose** | Conversational interface that interprets natural-language trend queries and synthesizes answers from Athena data |
| **AWS Service** | Amazon Bedrock Agents |
| **Foundation Model** | Amazon Nova Pro 2 (same model family as the processing layer) |
| **Action Group** | One Action Group named `TrendQueryActionGroup`, backed by a Lambda function and an OpenAPI schema describing available query operations |
| **Session Handling** | Multi-turn sessions supported; session context maintained in Bedrock Agent's managed state |
| **Key Configuration** | Agent instruction prompt describes available data schema, portal names, date range, and trend parameter semantics so the agent can generate accurate Athena queries |

### 4.12 Action Group Lambda

| Attribute | Detail |
|---|---|
| **Purpose** | Executes parameterized Athena queries on behalf of the Bedrock Agent and returns formatted result sets |
| **AWS Service** | AWS Lambda |
| **Packaging** | Docker image via `lambda.DockerImageFunction` |
| **Image Source** | `lambda.DockerImageCode.fromImageAsset('./src/lambdas/action-group')` |
| **Dockerfile** | `./src/lambdas/action-group/Dockerfile` |
| **ECR Repository** | Dedicated ECR private repository (`action-group`); created by CDK and pushed automatically on `cdk deploy` |
| **Memory / Timeout** | 512 MB / 60 seconds |
| **Operations Exposed** | `query_trends(week, portal, category, limit)`, `compare_portals(week, param, portals[])`, `trend_over_time(portal, param, start_week, end_week)` |
| **Key Configuration** | Uses Athena's StartQueryExecution / GetQueryResults pattern with polling; results truncated to 100 rows maximum before returning to the agent |

### 4.13 Amazon ECR Repositories

One private ECR repository is provisioned per Lambda function. CDK creates each repository as part of the relevant stack and automatically builds, tags, and pushes the Docker image to ECR during `cdk deploy` using the `lambda.DockerImageCode.fromImageAsset()` construct.

| Repository Name | Lambda Function | Owning Stack |
|---|---|---|
| `lambda-orchestrator` | Lambda Orchestrator (§4.2) | IngestionStack |
| `image-processor` | Lambda Processor (§4.6) | ProcessingStack |
| `action-group` | Action Group Lambda (§4.12) | ConversationalStack |

All repositories have image scanning on push enabled and are accessible only from within the account via resource-based policies. The ECS Fargate scraper images are stored in a separate ECR repository (`fargate-scraper`) managed in the IngestionStack alongside the Fargate task definitions.

### 4.14 Infrastructure as Code — AWS CDK v2

All AWS resources in this architecture are defined and deployed using **AWS CDK v2 in TypeScript**. The CDK application is split into focused, independently deployable stacks to limit blast radius during updates and to enable clear separation of concerns. See [Section 9](#9-cdk-stack-structure) for the full stack breakdown.

Key CDK conventions used throughout the project:

| Convention | Detail |
|---|---|
| **IaC Tool** | AWS CDK v2 (TypeScript) |
| **Deployment Command** | `cdk deploy --all` (or per-stack: `cdk deploy IngestionStack`) |
| **Lambda Packaging** | All Lambda functions use `lambda.DockerImageFunction` — no zip-based deployments |
| **Docker Image Push** | CDK builds and pushes images to ECR automatically as part of `cdk deploy` via `lambda.DockerImageCode.fromImageAsset()` |
| **Security Checks** | `cdk-nag` is applied to all stacks; the CDK app will fail synthesis if nag rules are violated |
| **IAM Grants** | Least-privilege permissions are wired using CDK high-level grant methods (e.g., `bucket.grantRead(lambdaFn)`, `secret.grantRead(taskRole)`) rather than manually authored policy documents |

---

## 5. Data Flow

The following steps describe the complete end-to-end journey of data from trigger to conversational response.

**Step 1 — Weekly Schedule Trigger**
Every Monday at 06:00 UTC, the EventBridge Scheduler rule fires and invokes the Lambda Orchestrator function. The event payload contains a timestamp used to compute the ISO week identifier (`YYYY-Www`) that will partition all artifacts for this ingestion run.

**Step 2 — Parallel Scraper Launch**
The Lambda Orchestrator reads the portal registry (8 entries) from its configuration and issues 8 parallel `ecs:RunTask` calls. Each call targets the shared Fargate task definition but overrides three container environment variables: `PORTAL_NAME`, `SEED_URL`, and `S3_OUTPUT_PREFIX`. All 8 tasks start concurrently within the same ECS cluster; the Orchestrator function does not wait for them to complete.

**Step 3 — Portal Scraping and S3 Deposit**
Each Fargate container launches a Playwright-controlled Chromium browser, navigates the assigned portal, handles any required authentication using credentials fetched from Secrets Manager, and crawls catalog pages. For each product item encountered, the scraper downloads the primary catalog image and writes a JSON metadata sidecar. Both files land in `s3://bucket/raw-images/{week}/{portal}/{category}/`, where `category` is derived from the portal's navigation taxonomy (e.g., `womens-dresses`, `mens-outerwear`).

**Step 4 — S3 Event Triggers Processing Pipeline**
Each `s3:ObjectCreated` event on the raw-images prefix is routed through EventBridge Pipes to the Step Functions state machine. To avoid launching one state machine execution per image file (potentially thousands), EventBridge Pipes is configured with a batching window of 5 minutes, accumulating S3 event records into a single execution payload that the state machine's Map state then iterates over.

**Step 5 — Step Functions Orchestrates Per-Image Analysis**
The Step Functions state machine receives the batched list of new S3 object keys. A Map state with `MaxConcurrency: 20` iterates over each key, invoking the Lambda Processor function once per image. The state machine handles retries (exponential backoff, 3 attempts) for Bedrock throttling errors and routes unrecoverable failures to a dedicated error-logging state that writes failure records to a separate S3 prefix for operational review.

**Step 6 — Bedrock Visual Analysis**
Within the Lambda Processor, the image bytes are fetched from S3 using a presigned read, Base64-encoded, and included as an image content block in the Nova Pro 2 API request. The system prompt instructs the model to respond in a structured JSON format containing exactly three trend parameter fields. The Lambda parses the JSON response, applies a schema validation step, and constructs an in-memory Parquet row.

**Step 7 — Parquet Write to Processed Bucket**
The Lambda Processor writes the single-row Parquet record (or a micro-batch if the Map state is configured for batched Lambda invocations) to `s3://bucket/processed/year={YYYY}/week={Www}/category={category}/{uuid}.parquet`. After all Map iterations complete, a terminal Step Functions state invokes the Glue Crawler (or triggers a partition registration call) to make the new data immediately queryable.

**Step 8 — Conversational Query**
An analyst opens a session with the Bedrock Agent and poses a natural-language question. The agent's reasoning loop determines that the `TrendQueryActionGroup` can satisfy the request, constructs an API call to the Action Group Lambda with appropriate parameters (portal, week range, trend parameter name), and receives back a JSON result set from Athena. The agent synthesizes a natural-language response incorporating the data, which is returned to the analyst. Multi-turn follow-up questions maintain session context, allowing the agent to refine queries without the analyst re-stating context.

---

## 6. Security Architecture

### 6.1 IAM Roles and Least-Privilege Boundaries

Each compute component operates under a dedicated IAM role scoped to exactly the permissions it requires. No role grants cross-layer permissions beyond what is necessary. IAM roles are defined inline within CDK constructs and permissions are wired using CDK's built-in high-level grant methods (e.g., `bucket.grantRead(lambdaFn)`, `bucket.grantPut(taskRole)`, `secret.grantRead(orchestratorFn)`) to enforce least-privilege without hand-authoring policy JSON.

| Component | IAM Role | Key Permissions |
|---|---|---|
| EventBridge Scheduler | `bridge-scheduler-role` | `lambda:InvokeFunction` on Orchestrator only |
| Lambda Orchestrator | `bridge-orchestrator-role` | `ecs:RunTask`, `iam:PassRole` (Fargate task role), `secretsmanager:GetSecretValue` (portal config) |
| ECS Fargate Task | `bridge-scraper-task-role` | `s3:PutObject` on `raw-images/` prefix, `secretsmanager:GetSecretValue` on portal credential secrets |
| Step Functions | `bridge-sfn-role` | `lambda:InvokeFunction` on Processor Lambda, `states:StartExecution` (self, for child executions) |
| Lambda Processor | `bridge-processor-role` | `s3:GetObject` on `raw-images/` prefix, `s3:PutObject` on `processed/` prefix, `bedrock:InvokeModel` on Nova Pro 2 model ARN, `glue:CreatePartition`, `glue:BatchCreatePartition` |
| Glue Crawler | `bridge-glue-crawler-role` | `s3:GetObject`/`s3:ListBucket` on `processed/` prefix, `glue:*` on the `blacksmith_fashion_trends` database |
| Athena Workgroup | `bridge-athena-role` (analyst users) | `athena:StartQueryExecution`, `glue:GetTable`, `s3:GetObject` on `processed/`, `s3:PutObject` on `athena-results/` |
| Bedrock Agent | `bridge-agent-role` | `bedrock:InvokeModel`, `lambda:InvokeFunction` on Action Group Lambda |
| Action Group Lambda | `bridge-actiongroup-role` | `athena:StartQueryExecution`, `athena:GetQueryExecution`, `athena:GetQueryResults`, `glue:GetTable`, `s3:GetObject` on `processed/` and `athena-results/` |

### 6.2 Secrets Manager

Portal credentials (login usernames, passwords, session tokens, and API keys where applicable) are stored as individual Secrets Manager secrets. Secret names follow the pattern `blacksmith/portals/{portal-name}/credentials`. Automatic rotation is configured where portal API credentials support programmatic rotation; static web credentials are reviewed quarterly.

The Lambda Orchestrator and Fargate scraper tasks fetch secrets at runtime using the Secrets Manager SDK. Secrets are never passed as plaintext in environment variables or CloudFormation parameters.

### 6.3 VPC Placement and Network Isolation

Fargate scraping tasks and the Lambda Processor function run in private subnets within a dedicated VPC. Outbound internet access for scrapers is routed through a NAT Gateway, enabling portal access without assigning public IPs to task ENIs.

S3, Bedrock, Secrets Manager, ECR, CloudWatch, and Step Functions are all accessed via VPC Gateway or Interface Endpoints, ensuring that data in transit between compute and AWS services does not leave the AWS network backbone.

| VPC Endpoint | Type | Services |
|---|---|---|
| S3 Gateway Endpoint | Gateway | Amazon S3 (both raw and processed buckets) |
| Bedrock Interface Endpoint | Interface | `bedrock-runtime.us-east-1.amazonaws.com` |
| Secrets Manager Interface Endpoint | Interface | `secretsmanager.us-east-1.amazonaws.com` |
| ECR Interface Endpoints | Interface | `ecr.api`, `ecr.dkr` |
| CloudWatch Logs Interface Endpoint | Interface | `logs.us-east-1.amazonaws.com` |

Security groups for Fargate tasks allow no inbound traffic and restrict outbound to HTTPS (443) only.

### 6.4 Encryption

All S3 buckets use SSE-KMS with a CMK managed in AWS KMS. The CMK's key policy grants encrypt/decrypt access only to the relevant component IAM roles. CloudWatch Logs groups are encrypted with the same CMK. Data in transit is protected by TLS 1.2+ enforced on all S3 bucket policies via the `aws:SecureTransport` condition key.

### 6.5 Audit and Monitoring

AWS CloudTrail is enabled in all regions with S3 data event logging on the raw and processed buckets, providing a complete audit trail of all GetObject and PutObject operations. CloudWatch Alarms monitor Step Functions execution failure rates, Lambda error rates, and Bedrock throttling events, with SNS notifications routed to the operations team.

### 6.6 CDK Security Checks (cdk-nag)

The CDK application integrates `cdk-nag` with the AWS Solutions ruleset applied to every stack. `cdk-nag` runs at CDK synthesis time and will **fail the build** if any of the following conditions are detected:

- S3 buckets without server-side encryption or access logging
- Lambda functions without reserved concurrency or tracing
- IAM policies with wildcards on actions or resources
- Security groups with unrestricted ingress or egress
- Missing VPC placement for sensitive compute resources

Intentional rule suppressions are documented inline in the CDK code with a justification comment, making security trade-offs explicit and auditable in source control rather than hidden in console configuration.

---

## 7. Scalability & Cost

### 7.1 Serverless Scaling Characteristics

The architecture contains no permanently running servers. Each layer scales independently in response to load:

- **EventBridge Scheduler** — single trigger event; no scaling concern.
- **Lambda Orchestrator** — single invocation per week; scales trivially.
- **ECS Fargate Scrapers** — the portal count (currently 8) directly determines task count. Adding a new portal requires one additional `RunTask` call. Fargate scales to the configured vCPU/memory per task with no cluster capacity planning required.
- **Step Functions** — Standard Workflows support up to 2,000 concurrent state machine executions per account. Map state concurrency is intentionally capped at 20 to stay within Bedrock's default `InvokeModel` rate limits (100 RPM for Nova Pro 2 in us-east-1).
- **Lambda Processor** — Lambda scales concurrency automatically. The Step Functions `MaxConcurrency` setting acts as the effective throttle, keeping Lambda and Bedrock concurrency aligned.
- **Amazon Bedrock** — On-demand inference for Nova Pro 2 scales within regional quotas. If ingestion volume grows materially, Provisioned Throughput units can be reserved to guarantee consistent latency.
- **Athena** — Fully serverless; query parallelism scales automatically. Workgroup data-scanned limits protect against accidental full-table scans by misconfigured queries.
- **Bedrock Agent** — Session-based, scales with concurrent analyst sessions; no configuration required.

### 7.2 Parquet Partitioning Strategy

Parquet files in the processed bucket use Hive-style partition keys: `year=YYYY/week=Www/category={category}/`. This scheme is chosen to align with the primary query patterns:

- Trend analysis for a specific week (prunes all other week partitions)
- Cross-portal comparison within a week (prunes by week, then reads all portals)
- Trend evolution over time for a category (prunes by category + week range)

Partition projection is configured on the Glue table for the `year`, `week`, and `category` dimensions. This eliminates the need to run `MSCK REPAIR TABLE` or a Glue Crawler after each load; Athena generates the partition list mathematically from the configured range and pattern, reducing both cost and query startup latency.

### 7.3 Cost Controls

| Mechanism | Control |
|---|---|
| Athena workgroup query limit | 1 GB max data scanned per query — prevents runaway full-table scans |
| Step Functions MaxConcurrency | Caps Bedrock API calls at 20 concurrent → predictable cost per ingestion cycle |
| S3 Lifecycle policy | Raw images to Glacier after 90 days, deleted after 365 days |
| Parquet + Snappy compression | Reduces S3 storage size and Athena bytes-scanned charges by 60–80% vs. JSON |
| Lambda reserved concurrency | Optional ceiling can be set on the Processor Lambda to cap Bedrock spend during unexpected re-runs |
| AWS Budgets alert | Monthly budget alert at $500 with SNS notification to flag cost anomalies before they accumulate |

### 7.4 Estimated Cost Profile

The following estimates are indicative and based on us-east-1 pricing at time of writing.

| Component | Estimated Monthly Cost | Notes |
|---|---|---|
| ECS Fargate | $2–5 | 8 tasks × ~2 hours/week × 4 weeks |
| Lambda (Orchestrator + Processor) | $1–3 | ~10,000 invocations/month |
| Amazon Bedrock (Nova Pro 2) | $40–120 | Depends on image count and token usage; ~5,000 images/week at ~300 tokens/call |
| S3 Storage | $5–15 | Raw images + Parquet; lifecycle policy limits accumulation |
| Step Functions | $2–5 | Standard Workflow state transitions |
| Athena | $1–5 | Per-TB query pricing; Parquet compression reduces effective scan volume |
| Glue Catalog | $1 | DPU-hours for crawler runs |
| Bedrock Agent | $5–15 | Nova Pro 2 tokens for agent reasoning traces |
| **Total** | **~$57–169/month** | Scales with image volume; primary lever is Bedrock token cost |

---

## 8. Deployment Phases

The project is delivered in five sequential phases over seven weeks, each producing a concrete architectural milestone.

### Phase 1 — Architecture Design (Week 1 | 20 hours)

**Deliverables:**
- This solution architecture document
- AWS account baseline: VPC, subnets, security groups, VPC endpoints, KMS CMK, S3 bucket creation with encryption and lifecycle policies
- IAM roles and policies for all components (pre-provisioned before compute resources are built)
- Secrets Manager secret structure and naming conventions established
- ECR repository created for scraper container images

**Architecture Milestone:** AWS environment is fully configured and ready to receive application code. All IAM trust relationships and permission boundaries are in place.

### Phase 2 — Ingestion Pipeline (Weeks 2–3 | 35 hours)

**Deliverables:**
- Playwright-based scraper container image built and pushed to ECR for each of the 8 portals
- ECS Fargate task definition and cluster configured
- Lambda Orchestrator function implemented and tested
- EventBridge Scheduler rule configured (initially set to manual/test invocation)
- S3 raw-images bucket event notifications wired to EventBridge Pipes
- End-to-end ingestion validated: scheduler fires → Fargate tasks complete → images in S3

**Architecture Milestone:** Raw image data arrives in S3 on schedule. Processing pipeline trigger fires correctly.

### Phase 3 — Processing Pipeline (Weeks 3–5 | 35 hours)

**Deliverables:**
- Step Functions state machine definition (Map state, retry logic, error handling)
- Lambda Processor function with Bedrock Nova Pro 2 multimodal integration
- Parquet schema finalized; pyarrow write logic implemented and tested
- Glue Data Catalog database and table definition; partition projection configured
- Athena workgroup and result bucket configured
- End-to-end processing validated: S3 image → Step Functions → Bedrock extraction → Parquet in S3 → Athena queryable

**Architecture Milestone:** Structured trend data is queryable via Athena SQL. The data lake is operational.

### Phase 4 — Conversational Agent (Week 6 | 15 hours)

**Deliverables:**
- Action Group Lambda implemented with three query operations and Athena polling logic
- OpenAPI schema defining Action Group operations
- Bedrock Agent created with Nova Pro 2, agent instruction prompt, and Action Group wired
- Multi-turn conversation tested against live Athena data
- Sample queries validated for each of the three Action Group operations

**Architecture Milestone:** Analysts can ask natural-language trend questions and receive synthesized, data-backed responses.

### Phase 5 — Documentation & Handover (Week 7 | 15 hours)

**Deliverables:**
- This solution architecture document (final version)
- Operational runbook: how to add a new portal, re-run a failed ingestion week, update the trend parameter extraction prompt
- Infrastructure-as-Code review (AWS CDK v2 TypeScript — all stacks reviewed and tested with `cdk synth` and `cdk-nag`)
- Cost monitoring dashboard in CloudWatch
- Knowledge transfer session with Blacksmith Research team

**Architecture Milestone:** System is fully documented, operationally handed over, and the Blacksmith team can independently extend and maintain the pipeline.

---

*Document prepared for Blacksmith Research — BRIDGE Program. Architecture subject to refinement during Phase 1 based on portal access verification and Bedrock quota confirmation.*

---

## 9. CDK Stack Structure

The CDK application is organized into five focused stacks. Each stack is independently deployable and scoped to a single architectural concern. Stacks are ordered below to reflect their dependency chain: later stacks import outputs (e.g., VPC IDs, bucket ARNs) from earlier ones via CDK cross-stack references.

| Stack | Resources |
|---|---|
| NetworkStack | VPC, subnets (public + private), NAT Gateway, security groups, VPC endpoints (S3, Bedrock, Secrets Manager, ECR, CloudWatch Logs) |
| StorageStack | S3 raw-images bucket, S3 processed-data bucket, S3 Athena-results bucket, Glue Database (`blacksmith_fashion_trends`), Athena workgroup (`blacksmith-trends`) |
| IngestionStack | EventBridge Scheduler rule, Lambda Orchestrator (Docker / ECR), ECS cluster, Fargate task definition (Playwright scraper), ECR repository (`fargate-scraper`), ECR repository (`lambda-orchestrator`) |
| ProcessingStack | Step Functions state machine, Lambda Processor (Docker / ECR), ECR repository (`image-processor`), Bedrock access policy, Glue Crawler (post-processing partition registration) |
| ConversationalStack | Bedrock Agent, Action Group (OpenAPI schema), Lambda Action Handler (Docker / ECR), ECR repository (`action-group`) |

Each stack applies `cdk-nag` with the AWS Solutions ruleset at synthesis time. Suppression comments in the CDK source document any intentional policy exceptions.
