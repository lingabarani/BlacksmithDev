# Blacksmith Fashion Trends — BRIDGE Program

End-to-end fashion trends analytics platform built for Blacksmith Research. A weekly automated pipeline scrapes product catalogs and editorial content from 8 major fashion portals, runs AI-powered image analysis via Amazon Bedrock to extract structured trend parameters (color, pattern, silhouette, and more), stores results in a queryable data lake, and surfaces insights through a conversational Bedrock Agent that answers natural-language trend queries.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  INGESTION                                                  │
│  EventBridge (weekly cron)                                  │
│       │                                                     │
│       ▼                                                     │
│  Lambda Orchestrator ──► ECS Fargate (8 portal scrapers)   │
│                                    │                        │
│                                    ▼                        │
│                              S3 raw images + metadata       │
└─────────────────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  PROCESSING                                                 │
│  S3 raw  ──► Step Functions state machine                   │
│                    │                                        │
│                    ▼                                        │
│             Lambda Processor ──► Bedrock Nova Pro 2         │
│                    │                                        │
│                    ▼                                        │
│              S3 Parquet (partitioned data lake)             │
└─────────────────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  ANALYTICS                                                  │
│  S3 Parquet ──► AWS Glue Data Catalog ──► Amazon Athena     │
└─────────────────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  AGENT                                                      │
│  Athena ──► Bedrock Agent (Knowledge Base + Action Groups)  │
│                    │                                        │
│                    ▼                                        │
│              User (natural-language trend queries)          │
└─────────────────────────────────────────────────────────────┘
```

**Stack:** AWS CDK v2 (TypeScript) · Python 3.12 · Docker · ECS Fargate · Amazon Bedrock (Nova Pro 2) · S3 + Parquet + Athena · AWS Glue

---

## Quick Start

```bash
# 1. Install dependencies
npm install

# 2. Bootstrap CDK in your account (first time only)
npx cdk bootstrap aws://{account}/us-east-1 --context env=dev

# 3. Deploy all stacks
npx cdk deploy --all --context env=dev
```

---

## Project Structure

```
blacksmith/
├── bin/
│   └── app.ts                  # CDK app entry point
├── lib/                        # CDK stack definitions (5 stacks)
│   ├── ingestion-stack.ts      # EventBridge + Lambda Orchestrator + ECS
│   ├── processing-stack.ts     # Step Functions + Lambda Processor
│   ├── storage-stack.ts        # S3 buckets + Glue Catalog + Athena
│   ├── agent-stack.ts          # Bedrock Agent + Knowledge Base
│   └── shared-stack.ts         # VPC, IAM roles, shared resources
├── src/
│   ├── lambdas/                # 3 Docker-packaged Lambda functions
│   │   ├── orchestrator/       # Triggers and coordinates ECS scraper tasks
│   │   ├── processor/          # Invokes Bedrock, writes Parquet to S3
│   │   └── agent-action/       # Bedrock Agent action group handler
│   └── scrapers/               # 8 portal scrapers + shared base class
│       ├── base/               # Shared scraper logic (HTTP, pagination, retry)
│       ├── asos/
│       ├── revolve/
│       ├── zara/
│       ├── hm/
│       ├── hypebeast/
│       ├── vogue/
│       ├── mango/
│       └── shein/
├── test/                       # CDK Jest unit tests
├── scripts/                    # Local development helpers
│   ├── run-scraper-local.sh    # Run a single scraper in Docker locally
│   └── invoke-processor-local.sh  # Test image processor against S3 object
└── docs/                       # All project documentation
```

---

## Prerequisites

| Requirement | Version |
|---|---|
| Node.js | 20+ |
| Python | 3.12+ |
| Docker | Latest stable |
| AWS CLI | v2, configured (`aws configure`) |
| AWS CDK | v2 (`npm install -g aws-cdk`) |

---

## Development

```bash
# Run a portal scraper locally (Docker)
./scripts/run-scraper-local.sh asos 2024-W28

# Test the image processor Lambda against a specific S3 object
./scripts/invoke-processor-local.sh s3://blacksmith-raw-images-dev/raw-images/2024-W28/asos/Mujer/abc.jpg

# Run CDK unit tests
npx jest

# TypeScript type-check (no emit)
npx tsc --noEmit
```

Full guide: [`docs/engineering/development-guide.md`](docs/engineering/development-guide.md)

---

## Deployment

```bash
# Deploy all stacks to dev
npx cdk deploy --all --context env=dev

# Deploy a single stack
npx cdk deploy Blacksmith-Ingestion-dev --context env=dev

# Deploy to production
npx cdk deploy --all --context env=prod
```

Full guide: [`docs/operations/deployment-guide.md`](docs/operations/deployment-guide.md)

---

## Documentation

| Document | Path |
|---|---|
| Solution Architecture | [`docs/architecture/solution-architecture.md`](docs/architecture/solution-architecture.md) |
| CDK Infrastructure | [`docs/architecture/cdk-infrastructure.md`](docs/architecture/cdk-infrastructure.md) |
| Domain Models | [`docs/data-model/domain-models.md`](docs/data-model/domain-models.md) |
| ERD | [`docs/data-model/erd.md`](docs/data-model/erd.md) |
| Garment Taxonomy | [`docs/data-model/garment-taxonomy.md`](docs/data-model/garment-taxonomy.md) |
| API References | [`docs/api/api-references.md`](docs/api/api-references.md) |
| Prompt Engineering Guide | [`docs/engineering/prompt-engineering-guide.md`](docs/engineering/prompt-engineering-guide.md) |
| Development Guide | [`docs/engineering/development-guide.md`](docs/engineering/development-guide.md) |
| Deployment Guide | [`docs/operations/deployment-guide.md`](docs/operations/deployment-guide.md) |
| Operations Guide | [`docs/operations/operations-guide.md`](docs/operations/operations-guide.md) |
| Extensibility Guide | [`docs/operations/extensibility-guide.md`](docs/operations/extensibility-guide.md) |

---

## Portal Coverage

| Portal | Type | Region Focus |
|---|---|---|
| ASOS | E-commerce | Global |
| Revolve | E-commerce | US / Global |
| Zara | E-commerce | Global |
| H&M | E-commerce | Global |
| Mango | E-commerce | Europe / Global |
| Shein | E-commerce | Global |
| Hypebeast | Influencer / Streetwear | Global |
| Vogue | Editorial | Global |

---

## Trend Parameters

Each garment image processed by Bedrock Nova Pro 2 yields a structured record with the following extracted attributes:

| Category | Parameters |
|---|---|
| Color | Primary color, secondary color, color family, print colorway |
| Pattern | Pattern type (solid, stripe, plaid, floral, geometric, abstract, animal print, …) |
| Design — Silhouette | Overall garment silhouette (fitted, relaxed, oversized, boxy, flared, …) |
| Design — Sleeves | Sleeve length, sleeve style (set-in, raglan, bishop, puff, …) |
| Design — Neckline | Neckline type (crew, V-neck, turtleneck, off-shoulder, square, …) |
| Design — Details | Embellishments, closures, pockets, trims |
| Design — Length | Garment length (crop, midi, maxi, mini, full-length, …) |
| Design — Waist / Rise | Waist placement and rise (high-rise, mid-rise, low-rise, empire, …) |
