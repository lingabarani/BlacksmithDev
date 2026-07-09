# Blacksmith Fashion Trends Bridge — Development Guide

This guide covers every workflow a developer needs to build, test, and extend the Blacksmith Fashion Trends Bridge. The project is an AWS CDK v2 (TypeScript) monorepo; all application code is Python 3.12. Infrastructure is defined in `lib/`, Lambda handlers in `src/lambdas/`, and portal scrapers in `src/scrapers/`.

---

## Table of Contents

1. [Environment Setup](#1-environment-setup)
2. [CDK Development Workflow](#2-cdk-development-workflow)
3. [Lambda Development Workflow](#3-lambda-development-workflow)
4. [Scraper Development Workflow](#4-scraper-development-workflow)
5. [Image Processor Development](#5-image-processor-development)
6. [Testing](#6-testing)
7. [Common Development Tasks](#7-common-development-tasks)
8. [Troubleshooting](#8-troubleshooting)

---

## 1. Environment Setup

### Prerequisites

Install the following tools before cloning the repo:

**Node.js 20**
```bash
# Using nvm (recommended)
nvm install 20
nvm use 20
node --version   # must print v20.x.x
```

**Python 3.12**
```bash
# Ubuntu/Debian
sudo apt install python3.12 python3.12-venv python3.12-dev

# macOS with Homebrew
brew install python@3.12
```

**Docker**
```bash
# Ubuntu/Debian
sudo apt install docker.io
sudo usermod -aG docker $USER   # log out and back in after this

# macOS
# Install Docker Desktop from https://docs.docker.com/desktop/install/mac-install/

docker --version   # must print 24.x or later
```

**AWS CDK CLI**
```bash
npm install -g aws-cdk
cdk --version   # must print 2.x.x
```

### Repository setup

```bash
git clone <repo-url> Blacksmith
cd Blacksmith
npm install
```

`npm install` installs all CDK dependencies declared in `package.json`, including `aws-cdk-lib`, `constructs`, and the Jest test harness.

### Python virtual environment

One shared virtual environment covers local Lambda development, scraper development, and scraper-base unit tests. Create it at the repo root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate

# Install the shared scraper-base package in editable mode
pip install -e src/scrapers/base

# Install common runtime and dev dependencies
pip install playwright boto3 aws-lambda-powertools pytest moto

# Download the Chromium browser used by Playwright
playwright install chromium
```

The virtual environment is used only for local development and unit tests. Lambda containers and scraper containers each manage their own `requirements.txt`; Docker builds do not use `.venv`.

### IDE setup

**VS Code** is recommended. Install these extensions:

- **Pylance** (`ms-python.vscode-pylance`) — Python type checking and auto-complete
- **Python** (`ms-python.python`) — Python language support and test discovery
- **ESLint** (`dbaeumer.vscode-eslint`) — TypeScript linting
- **AWS Toolkit** (`amazonwebservices.aws-toolkit-vscode`) — CDK construct browsing, Lambda log tailing

Set the Python interpreter to `.venv/bin/python3` via the VS Code command palette (`Python: Select Interpreter`).

---

## 2. CDK Development Workflow

### Repository structure

```
bin/app.ts                  # CDK app entry point — instantiates all 5 stacks
lib/
  network-stack.ts          # VPC, subnets, security groups, VPC endpoints
  storage-stack.ts          # S3 buckets, Glue database, Athena workgroup
  ingestion-stack.ts        # ECS cluster, Fargate tasks per portal, Orchestrator Lambda, EventBridge rule
  processing-stack.ts       # Image Processor Lambda, Step Functions state machine
  conversational-stack.ts   # Action Group Lambda, Bedrock Agent wiring
  constructs/
    docker-lambda.ts        # Reusable DockerLambda L3 construct
    fargate-scraper.ts      # Reusable FargateScraper L3 construct
```

Stack names follow the pattern `Blacksmith-{Name}-{env}` (e.g. `Blacksmith-Storage-dev`). The `env` value defaults to `dev` and is passed via CDK context.

### Editing stacks

Open any file in `lib/` and edit directly. After saving, validate TypeScript before doing anything else:

```bash
npx tsc --noEmit
```

TypeScript compilation errors are reported immediately. No output is written to disk — `--noEmit` only type-checks.

### Previewing infrastructure changes

```bash
npx cdk diff --context env=dev
```

This synthesises CloudFormation and diffs it against the last deployed state. Use it before every deployment to confirm the change surface.

### Inspecting synthesised CloudFormation

```bash
npx cdk synth --context env=dev
```

CloudFormation templates are written to `cdk.out/`. Each stack produces a `.template.json` file (e.g. `cdk.out/Blacksmith-Storage-dev.template.json`). Inspect these when you need to verify exact resource properties, IAM policies, or environment variable bindings.

### Deploying a single stack

```bash
npx cdk deploy Blacksmith-Storage-dev --context env=dev
```

Deploy all stacks at once:

```bash
npx cdk deploy --all --context env=dev
```

### Running CDK unit tests

```bash
npx jest
```

Jest picks up all `*.test.ts` files in `test/`. The tests use `aws-cdk-lib/assertions` to assert resource counts and properties without deploying anything.

### Writing new CDK tests

The pattern throughout `test/` is `Template.fromStack(stack).resourceCountIs()`. Here is the full pattern:

```typescript
import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { StorageStack } from '../lib/storage-stack';

test('StorageStack creates Athena workgroup', () => {
  const app = new cdk.App();
  const stack = new StorageStack(app, 'TestStorage', { env_name: 'test' });
  const template = Template.fromStack(stack);
  template.resourceCountIs('AWS::Athena::WorkGroup', 1);
});
```

For stacks that depend on other stacks, build all prerequisites and pass their outputs:

```typescript
import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { NetworkStack } from '../lib/network-stack';
import { StorageStack } from '../lib/storage-stack';
import { ProcessingStack } from '../lib/processing-stack';

test('ProcessingStack creates Step Functions state machine', () => {
  const app = new cdk.App({ context: { env: 'test' } });
  const network = new NetworkStack(app, 'Net');
  const storage = new StorageStack(app, 'Storage', { env_name: 'test' });
  const stack = new ProcessingStack(app, 'Processing', {
    env_name: 'test',
    network: network.outputs,
    storage: storage.outputs,
  });
  const template = Template.fromStack(stack);
  template.resourceCountIs('AWS::StepFunctions::StateMachine', 1);
});
```

To assert a specific property value rather than just resource count, use `hasResourceProperties`:

```typescript
template.hasResourceProperties('AWS::S3::Bucket', {
  BucketEncryption: {
    ServerSideEncryptionConfiguration: [
      { ServerSideEncryptionByDefault: { SSEAlgorithm: 'AES256' } },
    ],
  },
});
```

---

## 3. Lambda Development Workflow

### Three Lambda handlers

| Lambda | Path | Triggered by |
|--------|------|--------------|
| orchestrator | `src/lambdas/orchestrator/` | EventBridge weekly schedule |
| image-processor | `src/lambdas/image-processor/` | Step Functions Map state |
| action-group | `src/lambdas/action-group/` | Bedrock Agent Action Group |

Each Lambda is a Docker container built from `public.ecr.aws/lambda/python:3.12`. The CDK construct `DockerLambda` (`lib/constructs/docker-lambda.ts`) wraps `lambda.DockerImageFunction`.

### Editing handler code

Edit `src/lambdas/{name}/handler.py` directly. All handlers use `aws_lambda_powertools.Logger` for structured JSON logging.

### Building and running a Lambda locally with Docker

The Lambda Runtime Interface Emulator (RIE) is included in the base image, so you can invoke handlers locally without deploying.

**Orchestrator Lambda**
```bash
# Build
docker build -t blacksmith-orchestrator:local src/lambdas/orchestrator/

# Start with RIE
docker run --rm -p 9000:8080 \
  -e CLUSTER_ARN=arn:aws:ecs:us-east-1:123456789:cluster/blacksmith-scrapers-dev \
  -e RAW_BUCKET=blacksmith-raw-images-dev \
  -e PORTALS=asos,zara,hm \
  blacksmith-orchestrator:local

# Invoke (in a second terminal)
curl -XPOST http://localhost:9000/2015-03-31/functions/function/invocations \
  -d '{}'
```

**Action Group Lambda**
```bash
docker build -t blacksmith-action-group:local src/lambdas/action-group/

docker run --rm -p 9000:8080 \
  -e ATHENA_WORKGROUP=blacksmith-dev \
  -e GLUE_DATABASE=fashion_trends_dev \
  -e ATHENA_RESULTS_BUCKET=blacksmith-athena-results-dev \
  blacksmith-action-group:local

curl -XPOST http://localhost:9000/2015-03-31/functions/function/invocations \
  -d '{"function": "queryCurrentTrends", "parameters": [], "actionGroup": "TrendQueries"}'
```

**Image Processor Lambda**

Use the helper script which handles the build, start, invoke, and cleanup sequence:

```bash
./scripts/invoke-processor-local.sh \
  s3://blacksmith-raw-images-dev/raw-images/2024-W28/asos/Mujer/abc123.jpg
```

The script requires `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and (if using a session) `AWS_SESSION_TOKEN` in the environment so the container can read from S3 and call Bedrock. It passes `BEDROCK_MODEL_ID=amazon.nova-pro-v1:0` automatically.

To invoke the image-processor manually:
```bash
docker build -t blacksmith-image-processor:local src/lambdas/image-processor/

docker run --rm -p 9000:8080 \
  -e AWS_DEFAULT_REGION=us-east-1 \
  -e AWS_ACCESS_KEY_ID="$AWS_ACCESS_KEY_ID" \
  -e AWS_SECRET_ACCESS_KEY="$AWS_SECRET_ACCESS_KEY" \
  -e AWS_SESSION_TOKEN="${AWS_SESSION_TOKEN:-}" \
  -e BEDROCK_MODEL_ID=amazon.nova-pro-v1:0 \
  -e RAW_BUCKET=blacksmith-raw-images-dev \
  -e PROCESSED_BUCKET=blacksmith-processed-dev \
  -d blacksmith-image-processor:local

sleep 1

curl -s -XPOST http://localhost:9000/2015-03-31/functions/function/invocations \
  -d '{"s3_path": "s3://blacksmith-raw-images-dev/raw-images/2024-W28/asos/Mujer/abc123.jpg", "metadata": {}}' | jq .

docker stop "$(docker ps -q --filter ancestor=blacksmith-image-processor:local)"
```

### Adding a Python dependency to a Lambda

1. Add the package and pinned version to `src/lambdas/{name}/requirements.txt`.
2. Rebuild the Docker image:
   ```bash
   docker build -t blacksmith-{name}:local src/lambdas/{name}/
   ```
3. The next `cdk deploy` will rebuild and push the updated image to ECR.

All Lambda images currently share these runtime dependencies:
```
boto3==1.34.0
aws-lambda-powertools==2.39.0
```

### Structured logging with aws-lambda-powertools

Every handler wraps `lambda_handler` with `@logger.inject_lambda_context`. This automatically appends `cold_start`, `function_name`, `function_memory_size`, `function_arn`, and `function_request_id` to every log line.

```python
from aws_lambda_powertools import Logger

logger = Logger(service="my-lambda")

@logger.inject_lambda_context
def lambda_handler(event: dict, context) -> dict:
    logger.info({"action": "start", "key": event.get("key")})
    # ...
    return {}
```

Log a structured dict instead of a plain string whenever a value needs to be queryable in CloudWatch Logs Insights:

```python
logger.info({"action": "upload_complete", "s3_path": s3_path, "count": count})
```

To add a persistent key to all subsequent log lines within one invocation:

```python
logger.append_keys(portal_id="asos", week_id="2024-W28")
```

---

## 4. Scraper Development Workflow

### Structure

```
src/scrapers/
  base/                        # scraper-base shared package
    scraper_base/
      __init__.py              # exports: ImageMetadata, BrowserSession, S3Writer, retry
      models.py
      browser.py
      s3_writer.py
      retry.py
    pyproject.toml
  asos/
    scraper.py
    Dockerfile
    requirements.txt
  hm/        revolve/   zara/
  hypebeast/ mango/     shein/   vogue/
```

### scraper-base package

All portal scrapers import from `scraper_base`. The package provides:

| Symbol | Description |
|--------|-------------|
| `ImageMetadata` | Dataclass — `image_id`, `portal_id`, `week_id`, `source_url`, `s3_path`, `category`, `position`, `scraped_at`, `content_hash` |
| `BrowserSession` | Async context manager; wraps Playwright with user-agent rotation and polite inter-page delays (1–3 s). `get_page(url)` navigates and returns a `playwright.async_api.Page`. |
| `S3Writer` | `upload_image(image_bytes, metadata)` uploads the image and a JSON sidecar to S3. `compute_hash(image_bytes)` returns a SHA-256 hex digest. |
| `retry(max_attempts, delay_seconds, backoff)` | Decorator with exponential backoff. |

### Running a scraper locally

```bash
./scripts/run-scraper-local.sh asos 2024-W28
```

The script:
1. Builds the Docker image with `src/scrapers/` as the build context.
2. Runs the container with `S3_BUCKET=local-mock` so the scraper writes to a volume-mounted `./output/asos/2024-W28/` directory instead of real S3.
3. Passes `CATEGORIES=Mujer,Hombre` as a comma-separated list.

Output files appear under `./output/{portal}/{week_id}/`. Run with a different portal name to test others:

```bash
./scripts/run-scraper-local.sh zara 2024-W28
./scripts/run-scraper-local.sh hm 2025-W01
```

### Docker build context

**The build context for all scrapers is `src/scrapers/`, not `src/scrapers/{portal}/`.**

Each portal Dockerfile copies the `base/` directory first, then the portal-specific files:

```dockerfile
FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

WORKDIR /app

# Build context is src/scrapers/ — both base/ and {portal}/ must be here
COPY base/ ./base/
RUN pip install -e ./base --no-cache-dir

COPY asos/requirements.txt .
RUN pip install -r requirements.txt --no-cache-dir

RUN playwright install chromium --with-deps

COPY asos/scraper.py .

CMD ["python", "scraper.py"]
```

If you run `docker build` from within `src/scrapers/asos/`, the `COPY base/` instruction will fail because `base/` is not inside that subdirectory.

Always build from the repo root:

```bash
docker build \
  --file src/scrapers/asos/Dockerfile \
  --tag blacksmith-scraper-asos:local \
  src/scrapers/
```

### Implementing a new portal scraper

Follow these steps from scratch to a working scraper.

**Step 1 — Inspect the portal in a browser**

Open the portal's category index pages in Chrome DevTools. Identify:
- The URL pattern for each category landing page (e.g. `https://www.example.com/women/tops/`).
- The CSS selector for product card images (use the Elements panel with right-click → Copy selector).
- Whether images are lazy-loaded (check Network tab for deferred `img` requests).

**Step 2 — Create the portal directory**

```bash
mkdir src/scrapers/mynewportal
```

**Step 3 — Write `requirements.txt`**

```
# scraper-base is installed from ./base in the Dockerfile
boto3==1.34.0
```

Add any portal-specific packages (e.g. `httpx`, `lxml`) with pinned versions.

**Step 4 — Write the Dockerfile**

Copy from an existing portal (e.g. `src/scrapers/asos/Dockerfile`) and substitute the portal name:

```dockerfile
FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

WORKDIR /app

COPY base/ ./base/
RUN pip install -e ./base --no-cache-dir

COPY mynewportal/requirements.txt .
RUN pip install -r requirements.txt --no-cache-dir

RUN playwright install chromium --with-deps

COPY mynewportal/scraper.py .

CMD ["python", "scraper.py"]
```

**Step 5 — Write `scraper.py`**

Use the ASOS scraper (`src/scrapers/asos/scraper.py`) as the template. Fill in the real values:

```python
"""mynewportal scraper."""
import os
import asyncio
import hashlib
import logging
from datetime import datetime, timezone

from scraper_base import BrowserSession, ImageMetadata, S3Writer, retry

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PORTAL_ID = "mynewportal"

CATEGORY_URLS: dict[str, list[str]] = {
    "Mujer": [
        "https://www.mynewportal.com/women/new-in/",
        "https://www.mynewportal.com/women/tops/",
    ],
    "Hombre": [
        "https://www.mynewportal.com/men/new-in/",
    ],
}

# CSS selector that matches product card <img> elements on a category page
IMAGE_SELECTOR = "article.product-card img.product-image"


@retry(max_attempts=3, delay_seconds=2.0, backoff=2.0)
async def scrape_category(
    session: BrowserSession, writer: S3Writer, category: str, week_id: str
) -> int:
    urls = CATEGORY_URLS.get(category, [])
    count = 0

    for page_url in urls:
        page = await session.get_page(page_url)
        img_elements = await page.query_selector_all(IMAGE_SELECTOR)

        for position, img_el in enumerate(img_elements):
            src = await img_el.get_attribute("src") or await img_el.get_attribute("data-src")
            if not src:
                continue

            # Download image bytes
            response = await page.request.get(src)
            if response.status != 200:
                logger.warning("Failed to download %s (HTTP %d)", src, response.status)
                continue
            image_bytes = await response.body()

            image_id = S3Writer.compute_hash(image_bytes)
            s3_path = (
                f"s3://{os.environ['S3_BUCKET']}"
                f"/{os.environ['S3_PREFIX']}{category}/{image_id}.jpg"
            )

            metadata = ImageMetadata(
                image_id=image_id,
                portal_id=PORTAL_ID,
                week_id=week_id,
                source_url=src,
                s3_path=s3_path,
                category=category,
                position=str(position),
                scraped_at=datetime.now(tz=timezone.utc).isoformat(),
                content_hash=image_id,
            )

            writer.upload_image(image_bytes, metadata)
            count += 1

        logger.info("Scraped %s / %s / %s — %d images so far", PORTAL_ID, category, page_url, count)

    return count


async def main() -> None:
    bucket = os.environ["S3_BUCKET"]
    week_id = os.environ["WEEK_ID"]
    categories = os.environ.get("CATEGORIES", "Mujer,Hombre").split(",")
    writer = S3Writer(bucket=bucket)

    async with BrowserSession() as session:
        for category in categories:
            count = await scrape_category(session, writer, category, week_id)
            logger.info("Portal=%s category=%s total_images=%d", PORTAL_ID, category, count)


if __name__ == "__main__":
    asyncio.run(main())
```

**Step 6 — Test locally**

```bash
./scripts/run-scraper-local.sh mynewportal 2024-W28
```

Inspect `./output/mynewportal/2024-W28/` for downloaded images and `.json` sidecar files.

**Step 7 — Register the portal in CDK**

In `lib/ingestion-stack.ts`, add the portal name to the `PORTALS` array:

```typescript
const PORTALS = ['asos', 'revolve', 'zara', 'hm', 'hypebeast', 'vogue', 'mango', 'shein', 'mynewportal'];
```

CDK will create a new `FargateScraper` construct (task definition, execution role, task role, log group) for the new portal automatically on the next `cdk deploy Blacksmith-Ingestion-dev`.

### Updating selectors when a portal changes its HTML

1. Open the portal in Chrome and use DevTools to find the new selector.
2. Edit the `IMAGE_SELECTOR` constant (or `CATEGORY_URLS` if page structure changed) in `src/scrapers/{portal}/scraper.py`.
3. Re-test locally:
   ```bash
   ./scripts/run-scraper-local.sh {portal} 2024-W28
   ```
4. Redeploy the ingestion stack so the new image is pushed to ECR:
   ```bash
   npx cdk deploy Blacksmith-Ingestion-dev --context env=dev
   ```

No CDK code changes are needed for selector-only updates — the updated `scraper.py` is baked into the container image on the next build.

---

## 5. Image Processor Development

### How the processor calls Bedrock

`src/lambdas/image-processor/handler.py` receives one event per invocation from the Step Functions Map state:

```json
{
  "s3_path": "s3://blacksmith-raw-images-dev/raw-images/2024-W28/asos/Mujer/abc123.jpg",
  "metadata": {}
}
```

The handler:
1. Downloads the image bytes from S3 using `boto3`.
2. Base64-encodes the bytes and constructs a multimodal Bedrock `InvokeModel` request with the image bytes and a text instruction.
3. Parses the JSON response from Bedrock.
4. Validates the response against the taxonomy schema and checks the `confidence` field.
5. Writes the validated result as a Parquet record to the processed bucket.

The Bedrock model is `amazon.nova-pro-v1:0`, controlled by the `BEDROCK_MODEL_ID` environment variable in `ProcessingStack`.

### Iterating on prompts locally

Use `invoke-processor-local.sh` to test a prompt change without deploying:

```bash
# Edit the prompt in src/lambdas/image-processor/handler.py, then:
./scripts/invoke-processor-local.sh \
  s3://blacksmith-raw-images-dev/raw-images/2024-W28/asos/Mujer/abc123.jpg
```

The script rebuilds the Docker image, starts the container with your AWS credentials, invokes the handler, and prints the JSON response. Each iteration is a full rebuild; changes to `handler.py` alone are fast because Docker layer caching reuses the `pip install` layer.

### Expected Bedrock output schema

The handler expects Bedrock to return a JSON object matching this schema exactly:

```json
{
  "category": "Mujer",
  "position": "Prenda superior",
  "subcategory": "Ropa exterior",
  "garment_type": "Camiseta",
  "predominant_color": "azul",
  "pattern": "rayas",
  "design": [
    {"attribute_type": "sleeves", "value": "manga corta"}
  ],
  "confidence": 0.92
}
```

Field reference:

| Field | Type | Allowed values |
|-------|------|----------------|
| `category` | string | `Mujer`, `Hombre`, `Infantil` |
| `position` | string | `Prenda superior`, `Prenda inferior`, `Calzado`, `Accesorio` |
| `subcategory` | string | Free text from taxonomy |
| `garment_type` | string | Free text from taxonomy |
| `predominant_color` | string | Normalised Spanish colour name |
| `pattern` | string | e.g. `liso`, `rayas`, `cuadros`, `floral`, `estampado` |
| `design` | array | Each element: `{"attribute_type": string, "value": string}` |
| `confidence` | float | 0.0 – 1.0 |

### Schema validation and confidence threshold

The handler discards any Bedrock response where `confidence < 0.7`. Records below the threshold are logged with `logger.warning` and not written to the processed bucket. This threshold can be adjusted by editing the handler constant:

```python
CONFIDENCE_THRESHOLD = 0.7
```

Validation checks that all required fields are present and that `category` and `position` match their allowed value lists before writing to S3.

---

## 6. Testing

### CDK unit tests

```bash
npx jest
```

This runs all five test files under `test/`:

| File | Stack under test |
|------|-----------------|
| `test/network-stack.test.ts` | NetworkStack |
| `test/storage-stack.test.ts` | StorageStack |
| `test/ingestion-stack.test.ts` | IngestionStack |
| `test/processing-stack.test.ts` | ProcessingStack |
| `test/conversational-stack.test.ts` | ConversationalStack |

Run a single test file:

```bash
npx jest test/storage-stack.test.ts
```

Run in watch mode during development:

```bash
npx jest --watch
```

### Adding a CDK test

1. Create or open the test file for the relevant stack in `test/`.
2. Import the stack and any prerequisite stacks it depends on.
3. Synthesise the stack and assert using `Template.fromStack()`.

Example — asserting that the StorageStack lifecycle rule expires raw images after 90 days:

```typescript
import * as cdk from 'aws-cdk-lib';
import { Template, Match } from 'aws-cdk-lib/assertions';
import { StorageStack } from '../lib/storage-stack';

test('RawImages bucket has 90-day lifecycle rule', () => {
  const app = new cdk.App();
  const stack = new StorageStack(app, 'TestStorage', { env_name: 'test' });
  const template = Template.fromStack(stack);
  template.hasResourceProperties('AWS::S3::Bucket', {
    LifecycleConfiguration: {
      Rules: Match.arrayWith([
        Match.objectLike({ ExpirationInDays: 90, Status: 'Enabled' }),
      ]),
    },
  });
});
```

`Match.arrayWith` asserts that the array contains at least the listed element; `Match.objectLike` allows additional properties in the matched object.

### Python unit tests for scraper-base

```bash
# With .venv active
pytest src/scrapers/base/
```

Or with verbose output:

```bash
pytest src/scrapers/base/ -v
```

### Mocking S3 with moto

Use `moto` to unit-test `S3Writer` without real AWS credentials:

```python
import boto3
import pytest
from moto import mock_aws
from scraper_base import S3Writer, ImageMetadata
from datetime import datetime, timezone


@mock_aws
def test_upload_image_writes_jpeg_and_json_sidecar():
    # Create the mock bucket
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="test-bucket")

    writer = S3Writer(bucket="test-bucket", region="us-east-1")
    image_bytes = b"\xff\xd8\xff"  # minimal JPEG header
    image_id = S3Writer.compute_hash(image_bytes)

    metadata = ImageMetadata(
        image_id=image_id,
        portal_id="asos",
        week_id="2024-W28",
        source_url="https://example.com/img.jpg",
        s3_path=f"s3://test-bucket/raw-images/2024-W28/asos/Mujer/{image_id}.jpg",
        category="Mujer",
        position="Prenda superior",
        scraped_at=datetime.now(tz=timezone.utc).isoformat(),
        content_hash=image_id,
    )

    result = writer.upload_image(image_bytes, metadata)

    assert result == metadata.s3_path

    # Verify both image and sidecar were created
    image_key = f"raw-images/2024-W28/asos/Mujer/{image_id}.jpg"
    json_key = image_key.replace(".jpg", ".json")

    image_obj = s3.get_object(Bucket="test-bucket", Key=image_key)
    assert image_obj["Body"].read() == image_bytes

    json_obj = s3.get_object(Bucket="test-bucket", Key=json_key)
    assert b'"portal_id": "asos"' in json_obj["Body"].read()
```

Save the file as `src/scrapers/base/tests/test_s3_writer.py` and run with `pytest src/scrapers/base/`.

---

## 7. Common Development Tasks

### Add a new portal scraper

- [ ] Create `src/scrapers/{portal}/scraper.py` — implement `CATEGORY_URLS`, `scrape_category()`, and `main()`.
- [ ] Create `src/scrapers/{portal}/requirements.txt` — add `boto3==1.34.0` and any portal-specific packages.
- [ ] Create `src/scrapers/{portal}/Dockerfile` — copy the pattern from `src/scrapers/asos/Dockerfile` and substitute the portal name.
- [ ] Add the portal name to `PORTALS` in `lib/ingestion-stack.ts`.
- [ ] Test locally: `./scripts/run-scraper-local.sh {portal} 2024-W28`.
- [ ] Run CDK tests: `npx jest test/ingestion-stack.test.ts`.
- [ ] Deploy: `npx cdk deploy Blacksmith-Ingestion-dev --context env=dev`.

### Add a new Lambda environment variable

Environment variables for each Lambda are declared in the relevant CDK stack, not in the Dockerfile.

**ProcessingStack** (`lib/processing-stack.ts`):
```typescript
environment: {
  RAW_BUCKET: (props.storage.rawBucket as any).bucketName,
  PROCESSED_BUCKET: (props.storage.processedBucket as any).bucketName,
  BEDROCK_MODEL_ID: 'amazon.nova-pro-v1:0',
  MY_NEW_VAR: 'some-value',     // add here
},
```

After editing the stack, redeploy:

```bash
npx cdk deploy Blacksmith-Processing-dev --context env=dev
```

The Lambda function is updated in-place; no new container image is needed unless the handler code itself changed.

### Add a new Glue table column

Glue table schemas are managed as CDK `CfnTable` resources inside `StorageStack`. To add a column:

1. Open `lib/storage-stack.ts`.
2. Find the relevant `glue.CfnTable` construct.
3. Add the new column to the `storageDescriptor.columns` array:
   ```typescript
   { name: 'new_column', type: 'string' }
   ```
4. Deploy the storage stack:
   ```bash
   npx cdk deploy Blacksmith-Storage-dev --context env=dev
   ```

Athena reflects the schema change immediately after the CloudFormation update completes. Existing Parquet files that predate the new column will return `NULL` for that column in query results.

### Change the Bedrock model

The model ID is set as an environment variable in `ProcessingStack`. To switch models:

1. Open `lib/processing-stack.ts`.
2. Update the `BEDROCK_MODEL_ID` value:
   ```typescript
   environment: {
     ...
     BEDROCK_MODEL_ID: 'amazon.nova-lite-v1:0',
   },
   ```
3. Deploy:
   ```bash
   npx cdk deploy Blacksmith-Processing-dev --context env=dev
   ```

The handler reads `os.environ.get("BEDROCK_MODEL_ID", "amazon.nova-pro-v1:0")` at invocation time, so the change takes effect on the next Lambda invocation after the deployment completes.

---

## 8. Troubleshooting

### `tsc --noEmit` errors

**`error TS2345: Argument of type 'X' is not assignable to parameter of type 'Y'`**

The most common cause is passing a `StorageStackOutputs` property (an interface type) where CDK expects a concrete class. The `StorageStackOutputs` interface declares `rawBucket` as `s3.IBucket`. Some CDK methods require `s3.Bucket`. Cast with `as s3.Bucket` when you need to access `bucketName`:

```typescript
// Wrong: s3.IBucket does not expose bucketName as a string literal type in all contexts
const name = props.storage.rawBucket.bucketName;

// Correct when the concrete instance is guaranteed
const name = (props.storage.rawBucket as s3.Bucket).bucketName;
```

**`error TS2339: Property 'outputs' does not exist on type 'NetworkStack'`**

The `outputs` property is declared on each stack class. If TypeScript cannot see it, check that the import path in your stack or test file is correct and that `noImplicitAny` is satisfied.

**`error TS7017: Element implicitly has an 'any' type`**

The `tsconfig.json` has `"noImplicitAny": true`. Add an explicit type annotation to the offending variable.

### Docker build context errors (`COPY failed: file not found`)

If you see an error like:

```
COPY failed: file not found in build context: "base/pyproject.toml"
```

you ran `docker build` from the wrong directory. The build context must be `src/scrapers/`, not the portal subdirectory. Always build with:

```bash
docker build \
  --file src/scrapers/{portal}/Dockerfile \
  --tag blacksmith-scraper-{portal}:local \
  src/scrapers/
```

The `run-scraper-local.sh` script already does this correctly. The error only appears when invoking `docker build` manually from `src/scrapers/{portal}/`.

### Playwright timeout in scraper

If `get_page()` raises `playwright._impl._errors.TimeoutError: page.goto: Timeout 30000ms exceeded`, the portal may be slow, rate-limiting requests, or requiring JavaScript to settle before `domcontentloaded` fires.

Increase the timeout and switch the `wait_until` condition in `src/scrapers/base/scraper_base/browser.py`:

```python
await page.goto(url, wait_until="networkidle", timeout=60_000)
```

`networkidle` waits until there are no more than 0 network connections for at least 500 ms. Use it for portals that defer image loading to JS. Set the timeout to `60_000` (60 seconds) as a starting point and reduce once the portal is stable.

You can also increase the inter-page delay in individual scrapers by constructing `BrowserSession` with higher values:

```python
async with BrowserSession(min_delay=2.0, max_delay=5.0) as session:
```

### Bedrock ThrottlingException

If Step Functions executions fail with:

```
ThrottlingException: Too many requests, please wait before trying again.
```

the Map state is invoking the `image-processor` Lambda at a concurrency that exceeds your Bedrock quota for `amazon.nova-pro-v1:0`.

Reduce `MaxConcurrency` in `lib/processing-stack.ts`:

```typescript
const mapState = new sfn.Map(this, 'ProcessImageBatch', {
  maxConcurrency: 5,    // reduce from 10
  itemsPath: '$.images',
}).itemProcessor(processImage);
```

Deploy the processing stack:

```bash
npx cdk deploy Blacksmith-Processing-dev --context env=dev
```

If throttling persists, request a Bedrock quota increase in the AWS console under Service Quotas → Amazon Bedrock → `Invocations per minute for amazon.nova-pro-v1:0`.
