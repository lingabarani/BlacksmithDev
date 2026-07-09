# Deployment Guide
## Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics
**Client:** Blacksmith Research
**AWS Region:** us-east-1
**Document Version:** 1.0
**Date:** July 9, 2026

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [First-Time Setup](#2-first-time-setup)
3. [Environment Configuration](#3-environment-configuration)
4. [Deploying All Stacks](#4-deploying-all-stacks)
5. [Deploying Individual Stacks](#5-deploying-individual-stacks)
6. [Post-Deploy Manual Steps](#6-post-deploy-manual-steps)
7. [Updating Existing Deployments](#7-updating-existing-deployments)
8. [Rollback](#8-rollback)
9. [Destroy and Teardown](#9-destroy-and-teardown)
10. [Common Deploy Errors](#10-common-deploy-errors)

---

## 1. Prerequisites

Complete all items in this section before running any CDK command. A missing prerequisite will cause the deploy to fail partway through and leave stacks in a partial state.

### 1.1 Local Tooling

| Tool | Required version | Install |
|---|---|---|
| Node.js | 20 or later | https://nodejs.org or `nvm install 20` |
| npm | bundled with Node.js 20 | — |
| AWS CLI | v2 (v1 will not work) | https://docs.aws.amazon.com/cli/latest/userguide/install-cliv2.html |
| Docker | any recent stable release | https://docs.docker.com/engine/install/ |
| TypeScript | installed via `npm install` from the repo | — |

Verify your versions:

```bash
node --version        # must be v20.x or later
aws --version         # must be aws-cli/2.x.x
docker info           # must succeed without errors
```

### 1.2 AWS Credentials

CDK uses the credentials resolved by the AWS SDK default chain. Configure credentials using one of the following methods (in preference order):

**Named profile (recommended for local development):**

```bash
aws configure --profile blacksmith
export AWS_PROFILE=blacksmith
```

**Environment variables (recommended for CI/CD):**

```bash
export AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE
export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
export AWS_DEFAULT_REGION=us-east-1
```

Verify credentials resolve correctly and confirm the target account ID:

```bash
aws sts get-caller-identity
```

Expected output format:

```json
{
    "UserId": "AIDAIOSFODNN7EXAMPLE",
    "Account": "711560820682",
    "Arn": "arn:aws:iam::711560820682:user/deploy-user"
}
```

### 1.3 Required IAM Permissions

The deploying principal (user or role) needs the following permissions. The safest approach is to use the `AdministratorAccess` managed policy for initial deployments; for production, scope to the actions below.

**Minimum required permissions:**

- `cloudformation:*` — CDK deploys via CloudFormation
- `iam:*` — CDK creates execution roles for Lambda and ECS tasks
- `ec2:*` — NetworkStack creates VPC, subnets, security groups, and VPC endpoints
- `s3:*` — StorageStack creates and configures S3 buckets
- `ecr:*` — CDK creates ECR repositories and pushes Docker images
- `lambda:*` — ProcessingStack, IngestionStack, ConversationalStack create Lambda functions
- `ecs:*` — IngestionStack creates ECS cluster and task definitions
- `glue:*` — StorageStack creates the Glue database
- `athena:*` — StorageStack creates the Athena workgroup
- `states:*` — ProcessingStack creates the Step Functions state machine
- `events:*` — IngestionStack creates the EventBridge schedule rule
- `logs:*` — all stacks create CloudWatch log groups
- `bedrock:GetFoundationModelAvailability` — verified during CDK synth
- `sts:AssumeRole` — CDK bootstrap role assumption

### 1.4 Docker Running

CDK builds Docker images locally and pushes them to ECR during deploy. Docker must be running before you invoke any CDK command. On Linux:

```bash
sudo systemctl start docker
docker info   # confirms daemon is reachable
```

On macOS/Windows, start Docker Desktop and wait for the whale icon to stop animating.

### 1.5 Amazon Bedrock Model Access

The Lambda Processor calls `amazon.nova-pro-v1:0` in us-east-1. This model requires explicit opt-in before first use.

1. Sign in to the AWS Console and navigate to **Amazon Bedrock** in us-east-1.
2. In the left panel, choose **Model access**.
3. Click **Modify model access**.
4. Find **Amazon Nova Pro** (model ID `amazon.nova-pro-v1:0`) and check the box.
5. Click **Save changes**. Access is typically granted within a few minutes.

**You cannot skip this step.** The Lambda Processor will return `AccessDeniedException` on every invocation until access is enabled, and the Step Functions state machine will record all executions as FAILED.

### 1.6 AWS Secrets Manager

The scraper containers and orchestrator Lambda read portal credentials (session headers, cookie values, proxy configuration) from Secrets Manager. These secrets must exist before the scrapers can run successfully.

The following secrets must be pre-created manually:

```bash
# Portal scraping credentials (repeat for each portal as needed)
aws secretsmanager create-secret \
  --name blacksmith/portals/asos/credentials \
  --region us-east-1 \
  --secret-string '{"user_agent": "Mozilla/5.0 ...", "session_headers": {}}'

# User-agent rotation pool
aws secretsmanager create-secret \
  --name blacksmith/scraping/user-agents \
  --region us-east-1 \
  --secret-string '["Mozilla/5.0 (Windows NT 10.0; Win64; x64) ...", "Mozilla/5.0 (Macintosh; ...)"]'

# Proxy configuration (leave empty if no proxy is in use)
aws secretsmanager create-secret \
  --name blacksmith/scraping/proxy-config \
  --region us-east-1 \
  --secret-string '{}'
```

**Note:** CDK deploy and stack creation succeed even if these secrets are absent. The secrets are only read at scraper runtime. You can defer creating them until after deploy, but the first scraping run will fail without them.

---

## 2. First-Time Setup

Follow these steps exactly once, on first deploy into a new AWS account or environment.

### 2.1 Clone the Repository and Install Dependencies

```bash
git clone <repository-url> Blacksmith
cd Blacksmith
npm install
```

Verify that TypeScript compilation succeeds:

```bash
npx tsc --noEmit
```

There should be no TypeScript errors. If there are, resolve them before proceeding — CDK synth will also fail.

### 2.2 CDK Bootstrap

CDK bootstrap creates the resources CDK needs to deploy: an S3 bucket for assets, an ECR repository for Docker images, and IAM roles for the CloudFormation execution. Bootstrap must be run once per account/region combination.

Replace `711560820682` with your actual AWS account ID:

```bash
npx cdk bootstrap aws://711560820682/us-east-1 --context env=dev
```

Expected output:

```
 ⏳  Bootstrapping environment aws://711560820682/us-east-1...
 ✅  Environment aws://711560820682/us-east-1 bootstrapped.
```

If you are deploying to a production account (different account ID from dev), bootstrap that account separately:

```bash
npx cdk bootstrap aws://PROD_ACCOUNT_ID/us-east-1 --context env=prod
```

### 2.3 Enable Bedrock Model Access

Perform the steps in [Section 1.5](#15-amazon-bedrock-model-access) now if you have not already done so. This is a manual console step with no CLI equivalent for first-time model access.

### 2.4 Verify Docker is Running

```bash
docker info
```

The output should show `Server Version` and `Storage Driver`. If you see `Cannot connect to the Docker daemon`, start Docker and try again before running CDK.

### 2.5 Synthesize Before Deploying (Optional but Recommended)

Run `cdk synth` to validate the CDK app and generate CloudFormation templates without deploying anything:

```bash
npx cdk synth --context env=dev
```

This catches TypeScript errors, missing environment variables, and invalid CDK constructs before you commit to a 20-minute deploy. Synthesized templates land in `cdk.out/`.

---

## 3. Environment Configuration

### 3.1 CDK Context Values

All configuration is passed via CDK context, defined in `cdk.json` and overridable on the command line with `--context key=value`.

**`cdk.json` context section:**

```json
{
  "context": {
    "env": "dev",
    "@aws-cdk/aws-lambda:recognizeLayerVersion": true,
    "@aws-cdk/core:checkSecretUsage": true,
    "@aws-cdk/aws-iam:minimizePolicies": true,
    "@aws-cdk/aws-ecs:arnFormatIncludesClusterName": true,
    "@aws-cdk/core:validateSnapshotRemovalPolicy": true,
    "@aws-cdk/aws-s3:serverAccessLogsUseBucketPolicy": true
  }
}
```

| Context key | What it controls | Values |
|---|---|---|
| `env` | Environment name appended to all resource names and stack names | `dev` or `prod` |
| `@aws-cdk/aws-lambda:recognizeLayerVersion` | CDK feature flag for Lambda layer version behavior | `true` (do not change) |
| `@aws-cdk/core:checkSecretUsage` | Prevents accidental Secrets Manager exposure in CFN outputs | `true` (do not change) |
| `@aws-cdk/aws-iam:minimizePolicies` | Combines IAM statements where possible to reduce policy count | `true` (do not change) |
| `@aws-cdk/aws-ecs:arnFormatIncludesClusterName` | Uses the new ECS ARN format that includes the cluster name | `true` (do not change) |
| `@aws-cdk/core:validateSnapshotRemovalPolicy` | Validates removal policies on snapshot-capable resources | `true` (do not change) |
| `@aws-cdk/aws-s3:serverAccessLogsUseBucketPolicy` | Uses bucket policy instead of ACL for S3 server access logs | `true` (do not change) |

The feature flags (`@aws-cdk/...` keys) must not be changed — they are set to match the CDK version used to synthesize the existing stacks. Changing them on an existing deployment can cause unexpected resource replacements.

### 3.2 Setting the Environment

The `env` context key is the only value you should change between deployments. Pass it on the command line; do not change the default in `cdk.json`:

```bash
# Deploy to dev
npx cdk deploy --all --context env=dev

# Deploy to prod
npx cdk deploy --all --context env=prod
```

**Do not edit `cdk.json` to change `env`.** The `cdk.json` default of `dev` is intentional — it serves as a safety net that prevents accidentally deploying to prod without an explicit `--context env=prod` flag.

### 3.3 How `env` Affects Resource Names

Every resource name includes the environment suffix, derived from the `env` context value:

| Resource | dev name | prod name |
|---|---|---|
| CloudFormation stack — Network | `Blacksmith-Network-dev` | `Blacksmith-Network-prod` |
| CloudFormation stack — Storage | `Blacksmith-Storage-dev` | `Blacksmith-Storage-prod` |
| CloudFormation stack — Ingestion | `Blacksmith-Ingestion-dev` | `Blacksmith-Ingestion-prod` |
| CloudFormation stack — Processing | `Blacksmith-Processing-dev` | `Blacksmith-Processing-prod` |
| CloudFormation stack — Conversational | `Blacksmith-Conversational-dev` | `Blacksmith-Conversational-prod` |
| ECS cluster | `blacksmith-scrapers-dev` | `blacksmith-scrapers-prod` |
| S3 bucket — raw images | `blacksmith-raw-images-dev` | `blacksmith-raw-images-prod` |
| S3 bucket — processed | `blacksmith-processed-dev` | `blacksmith-processed-prod` |
| S3 bucket — Athena results | `blacksmith-athena-results-dev` | `blacksmith-athena-results-prod` |
| Glue database | `fashion_trends_dev` | `fashion_trends_prod` |
| Athena workgroup | `blacksmith-dev` | `blacksmith-prod` |
| Step Functions state machine | `blacksmith-processing-dev` | `blacksmith-processing-prod` |

### 3.4 Differences Between dev and prod

The CDK code currently uses the same configuration for both environments, with resource names distinguished by the `env` suffix. The following differences should be applied before the production environment goes live (they require edits to the relevant stack files):

| Aspect | dev | prod (recommended) |
|---|---|---|
| S3 raw images lifecycle expiry | 90 days | 365 days |
| S3 processed bucket versioning | enabled | enabled |
| S3 Athena results lifecycle expiry | 30 days | 30 days |
| S3 raw bucket removal policy | `RETAIN` | `RETAIN` |
| S3 processed bucket removal policy | `RETAIN` | `RETAIN` |
| Lambda Orchestrator memory | 512 MB | 512 MB |
| Lambda Image Processor memory | 1024 MB | 1024 MB (increase if images are large) |
| Lambda Action Group memory | 512 MB | 512 MB |
| Step Functions Map MaxConcurrency | 10 | 10 (increase after quota approval) |
| CloudWatch log retention | 1 month (all log groups) | 3 months recommended |
| ECS Fargate scraper CPU | 512 units | 512 units |
| ECS Fargate scraper memory | 1024 MB | 1024 MB |

**Tags applied to all resources (both environments):**

```
Project = BlacksmithFashionTrendsBridge
ManagedBy = CDK
Environment = dev | prod
```

---

## 4. Deploying All Stacks

### 4.1 Full Deploy Command

```bash
npx cdk deploy --all --context env=dev --require-approval never
```

For production:

```bash
npx cdk deploy --all --context env=prod --require-approval never
```

The `--require-approval never` flag suppresses the interactive approval prompt for IAM and security group changes. This is safe here because all IAM changes are defined in the CDK source and reviewed through normal code review. Remove this flag if you want to inspect each changeset before it is applied.

### 4.2 What Happens During Deploy

CDK deploys the five stacks in dependency order. Each stack is a CloudFormation stack. Here is what happens for each:

**Phase 1 — CDK asset build (before CloudFormation)**

CDK detects that Lambda functions and ECS task definitions use Docker image assets. For each Docker asset, CDK:

1. Builds the Docker image locally using the `Dockerfile` in the asset directory.
2. Tags the image with a content hash derived from the Dockerfile and build context.
3. Authenticates to the CDK ECR staging repository (created by bootstrap).
4. Pushes the image if its content hash does not already exist in ECR.

Docker images built during a full deploy:

| Asset | Source path | Used by |
|---|---|---|
| Lambda Orchestrator | `src/lambdas/orchestrator/` | IngestionStack |
| Lambda Image Processor | `src/lambdas/image-processor/` | ProcessingStack |
| Lambda Action Group | `src/lambdas/action-group/` | ConversationalStack |
| Scraper — asos | `src/scrapers/asos/Dockerfile` | IngestionStack |
| Scraper — revolve | `src/scrapers/revolve/Dockerfile` | IngestionStack |
| Scraper — zara | `src/scrapers/zara/Dockerfile` | IngestionStack |
| Scraper — hm | `src/scrapers/hm/Dockerfile` | IngestionStack |
| Scraper — hypebeast | `src/scrapers/hypebeast/Dockerfile` | IngestionStack |
| Scraper — vogue | `src/scrapers/vogue/Dockerfile` | IngestionStack |
| Scraper — mango | `src/scrapers/mango/Dockerfile` | IngestionStack |
| Scraper — shein | `src/scrapers/shein/Dockerfile` | IngestionStack |

**Phase 2 — CloudFormation deployments (in dependency order)**

1. `Blacksmith-Network-dev` — VPC, subnets, security groups, 5 VPC endpoints (S3, Bedrock, ECR API, ECR Docker, CloudWatch Logs)
2. `Blacksmith-Storage-dev` — 3 S3 buckets, Glue database `fashion_trends_dev`, Athena workgroup `blacksmith-dev`
3. `Blacksmith-Ingestion-dev` — ECS cluster `blacksmith-scrapers-dev`, 8 Fargate task definitions (one per portal), Lambda Orchestrator, EventBridge rule (weekly, Monday 06:00 UTC)
4. `Blacksmith-Processing-dev` — Lambda Image Processor, Step Functions state machine `blacksmith-processing-dev`
5. `Blacksmith-Conversational-dev` — Lambda Action Group, CloudFormation output `ActionGroupLambdaArn`

### 4.3 Expected Deploy Duration

| Scenario | Estimated time |
|---|---|
| First-time deploy (no cached Docker layers) | 15–25 minutes |
| Re-deploy with no code changes (CDK skips unchanged assets) | 3–5 minutes |
| Re-deploy after Lambda handler change (one image rebuilt) | 5–8 minutes |
| Re-deploy after scraper Dockerfile change (8 images rebuilt) | 12–18 minutes |

The dominant time cost on first deploy is building and pushing the 11 Docker images (3 Lambda + 8 scraper). Subsequent deploys are much faster because CDK skips images whose content hash has not changed.

### 4.4 Watching Progress

**CDK terminal output** shows a live progress table for each stack. Each row shows the stack name, current status, and a count of completed vs. total resources.

**CloudFormation console** provides more detail per resource:

1. Go to the AWS Console → **CloudFormation** → **Stacks** in `us-east-1`.
2. Select a stack (e.g., `Blacksmith-Ingestion-dev`).
3. Click the **Events** tab to see each resource being created, with timestamps and any error messages.

If a stack fails, CloudFormation automatically rolls back that stack. The error message appears in the Events tab under the `CREATE_FAILED` event for the offending resource.

### 4.5 Confirming a Successful Deploy

After the deploy command completes, verify:

```bash
# Check all stacks are in CREATE_COMPLETE or UPDATE_COMPLETE
aws cloudformation describe-stacks \
  --query 'Stacks[?contains(StackName, `Blacksmith`)].{Name: StackName, Status: StackStatus}' \
  --output table \
  --region us-east-1
```

Expected output:

```
------------------------------------------------------
|              DescribeStacks                        |
+------------------------------+---------+-----------+
|        Name                  | Status              |
+------------------------------+---------------------+
| Blacksmith-Conversational-dev| CREATE_COMPLETE     |
| Blacksmith-Ingestion-dev     | CREATE_COMPLETE     |
| Blacksmith-Network-dev       | CREATE_COMPLETE     |
| Blacksmith-Processing-dev    | CREATE_COMPLETE     |
| Blacksmith-Storage-dev       | CREATE_COMPLETE     |
+------------------------------+---------------------+
```

```bash
# Confirm the ActionGroupLambdaArn output exists (needed for Section 6)
aws cloudformation describe-stacks \
  --stack-name Blacksmith-Conversational-dev \
  --query 'Stacks[0].Outputs' \
  --output table \
  --region us-east-1
```

---

## 5. Deploying Individual Stacks

### 5.1 Commands per Stack

Use individual stack deploys when you need to update one stack without touching the others.

```bash
# Network stack only
npx cdk deploy Blacksmith-Network-dev --context env=dev --require-approval never

# Storage stack only
npx cdk deploy Blacksmith-Storage-dev --context env=dev --require-approval never

# Ingestion stack only (scrapers + orchestrator Lambda + EventBridge rule)
npx cdk deploy Blacksmith-Ingestion-dev --context env=dev --require-approval never

# Processing stack only (Image Processor Lambda + Step Functions)
npx cdk deploy Blacksmith-Processing-dev --context env=dev --require-approval never

# Conversational stack only (Action Group Lambda)
npx cdk deploy Blacksmith-Conversational-dev --context env=dev --require-approval never
```

For prod, replace `dev` with `prod` in both the stack name and the context flag.

### 5.2 When to Deploy a Single Stack

| What changed | Which stack to deploy |
|---|---|
| Scraper Python code or `Dockerfile` for any portal | `Blacksmith-Ingestion-dev` — CDK rebuilds all 8 scraper images |
| Lambda Orchestrator handler (`src/lambdas/orchestrator/`) | `Blacksmith-Ingestion-dev` |
| Lambda Image Processor handler (`src/lambdas/image-processor/`) | `Blacksmith-Processing-dev` |
| Lambda Action Group handler (`src/lambdas/action-group/`) | `Blacksmith-Conversational-dev` |
| Step Functions state machine definition | `Blacksmith-Processing-dev` |
| EventBridge schedule (cron expression) | `Blacksmith-Ingestion-dev` |
| S3 lifecycle rules or bucket configuration | `Blacksmith-Storage-dev` |
| Glue database or Athena workgroup configuration | `Blacksmith-Storage-dev` |
| VPC configuration, security groups, or VPC endpoints | `Blacksmith-Network-dev` |
| ECS cluster configuration | `Blacksmith-Ingestion-dev` |

### 5.3 Stack Dependency Rules

The stacks have explicit runtime dependencies. CDK enforces these during `--all` deploys. When deploying individual stacks, you must respect the order manually:

```
Blacksmith-Network-dev
    └─── Blacksmith-Ingestion-dev      (requires network.vpc, network.lambdaSecurityGroup, network.ecsSecurityGroup)
    └─── Blacksmith-Processing-dev     (requires network.vpc, network.lambdaSecurityGroup)
    └─── Blacksmith-Conversational-dev (requires network.vpc, network.lambdaSecurityGroup)

Blacksmith-Storage-dev
    └─── Blacksmith-Ingestion-dev      (requires storage.rawBucket)
    └─── Blacksmith-Processing-dev     (requires storage.rawBucket, storage.processedBucket)
    └─── Blacksmith-Conversational-dev (requires storage.processedBucket, storage.athenaResultsBucket, storage.glueDatabaseName)
```

**Practical rule:** NetworkStack and StorageStack must exist before you can successfully deploy any of the three dependent stacks. If you destroy NetworkStack and then try to deploy IngestionStack, the deploy will fail because CloudFormation cross-stack references cannot be resolved.

### 5.4 Preview Changes Before Deploying

Always run `cdk diff` before deploying an individual stack to understand what will change:

```bash
npx cdk diff Blacksmith-Processing-dev --context env=dev
```

Pay particular attention to lines prefixed with `[-]` (resource deletions) and `[~]` (resource replacements). A replacement of a Lambda function or Step Functions state machine is normal and expected. A replacement of an S3 bucket or Glue database is destructive — investigate before proceeding.

---

## 6. Post-Deploy Manual Steps

These steps are required after the first deploy into any environment. They cannot be automated via CDK because the Bedrock Agent resource is managed through the Bedrock console.

### 6.1 Retrieve the Action Group Lambda ARN

The ConversationalStack outputs the Lambda ARN you will need for the Bedrock Agent. Retrieve it with:

```bash
aws cloudformation describe-stacks \
  --stack-name Blacksmith-Conversational-dev \
  --query 'Stacks[0].Outputs[?OutputKey==`ActionGroupLambdaArn`].OutputValue' \
  --output text \
  --region us-east-1
```

Copy the returned ARN (format: `arn:aws:lambda:us-east-1:711560820682:function:Blacksmith-...`). You will paste it in step 6.2.

### 6.2 Create the Bedrock Agent and Action Group

1. In the AWS Console, navigate to **Amazon Bedrock** → **Agents** in us-east-1.
2. Click **Create agent**.
3. Enter the following configuration:
   - **Agent name:** `blacksmith-trends-agent-dev` (use `prod` suffix for production)
   - **Description:** Fashion trends analytics agent for Blacksmith BRIDGE program
   - **Agent resource role:** create a new role or use an existing role that has `bedrock:InvokeModel` permission for `amazon.nova-pro-v1:0`
   - **Model:** Amazon Nova Pro (`amazon.nova-pro-v1:0`)
   - **Instructions:** Paste the agent instruction prompt from `docs/engineering/prompt-engineering-guide.md`
4. Click **Save**.
5. In the agent detail page, click **Add action group**.
6. Configure the action group:
   - **Action group name:** `trend-query-action-group`
   - **Action group type:** Define with function details
   - **Lambda function:** paste the ARN retrieved in step 6.1
   - **Lambda function version/alias:** `$LATEST`
   - Define the function schema according to `docs/api/api-references.md`
7. Click **Save and prepare**. Bedrock will validate the Lambda ARN and create an alias.
8. Note the **Agent ID** and **Agent alias ID** displayed on the agent detail page. These are needed for the agent smoke test in step 6.5 and for the Operations Guide.

**Grant Bedrock permission to invoke the Lambda:**

After creating the action group, Bedrock attempts to invoke the Lambda on behalf of the agent. The Lambda must allow `bedrock.amazonaws.com` to invoke it. Add the resource-based policy:

```bash
LAMBDA_ARN=$(aws cloudformation describe-stacks \
  --stack-name Blacksmith-Conversational-dev \
  --query 'Stacks[0].Outputs[?OutputKey==`ActionGroupLambdaArn`].OutputValue' \
  --output text \
  --region us-east-1)

FUNCTION_NAME=$(echo $LAMBDA_ARN | cut -d':' -f7)

aws lambda add-permission \
  --function-name "$FUNCTION_NAME" \
  --statement-id allow-bedrock-agent \
  --action lambda:InvokeFunction \
  --principal bedrock.amazonaws.com \
  --source-arn "arn:aws:bedrock:us-east-1:711560820682:agent/*" \
  --region us-east-1
```

### 6.3 Verify the Athena Workgroup

Confirm the Athena workgroup deployed by StorageStack is active and correctly configured:

```bash
aws athena get-work-group \
  --work-group blacksmith-dev \
  --query 'WorkGroup.{State: State, OutputLocation: Configuration.ResultConfiguration.OutputLocation, ByteLimit: Configuration.BytesScannedCutoffPerQuery}' \
  --output table \
  --region us-east-1
```

Expected output:

```
------------------------------------------
|           GetWorkGroup                 |
+-------------+--------------------------+
|  ByteLimit  | 1073741824               |
|  OutputLocation | s3://blacksmith-athena-results-dev/ |
|  State      | ENABLED                  |
+-------------+--------------------------+
```

If `State` shows `DISABLED`, enable it:

```bash
aws athena update-work-group \
  --work-group blacksmith-dev \
  --state ENABLED \
  --region us-east-1
```

### 6.4 Verify S3 Buckets and Glue Database

Confirm the three S3 buckets exist:

```bash
aws s3 ls | grep blacksmith
```

Expected output (for dev):

```
YYYY-MM-DD HH:MM:SS blacksmith-athena-results-dev
YYYY-MM-DD HH:MM:SS blacksmith-processed-dev
YYYY-MM-DD HH:MM:SS blacksmith-raw-images-dev
```

Confirm the Glue database:

```bash
aws glue get-database --name fashion_trends_dev --region us-east-1 \
  --query 'Database.Name' --output text
```

Expected output: `fashion_trends_dev`

### 6.5 Smoke Test: Manually Trigger the Lambda Orchestrator

Trigger a manual invocation of the Orchestrator Lambda to confirm it can launch ECS tasks and reach AWS services without errors. This does not wait for the full scrape to complete — it only verifies the Lambda itself starts correctly.

```bash
# Find the Orchestrator Lambda function name
aws lambda list-functions \
  --query 'Functions[?contains(FunctionName, `Orchestrator`)].FunctionName' \
  --output text \
  --region us-east-1

# Invoke it with a test payload (replace FUNCTION_NAME with the value above)
aws lambda invoke \
  --function-name FUNCTION_NAME \
  --payload '{"source": "manual-smoke-test", "week_id": "2026-W28"}' \
  --cli-binary-format raw-in-base64-out \
  --log-type Tail \
  --query 'LogResult' \
  --output text \
  --region us-east-1 | base64 --decode
```

A healthy response contains `statusCode: 200` and `task_count: 8` in the decoded log output. If the Lambda returns an error, check CloudWatch Logs at `/aws/lambda/<FUNCTION_NAME>` for the error details.

---

## 7. Updating Existing Deployments

### 7.1 Lambda Handler Code Change Only

When only the Python handler code changes (no Dockerfile changes, no CDK TypeScript changes), CDK detects the changed file content, rebuilds only the affected Docker image, and updates the Lambda function:

```bash
# After editing src/lambdas/image-processor/handler.py
npx cdk deploy Blacksmith-Processing-dev --context env=dev --require-approval never
```

CDK computes a new content hash from the build context directory. If the hash differs from the deployed hash, CDK rebuilds the image, pushes it to ECR, and updates the Lambda function's `ImageUri`. The Lambda update takes effect immediately — in-flight invocations complete with the old image; new invocations use the new image.

### 7.2 CDK Stack Changes

When you modify CDK TypeScript (stack definitions, construct props, or `bin/app.ts`), always diff first:

```bash
npx cdk diff Blacksmith-Ingestion-dev --context env=dev
```

Read the diff output carefully:

- `[+]` — resource addition (safe)
- `[-]` — resource deletion (verify this is intended — S3 bucket deletions are blocked by RETAIN policy, but Lambda or ECS resource deletions are irreversible)
- `[~]` — resource update in place (usually safe)
- `Replacement: true` — the resource will be deleted and re-created (verify this is intended)

After reviewing the diff:

```bash
npx cdk deploy Blacksmith-Ingestion-dev --context env=dev --require-approval never
```

### 7.3 Scraper Dockerfile Change

Changing any scraper `Dockerfile` or its supporting files in `src/scrapers/<portal>/` causes CDK to rebuild that portal's Docker image. Because all 8 scraper images share the same CDK construct (`FargateScraper`), a change to any one scraper's Dockerfile triggers re-evaluation of all 8. CDK only rebuilds images whose content hash changed, so in practice only the modified scraper's image is rebuilt.

```bash
# After editing src/scrapers/zara/Dockerfile (or any file in src/scrapers/zara/)
npx cdk deploy Blacksmith-Ingestion-dev --context env=dev --require-approval never
```

CDK updates the ECS task definition for that portal to reference the new ECR image digest. The next ECS task run for that portal (either scheduled or manual) uses the updated image.

### 7.4 Schema or Glue Taxonomy Change

When the Parquet output schema changes (new columns, renamed columns) or the Glue Catalog needs updating:

```bash
# After editing storage-stack.ts to update Glue table definitions
npx cdk diff Blacksmith-Storage-dev --context env=dev
npx cdk deploy Blacksmith-Storage-dev --context env=dev --require-approval never
```

After deploying the storage stack, update the Glue table schema to match (if CDK does not manage the table schema directly):

```bash
aws glue update-table \
  --database-name fashion_trends_dev \
  --table-input file://glue-table-definition.json \
  --region us-east-1
```

Then verify Athena can query the updated schema:

```bash
aws athena start-query-execution \
  --query-string "SELECT * FROM fashion_trends_dev.trend_parameters LIMIT 1" \
  --query-execution-context Database=fashion_trends_dev \
  --result-configuration OutputLocation=s3://blacksmith-athena-results-dev/ \
  --work-group blacksmith-dev \
  --region us-east-1
```

### 7.5 Environment Variable Change

Lambda and ECS environment variables are defined in the CDK stack files. To change an environment variable value (e.g., update the Bedrock model ID):

1. Edit the relevant stack file (e.g., `lib/processing-stack.ts` for the Image Processor).
2. Run `cdk diff` to verify only the environment variable changed.
3. Run `cdk deploy` for the affected stack.

CDK updates the Lambda configuration in place. The Lambda does not need to be redeployed as a new image — environment variable changes are applied without a Docker rebuild.

---

## 8. Rollback

### 8.1 CloudFormation Stack Rollback

If a `cdk deploy` fails partway through, CloudFormation automatically rolls back the failed stack to its previous state. No manual action is required in this case — the rollback happens automatically.

If a deploy succeeds but the new version introduces a regression, you can manually trigger a rollback via the console:

1. In the AWS Console, go to **CloudFormation** → **Stacks**.
2. Select the affected stack (e.g., `Blacksmith-Processing-dev`).
3. Click **Stack actions** → **Roll back stack**.
4. Confirm the rollback.

CloudFormation reverts the stack to the last stable state. Note that rollback only reverts the CloudFormation-managed configuration (Lambda environment variables, ECS task definition version reference, Step Functions definition). It does not revert the ECR image that the Lambda points to — see section 8.2 for that.

Alternatively, via CLI:

```bash
aws cloudformation rollback-stack \
  --stack-name Blacksmith-Processing-dev \
  --region us-east-1
```

### 8.2 Lambda Rollback (ECR Image)

CDK stores Docker images in ECR tagged with their content hash. The image hash is immutable and tied to the git commit at deploy time. To roll back a Lambda to a previous version:

1. Check out the previous commit in git:

```bash
git log --oneline -10   # identify the previous good commit
git checkout <commit-hash>
```

2. Redeploy the affected stack:

```bash
npx cdk deploy Blacksmith-Processing-dev --context env=dev --require-approval never
```

CDK recomputes the content hash for the checked-out code. If the image for that hash already exists in ECR (it will, unless the ECR repository was cleaned), CDK skips the Docker build and directly updates the Lambda to point back to the old image.

After rollback, return to the main branch:

```bash
git checkout main
```

### 8.3 S3 and Glue Data Retention

S3 buckets `blacksmith-raw-images-{env}` and `blacksmith-processed-{env}` have `removalPolicy: RETAIN`. This means:

- `cdk destroy` does not delete these buckets.
- CloudFormation stack rollback does not delete data from these buckets.
- Data written to S3 by a bad deploy remains in the bucket and is unaffected by CDK rollback.

If a bad deploy wrote corrupted Parquet files to `blacksmith-processed-{env}`, you must manually delete the affected objects using the AWS CLI or S3 console. CDK rollback alone will not remove them.

The Glue database `fashion_trends_{env}` also has `removalPolicy: RETAIN`. Tables added by a bad deploy must be manually dropped via the Glue console or CLI if the CDK rollback does not remove them.

---

## 9. Destroy and Teardown

### 9.1 Destroy All Stacks

```bash
npx cdk destroy --all --context env=dev
```

CDK destroys the five stacks in reverse dependency order: ConversationalStack, ProcessingStack, IngestionStack, StorageStack, NetworkStack. Each stack's CloudFormation stack is deleted. This command prompts for confirmation before proceeding:

```
Are you sure you want to delete: Blacksmith-Conversational-dev, Blacksmith-Processing-dev,
Blacksmith-Ingestion-dev, Blacksmith-Storage-dev, Blacksmith-Network-dev (y/n)?
```

Type `y` and press Enter.

Expected duration: 5–10 minutes (Lambda and ECS resources delete quickly; VPC endpoints and NAT Gateway take longer).

### 9.2 Which Resources Survive Destroy

The following resources are intentionally not deleted by `cdk destroy` due to their `removalPolicy: RETAIN` setting in the CDK stack definitions:

| Resource | Reason for RETAIN |
|---|---|
| `blacksmith-raw-images-{env}` S3 bucket | Contains scraped images; accidental deletion would require re-running all scrapers |
| `blacksmith-processed-{env}` S3 bucket | Contains the Parquet analytical dataset; re-generation requires re-running image processing |
| Glue database `fashion_trends_{env}` | Glue database retains metadata even after the CloudFormation resource is deleted |

Resources with `removalPolicy: DESTROY` that **are** deleted on `cdk destroy`:

| Resource | Policy |
|---|---|
| `blacksmith-athena-results-{env}` S3 bucket | `DESTROY` (query result cache; safe to delete) |
| All Lambda log groups | `DESTROY` |
| ECS scraper log groups (`/blacksmith/scrapers/{portal}`) | `DESTROY` |
| Step Functions log group | `DESTROY` |

### 9.3 Manual Cleanup of Retained Resources

After `cdk destroy`, retained resources remain in your AWS account and continue to incur storage costs. To fully clean up:

**Delete retained S3 buckets:**

```bash
# Empty and delete raw images bucket
aws s3 rm s3://blacksmith-raw-images-dev --recursive
aws s3api delete-bucket --bucket blacksmith-raw-images-dev --region us-east-1

# Empty and delete processed bucket (versioned — must delete all versions first)
aws s3api delete-objects \
  --bucket blacksmith-processed-dev \
  --delete "$(aws s3api list-object-versions \
    --bucket blacksmith-processed-dev \
    --query '{Objects: Versions[].{Key: Key, VersionId: VersionId}}')"
aws s3api delete-bucket --bucket blacksmith-processed-dev --region us-east-1
```

**Delete the Glue database:**

```bash
aws glue delete-database --name fashion_trends_dev --region us-east-1
```

**Delete the Bedrock Agent (created manually in Section 6.2):**

1. Go to the AWS Console → **Amazon Bedrock** → **Agents**.
2. Select the agent (`blacksmith-trends-agent-dev`).
3. Click **Delete**.

**Delete Secrets Manager secrets (if created):**

```bash
aws secretsmanager delete-secret \
  --secret-id blacksmith/portals/asos/credentials \
  --force-delete-without-recovery \
  --region us-east-1

# Repeat for each secret created in Section 1.6
```

---

## 10. Common Deploy Errors

### 10.1 Docker Not Running

**Error message:**

```
Error: spawnSync docker ENOENT
```

or

```
Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?
```

**Cause:** Docker daemon is not running, or the current user does not have permission to access the Docker socket.

**Fix:**

```bash
# Linux: start Docker
sudo systemctl start docker

# Linux: add current user to docker group (requires logout/login to take effect)
sudo usermod -aG docker $USER

# Verify Docker is accessible
docker info
```

On macOS/Windows, open Docker Desktop and wait for it to fully start before rerunning CDK.

### 10.2 Bedrock Model Not Enabled

**Error message** (in CloudWatch Logs or Step Functions execution cause):

```
An error occurred (AccessDeniedException) when calling the InvokeModel operation:
You don't have access to the model with the specified model ID.
```

**Cause:** The Amazon Nova Pro v1 model has not been enabled in the AWS account for us-east-1.

**Fix:** Follow [Section 1.5](#15-amazon-bedrock-model-access) to enable model access in the Bedrock console. Access is granted within a few minutes; no re-deploy is required.

### 10.3 ECR Authentication Expired

**Error message:**

```
no basic auth credentials
```

or

```
Error response from daemon: Head "https://711560820682.dkr.ecr.us-east-1.amazonaws.com/...": no basic auth credentials
```

**Cause:** Docker's ECR credentials token has expired (tokens are valid for 12 hours).

**Fix:**

```bash
aws ecr get-login-password --region us-east-1 \
  | docker login --username AWS --password-stdin 711560820682.dkr.ecr.us-east-1.amazonaws.com
```

Then re-run the CDK deploy command.

### 10.4 CDK Bootstrap Missing

**Error message:**

```
❌  Blacksmith-Network-dev failed: Error: This stack uses assets, so the toolkit stack must be deployed to the environment
   (Run "cdk bootstrap aws://711560820682/us-east-1")
```

**Cause:** The CDK bootstrap stack (`CDKToolkit`) does not exist in the target account/region.

**Fix:**

```bash
npx cdk bootstrap aws://711560820682/us-east-1 --context env=dev
```

Then re-run the deploy.

### 10.5 Insufficient IAM Permissions

**Error message** (in CloudFormation Events tab):

```
Resource handler returned message: "User: arn:aws:iam::711560820682:user/deploy-user is not authorized
to perform: iam:CreateRole on resource: arn:aws:iam::711560820682:role/..."
```

**Cause:** The deploying IAM user or role lacks one or more permissions required by CDK.

**Fix:** The deploying principal needs the permissions listed in [Section 1.3](#13-required-iam-permissions). Request the missing permission from your AWS administrator, or temporarily use a role with `AdministratorAccess` for the initial deploy.

To check which permissions are currently attached to your credentials:

```bash
aws iam get-user --query 'User.UserName' --output text
aws iam list-attached-user-policies --user-name <your-username>
aws iam list-user-policies --user-name <your-username>
```

### 10.6 VPC Endpoint Limit Reached

**Error message:**

```
ResourceLimitExceeded: The maximum number of VPC endpoints per VPC has been reached.
```

**Cause:** AWS accounts have a default limit of 50 interface VPC endpoints per VPC. This error is unlikely on a fresh account but can occur if other VPC endpoints already exist.

**Fix:** Request a quota increase via AWS Service Quotas:

```bash
aws service-quotas request-service-quota-increase \
  --service-code ec2 \
  --quota-code L-29B6D2C2 \
  --desired-value 100 \
  --region us-east-1
```

Alternatively, remove unused VPC endpoints in the account before redeploying.

### 10.7 S3 Bucket Already Exists

**Error message:**

```
blacksmith-raw-images-dev already exists in another account
```

or

```
BucketAlreadyOwnedByYou: Your previous request to create the named bucket succeeded
and you already own it.
```

**Cause:** The S3 bucket name is globally unique. If a previous deploy created the bucket and the stack was destroyed (buckets have RETAIN policy), the bucket still exists. CDK cannot take ownership of a bucket it did not create.

**Fix (if you own the bucket):** Import the existing bucket into the stack via the CloudFormation console using **Import resources into stack**, or delete the bucket manually and redeploy.

**Fix (if the bucket is owned by another account):** The bucket name in `storage-stack.ts` must be changed to a unique name:

```typescript
// lib/storage-stack.ts — change bucketName to a unique value
bucketName: `blacksmith-raw-images-${props.env_name}-${this.account}`,
```

Then redeploy StorageStack. Note that any existing data in the old bucket will need to be migrated manually.

### 10.8 Step Functions State Machine Already Exists

**Error message:**

```
StateMachineAlreadyExists: State Machine Already Exists: arn:aws:states:us-east-1:711560820682:stateMachine:blacksmith-processing-dev
```

**Cause:** A state machine with the same name exists outside of CloudFormation (e.g., created manually), and CDK cannot create a second one with the same name.

**Fix:** Either rename the state machine in `processing-stack.ts` (`stateMachineName` prop) or delete the manually created state machine in the Step Functions console before redeploying.

---

*Document prepared for Blacksmith Research — BRIDGE Program. Infrastructure defined in `bin/app.ts` and `lib/` stacks. For post-deploy operations, see `docs/operations/operations-guide.md`.*
