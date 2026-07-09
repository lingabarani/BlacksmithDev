# CDK Infrastructure Design: Blacksmith Fashion Trends Bridge

**Project:** BRIDGE Program — Fashion Trends Analytics  
**Client:** Blacksmith Research  
**IaC:** AWS CDK v2, TypeScript  
**AWS Region:** us-east-1  
**Document Version:** 1.0  
**Date:** July 9, 2026

---

## Table of Contents

1. [Overview](#1-overview)
2. [Repository Layout](#2-repository-layout)
3. [Stack Descriptions](#3-stack-descriptions)
4. [Docker Lambda Pattern](#4-docker-lambda-pattern)
5. [ECS Fargate Pattern](#5-ecs-fargate-pattern)
6. [Cross-Stack References](#6-cross-stack-references)
7. [Deployment Commands](#7-deployment-commands)
8. [Environment Configuration](#8-environment-configuration)
9. [Security](#9-security)
10. [Cost Tagging](#10-cost-tagging)

---

## 1. Overview

### CDK App Structure

The Blacksmith CDK application is a single CDK app composed of five stacks. Each stack encapsulates one architectural layer of the pipeline and depends on the outputs of the stacks beneath it. The stacks are instantiated in dependency order in `bin/app.ts`, and CDK resolves the deployment order automatically.

```
App
├── NetworkStack          (no dependencies)
├── StorageStack          (depends on NetworkStack)
├── IngestionStack        (depends on StorageStack, NetworkStack)
├── ProcessingStack       (depends on StorageStack, NetworkStack)
└── ConversationalStack   (depends on StorageStack, NetworkStack)
```

Cross-stack references are passed as typed TypeScript props interfaces — no SSM Parameter Store lookups at synthesis time. This keeps the dependency graph explicit and avoids the eventual-consistency issues that arise with SSM-based cross-stack sharing.

### Stack Dependency Graph

```
NetworkStack
    │
    ├──────────────────────────────────┐
    │                                  │
    ▼                                  │
StorageStack                           │
    │                                  │
    ├──────────────┬───────────────────┤
    │              │                   │
    ▼              ▼                   ▼
IngestionStack  ProcessingStack  ConversationalStack
```

### Environments

Two deployment environments are supported: `dev` and `prod`. The environment name is passed at synthesis time via CDK context (`-c env=dev`). It controls:

- Resource name suffixes (`blacksmith-raw-images-dev` vs `blacksmith-raw-images-prod`)
- Glue database name (`fashion_trends_dev` vs `fashion_trends_prod`)
- Lambda memory and timeout values (dev uses reduced memory to cut cost)
- CloudWatch log retention (dev: 7 days, prod: 90 days)
- cdk-nag enforcement level (warnings only in dev, errors in prod)

Both environments deploy to the same AWS account in us-east-1. Separate AWS accounts per environment (recommended for production workloads at scale) can be adopted later by parameterising the `env` prop on the `Stack` constructor — the CDK app structure does not need to change.

---

## 2. Repository Layout

```
blacksmith/
├── bin/
│   └── app.ts                        # CDK app entry point; instantiates all stacks
├── lib/
│   ├── network-stack.ts              # VPC, subnets, security groups, VPC endpoints
│   ├── storage-stack.ts              # S3 buckets, Glue database, Athena workgroup
│   ├── ingestion-stack.ts            # ECR repos, Lambda Orchestrator, ECS cluster, EventBridge
│   ├── processing-stack.ts           # ECR repo, Lambda Processor, Step Functions state machine
│   ├── conversational-stack.ts       # ECR repo, Action Group Lambda, Bedrock Agent
│   └── constructs/
│       ├── docker-lambda.ts          # Reusable L3 construct: DockerImageFunction wrapper
│       └── fargate-scraper.ts        # Reusable L3 construct: Fargate task definition + IAM
├── src/
│   ├── lambdas/
│   │   ├── orchestrator/
│   │   │   ├── Dockerfile
│   │   │   ├── requirements.txt
│   │   │   └── handler.py
│   │   ├── image-processor/
│   │   │   ├── Dockerfile
│   │   │   ├── requirements.txt
│   │   │   └── handler.py
│   │   └── action-group/
│   │       ├── Dockerfile
│   │       ├── requirements.txt
│   │       └── handler.py
│   └── scrapers/
│       ├── asos/
│       │   ├── Dockerfile
│       │   ├── requirements.txt
│       │   └── scraper.py
│       ├── revolve/
│       │   ├── Dockerfile
│       │   ├── requirements.txt
│       │   └── scraper.py
│       ├── farfetch/
│       │   └── ...
│       ├── net-a-porter/
│       │   └── ...
│       ├── ssense/
│       │   └── ...
│       ├── shein/
│       │   └── ...
│       ├── zara/
│       │   └── ...
│       └── hm/
│           └── ...
├── test/
│   ├── network-stack.test.ts
│   ├── storage-stack.test.ts
│   ├── ingestion-stack.test.ts
│   ├── processing-stack.test.ts
│   └── conversational-stack.test.ts
├── cdk.json
├── tsconfig.json
└── package.json
```

### Key Files

**`bin/app.ts`** — the CDK app entry point. Reads the `env` context value and wires all five stacks together, passing cross-stack props explicitly.

**`cdk.json`** — CDK configuration including the app command, feature flags, and default context values for local development.

**`lib/constructs/`** — shared L3 constructs that enforce consistent patterns (VPC placement, log group creation, security group attachment) across all Lambda and Fargate resources.

---

## 3. Stack Descriptions

### 3.1 NetworkStack

**Purpose:** Provision the VPC, subnets, security groups, and VPC endpoints that all other stacks reference. No application code lives here — this stack is infrastructure plumbing only.

**Key CDK Constructs:**

| Construct | Class | Notes |
|---|---|---|
| VPC | `ec2.Vpc` | 2 AZs, 1 public + 1 private subnet per AZ, single NAT Gateway |
| S3 Gateway Endpoint | `ec2.GatewayVpcEndpoint` | Routes S3 traffic over AWS backbone |
| Bedrock Interface Endpoint | `ec2.InterfaceVpcEndpoint` | `bedrock-runtime.us-east-1.amazonaws.com` |
| ECR API Endpoint | `ec2.InterfaceVpcEndpoint` | Required for Fargate to pull images in private subnets |
| ECR DKR Endpoint | `ec2.InterfaceVpcEndpoint` | Required alongside ECR API endpoint |
| CloudWatch Logs Endpoint | `ec2.InterfaceVpcEndpoint` | Allows Lambda/Fargate log delivery without NAT |
| ECS Security Group | `ec2.SecurityGroup` | No inbound; outbound HTTPS 443 only |
| Lambda Security Group | `ec2.SecurityGroup` | No inbound; outbound HTTPS 443 only |

**Important Configuration:**

- Single NAT Gateway (not one per AZ) to reduce cost in dev and prod. If HA NAT is required at scale, set `natGateways: 2`.
- Interface endpoints are placed in private subnets and share the Lambda/ECS security group to keep policy surface small.
- The S3 Gateway Endpoint has a route table entry in both private and public subnets so that Fargate scraper tasks and Lambda functions reach S3 without NAT traversal.

**Exported Props Interface:**

```typescript
export interface NetworkStackOutputs {
  readonly vpc: ec2.Vpc;
  readonly ecsSecurityGroup: ec2.SecurityGroup;
  readonly lambdaSecurityGroup: ec2.SecurityGroup;
}
```

---

### 3.2 StorageStack

**Purpose:** Provision all durable storage — S3 buckets, Glue database, and the Athena workgroup. Downstream stacks receive bucket objects and the Glue database name as props; they never hardcode bucket names.

**Dependencies:** NetworkStack (VPC is not used directly here, but the stack is ordered after NetworkStack to keep the dependency graph clean and allow future VPC endpoint policy references).

**Key CDK Constructs:**

| Construct | Class | Notes |
|---|---|---|
| Raw images bucket | `s3.Bucket` | `blacksmith-raw-images-{env}` |
| Processed data bucket | `s3.Bucket` | `blacksmith-processed-{env}`, versioning enabled |
| Athena results bucket | `s3.Bucket` | `blacksmith-athena-results-{env}` |
| Glue Database | `glue.CfnDatabase` | `fashion_trends_{env}` |
| Athena Workgroup | `athena.CfnWorkGroup` | 1 GB per-query scan limit |

**Raw Images Bucket — Key Configuration:**

```typescript
const rawImagesBucket = new s3.Bucket(this, 'RawImagesBucket', {
  bucketName: `blacksmith-raw-images-${env}`,
  encryption: s3.BucketEncryption.S3_MANAGED,
  blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
  enforceSSL: true,
  eventBridgeEnabled: true,           // required: S3 events → EventBridge → Step Functions
  lifecycleRules: [
    {
      id: 'expire-raw-images',
      enabled: true,
      expiration: Duration.days(90),
    },
  ],
  removalPolicy: env === 'prod' ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY,
  autoDeleteObjects: env !== 'prod',
});
```

**Processed Data Bucket — Key Configuration:**

```typescript
const processedBucket = new s3.Bucket(this, 'ProcessedBucket', {
  bucketName: `blacksmith-processed-${env}`,
  encryption: s3.BucketEncryption.S3_MANAGED,
  blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
  enforceSSL: true,
  versioned: true,
  removalPolicy: RemovalPolicy.RETAIN,
});
```

**Athena Results Bucket — Key Configuration:**

```typescript
const athenaResultsBucket = new s3.Bucket(this, 'AthenaResultsBucket', {
  bucketName: `blacksmith-athena-results-${env}`,
  encryption: s3.BucketEncryption.S3_MANAGED,
  blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
  enforceSSL: true,
  lifecycleRules: [
    {
      id: 'expire-athena-results',
      enabled: true,
      expiration: Duration.days(30),
    },
  ],
  removalPolicy: env === 'prod' ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY,
  autoDeleteObjects: env !== 'prod',
});
```

**Glue Database:**

```typescript
const glueDatabase = new glue.CfnDatabase(this, 'GlueDatabase', {
  catalogId: this.account,
  databaseInput: {
    name: `fashion_trends_${env}`,
    description: 'Blacksmith fashion trend parameters extracted by Bedrock Nova Pro 2',
  },
});
```

**Athena Workgroup:**

```typescript
const athenaWorkgroup = new athena.CfnWorkGroup(this, 'AthenaWorkgroup', {
  name: `blacksmith-trends-${env}`,
  workGroupConfiguration: {
    enforceWorkGroupConfiguration: true,
    resultConfiguration: {
      outputLocation: `s3://${athenaResultsBucket.bucketName}/query-results/`,
    },
    bytesScannedCutoffPerQuery: 1_073_741_824, // 1 GB
    publishCloudWatchMetricsEnabled: true,
  },
});
```

**Exported Props Interface:**

```typescript
export interface StorageStackOutputs {
  readonly rawImagesBucket: s3.Bucket;
  readonly processedBucket: s3.Bucket;
  readonly athenaResultsBucket: s3.Bucket;
  readonly glueDatabaseName: string;
  readonly athenaWorkgroupName: string;
}
```

---

### 3.3 IngestionStack

**Purpose:** Build and deploy all ingestion-layer components — the Lambda Orchestrator, ECS cluster, Fargate task definitions for each scraper portal, and the EventBridge Scheduler rule that triggers the weekly pipeline run.

**Dependencies:** StorageStack (raw images bucket ARN for IAM policy), NetworkStack (VPC, security groups, subnets).

**Key CDK Constructs:**

| Construct | Class | Notes |
|---|---|---|
| ECR repo (orchestrator) | `ecr.Repository` | `blacksmith/lambda-orchestrator` |
| ECR repo (scraper) | `ecr.Repository` | `blacksmith/scraper` (single repo, PORTAL_ID env var) |
| Lambda Orchestrator | `lambda.DockerImageFunction` | 512 MB, 5 min timeout, private subnet |
| ECS Cluster | `ecs.Cluster` | `blacksmith-scrapers-{env}`, container insights enabled |
| Fargate Task Definition | `ecs.FargateTaskDefinition` | 1 vCPU / 2 GB, one per portal OR single def with env override |
| EventBridge Scheduler | `scheduler.CfnSchedule` | `cron(0 6 ? * MON *)` |

**Important Configuration:**

- The scraper container image is a single ECR repository (`blacksmith/scraper`). The Lambda Orchestrator passes `PORTAL_ID`, `SEED_URL`, and `S3_OUTPUT_PREFIX` as container environment overrides when calling `ecs:RunTask`. This approach keeps the ECR repository count to 2 (orchestrator + scraper) while still allowing per-portal configuration.
- The EventBridge Scheduler uses a flexible time window of 15 minutes (`flexibleTimeWindow: { mode: 'FLEXIBLE', maximumWindowInMinutes: 15 }`) to reduce thundering-herd pressure on ECS cluster scale-out.
- The Lambda Orchestrator's execution role grants `ecs:RunTask` scoped to the scraper task definition ARN and `iam:PassRole` scoped to the Fargate task execution role ARN — not a wildcard.

**IAM — Lambda Orchestrator Execution Role:**

```typescript
orchestratorRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowEcsRunTask',
  effect: iam.Effect.ALLOW,
  actions: ['ecs:RunTask'],
  resources: [scraperTaskDefinition.taskDefinitionArn],
}));

orchestratorRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowPassTaskRole',
  effect: iam.Effect.ALLOW,
  actions: ['iam:PassRole'],
  resources: [
    scraperTaskDefinition.taskRole.roleArn,
    scraperTaskDefinition.executionRole!.roleArn,
  ],
}));

orchestratorRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowSecretsRead',
  effect: iam.Effect.ALLOW,
  actions: ['secretsmanager:GetSecretValue'],
  resources: [`arn:aws:secretsmanager:us-east-1:${this.account}:secret:blacksmith/portals/*`],
}));
```

**IAM — Fargate Scraper Task Role:**

```typescript
scraperTaskRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowRawImageWrite',
  effect: iam.Effect.ALLOW,
  actions: ['s3:PutObject'],
  resources: [`${props.rawImagesBucket.bucketArn}/raw-images/*`],
}));

scraperTaskRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowPortalCredentialsRead',
  effect: iam.Effect.ALLOW,
  actions: ['secretsmanager:GetSecretValue'],
  resources: [`arn:aws:secretsmanager:us-east-1:${this.account}:secret:blacksmith/portals/*`],
}));
```

---

### 3.4 ProcessingStack

**Purpose:** Deploy the image analysis pipeline — the Lambda Processor Docker function, the Step Functions state machine that maps over batched S3 events, and the EventBridge rule that routes S3 object-created events to the state machine.

**Dependencies:** StorageStack (raw images bucket, processed bucket), NetworkStack (VPC, security groups).

**Key CDK Constructs:**

| Construct | Class | Notes |
|---|---|---|
| ECR repo (processor) | `ecr.Repository` | `blacksmith/lambda-image-processor` |
| Lambda Processor | `lambda.DockerImageFunction` | 1024 MB, 5 min timeout, private subnet |
| Step Functions State Machine | `sfn.StateMachine` | Standard workflow; Map state, MaxConcurrency 10 |
| EventBridge Rule | `events.Rule` | Source: `aws.s3`, detail prefix: `raw-images/` |

**Important Configuration:**

- The Step Functions Map state iterates over the list of new S3 object keys received in the EventBridge event payload. `MaxConcurrency` is set to 10 to stay safely within the Bedrock Nova Pro 2 `InvokeModel` default quota of 100 RPM in us-east-1.
- The S3 raw-images bucket must have `eventBridgeEnabled: true` (set in StorageStack) to route object-created events to the default EventBridge event bus.
- The EventBridge rule filters on `source: ['aws.s3']`, `detail-type: ['Object Created']`, and `detail.bucket.name` matching the raw images bucket name, with an object key prefix filter of `raw-images/`.

**IAM — Lambda Processor Execution Role:**

```typescript
processorRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowRawImageRead',
  effect: iam.Effect.ALLOW,
  actions: ['s3:GetObject'],
  resources: [`${props.rawImagesBucket.bucketArn}/raw-images/*`],
}));

processorRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowProcessedWrite',
  effect: iam.Effect.ALLOW,
  actions: ['s3:PutObject'],
  resources: [`${props.processedBucket.bucketArn}/processed/*`],
}));

processorRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowBedrockInvoke',
  effect: iam.Effect.ALLOW,
  actions: ['bedrock:InvokeModel'],
  resources: [
    `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v2:0`,
  ],
}));
```

---

### 3.5 ConversationalStack

**Purpose:** Deploy the conversational layer — the Action Group Lambda, the Bedrock Agent, and the Action Group linkage between them.

**Dependencies:** StorageStack (processed bucket, Athena results bucket, Glue database name, Athena workgroup name), NetworkStack (VPC, security groups).

**Key CDK Constructs:**

| Construct | Class | Notes |
|---|---|---|
| ECR repo (action-group) | `ecr.Repository` | `blacksmith/lambda-action-group` |
| Action Group Lambda | `lambda.DockerImageFunction` | 512 MB, 30 s timeout, private subnet |
| Bedrock Agent | `bedrock.CfnAgent` | L1 CloudFormation construct |
| Bedrock Agent Action Group | `bedrock.CfnAgentActionGroup` | Linked to Action Group Lambda |
| Bedrock Agent Alias | `bedrock.CfnAgentAlias` | `live` alias pointing to latest agent version |

**Important Configuration:**

- The Bedrock Agent is provisioned using the L1 `CfnAgent` construct because the CDK L2 Bedrock construct library does not yet cover Agents at GA. The `agentResourceRoleArn` must be a dedicated IAM role that trusts `bedrock.amazonaws.com`.
- The `CfnAgentAlias` is required to invoke the agent programmatically. The alias is created with `routingConfiguration` pointing to the agent version that CDK creates on deploy.
- A `CfnAgentActionGroup` links the Lambda ARN and an inline OpenAPI schema that describes the three query operations: `query_trends`, `compare_portals`, and `trend_over_time`.

**IAM — Action Group Lambda Execution Role:**

```typescript
actionGroupRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowAthenaQuery',
  effect: iam.Effect.ALLOW,
  actions: [
    'athena:StartQueryExecution',
    'athena:GetQueryExecution',
    'athena:GetQueryResults',
  ],
  resources: [
    `arn:aws:athena:us-east-1:${this.account}:workgroup/${props.athenaWorkgroupName}`,
  ],
}));

actionGroupRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowGlueRead',
  effect: iam.Effect.ALLOW,
  actions: ['glue:GetTable', 'glue:GetDatabase'],
  resources: [
    `arn:aws:glue:us-east-1:${this.account}:catalog`,
    `arn:aws:glue:us-east-1:${this.account}:database/${props.glueDatabaseName}`,
    `arn:aws:glue:us-east-1:${this.account}:table/${props.glueDatabaseName}/*`,
  ],
}));

actionGroupRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowAthenaResultsRead',
  effect: iam.Effect.ALLOW,
  actions: ['s3:GetObject', 's3:PutObject', 's3:ListBucket'],
  resources: [
    props.athenaResultsBucket.bucketArn,
    `${props.athenaResultsBucket.bucketArn}/*`,
  ],
}));

actionGroupRole.addToPolicy(new iam.PolicyStatement({
  sid: 'AllowProcessedRead',
  effect: iam.Effect.ALLOW,
  actions: ['s3:GetObject', 's3:ListBucket'],
  resources: [
    props.processedBucket.bucketArn,
    `${props.processedBucket.bucketArn}/*`,
  ],
}));
```

---

## 4. Docker Lambda Pattern

All three Lambda functions use `lambda.DockerImageFunction` with `lambda.DockerImageCode.fromImageAsset()`. CDK builds the Docker image locally during `cdk synth` (or `cdk deploy`), tags it, and pushes it to the ECR repository it creates automatically under the hood. No manual `docker build` or `docker push` commands are needed.

### Dockerfile Pattern (Python 3.12 Lambda)

Every Lambda Dockerfile under `src/lambdas/<name>/` follows this structure:

```dockerfile
FROM public.ecr.aws/lambda/python:3.12
COPY requirements.txt .
RUN pip install -r requirements.txt --no-cache-dir
COPY handler.py .
CMD ["handler.lambda_handler"]
```

The base image `public.ecr.aws/lambda/python:3.12` is the AWS-provided Lambda runtime image. It includes the Lambda Runtime Interface Client (RIC), so no additional entrypoint shim is needed.

### CDK Definition — Lambda Orchestrator

```typescript
// lib/ingestion-stack.ts

import * as cdk from 'aws-cdk-lib';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-cloudwatch';
import * as path from 'path';
import { Construct } from 'constructs';
import { NetworkStackOutputs } from './network-stack';
import { StorageStackOutputs } from './storage-stack';

export interface IngestionStackProps extends cdk.StackProps {
  readonly env_name: string;
  readonly network: NetworkStackOutputs;
  readonly storage: StorageStackOutputs;
}

export class IngestionStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: IngestionStackProps) {
    super(scope, id, props);

    const { env_name, network, storage } = props;

    // ------------------------------------------------------------------
    // IAM execution role for the orchestrator Lambda
    // ------------------------------------------------------------------
    const orchestratorRole = new iam.Role(this, 'OrchestratorRole', {
      roleName: `blacksmith-orchestrator-role-${env_name}`,
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
      managedPolicies: [
        iam.ManagedPolicy.fromAwsManagedPolicyName(
          'service-role/AWSLambdaVPCAccessExecutionRole',
        ),
      ],
    });

    // Scope ECS RunTask to the specific task definition ARN — added after
    // scraperTaskDefinition is created (see IngestionStack full source).
    // IAM statements shown in section 3.3 are added here in the real code.

    // ------------------------------------------------------------------
    // CloudWatch log group (explicit — enables retention control)
    // ------------------------------------------------------------------
    const orchestratorLogGroup = new logs.LogGroup(this, 'OrchestratorLogs', {
      logGroupName: `/aws/lambda/blacksmith-orchestrator-${env_name}`,
      retention: env_name === 'prod'
        ? logs.RetentionDays.THREE_MONTHS
        : logs.RetentionDays.ONE_WEEK,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // ------------------------------------------------------------------
    // Lambda Orchestrator — Docker image built from local asset
    // ------------------------------------------------------------------
    const orchestratorFn = new lambda.DockerImageFunction(
      this,
      'OrchestratorFn',
      {
        functionName: `blacksmith-orchestrator-${env_name}`,

        // CDK builds the image from this directory, tags it, and pushes
        // it to a CDK-managed ECR repository during `cdk deploy`.
        code: lambda.DockerImageCode.fromImageAsset(
          path.join(__dirname, '../src/lambdas/orchestrator'),
          {
            // Pass build args if needed (e.g., a package version pin).
            // buildArgs: { SOME_ARG: 'value' },

            // Use the default platform (linux/amd64) to match Lambda.
            platform: lambda.Architecture.X86_64 as any,
          },
        ),

        memorySize: 512,
        timeout: cdk.Duration.minutes(5),
        role: orchestratorRole,

        // VPC placement — private subnet, shared Lambda security group.
        vpc: network.vpc,
        vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
        securityGroups: [network.lambdaSecurityGroup],

        // Explicit log group keeps retention in IaC.
        logGroup: orchestratorLogGroup,

        // Runtime environment variables injected at deploy time.
        // Secrets are fetched at Lambda invocation time via SDK — not here.
        environment: {
          ENV: env_name,
          ECS_CLUSTER_ARN: '', // filled after cluster creation below
          SCRAPER_TASK_DEFINITION_ARN: '', // filled after task def creation
          RAW_IMAGES_BUCKET: storage.rawImagesBucket.bucketName,
          AWS_ACCOUNT_ID: this.account,
        },

        // Tracing for operational visibility.
        tracing: lambda.Tracing.ACTIVE,

        architecture: lambda.Architecture.X86_64,
      },
    );
  }
}
```

### How the Image Asset Works

When CDK synthesizes the app, `DockerImageCode.fromImageAsset()` records the local directory path in the CloudFormation asset manifest. During `cdk deploy`:

1. CDK CLI runs `docker build` in the specified directory using the local `Dockerfile`.
2. The resulting image is tagged with the asset hash.
3. CDK CLI pushes the image to the CDK bootstrap ECR repository (created by `cdk bootstrap`) in the format `cdk-hnb659fds-container-assets-{account}-{region}`.
4. The Lambda function's `ImageUri` property in CloudFormation points to this ECR URI.

No separate CI/CD step is needed to push Lambda images — `cdk deploy` handles it end-to-end.

---

## 5. ECS Fargate Pattern

The scraper Fargate tasks are defined in IngestionStack. The Lambda Orchestrator calls `ecs:RunTask` at runtime with container environment overrides to pass per-portal configuration. CDK only defines the task definition structure; the actual task launch is a runtime `boto3` call inside the Lambda handler.

### Fargate Task Definition (CDK)

```typescript
// lib/ingestion-stack.ts (continued)

import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as ecr from 'aws-cdk-lib/aws-ecr';

// ------------------------------------------------------------------
// ECR repository for the shared scraper image
// ------------------------------------------------------------------
const scraperRepo = new ecr.Repository(this, 'ScraperRepo', {
  repositoryName: 'blacksmith/scraper',
  removalPolicy: cdk.RemovalPolicy.RETAIN,
  lifecycleRules: [
    {
      // Keep only the 5 most recent images to control ECR storage cost.
      maxImageCount: 5,
      description: 'Keep last 5 images',
    },
  ],
});

// ------------------------------------------------------------------
// ECS Cluster
// ------------------------------------------------------------------
const scraperCluster = new ecs.Cluster(this, 'ScraperCluster', {
  clusterName: `blacksmith-scrapers-${env_name}`,
  vpc: network.vpc,
  containerInsights: true,
});

// ------------------------------------------------------------------
// IAM roles for Fargate task
// ------------------------------------------------------------------
const scraperTaskRole = new iam.Role(this, 'ScraperTaskRole', {
  roleName: `blacksmith-scraper-task-role-${env_name}`,
  assumedBy: new iam.ServicePrincipal('ecs-tasks.amazonaws.com'),
});

// Permissions shown in section 3.3 are added to scraperTaskRole here.
storage.rawImagesBucket.grantPut(scraperTaskRole, 'raw-images/*');

const scraperExecutionRole = new iam.Role(this, 'ScraperExecutionRole', {
  roleName: `blacksmith-scraper-exec-role-${env_name}`,
  assumedBy: new iam.ServicePrincipal('ecs-tasks.amazonaws.com'),
  managedPolicies: [
    iam.ManagedPolicy.fromAwsManagedPolicyName(
      'service-role/AmazonECSTaskExecutionRolePolicy',
    ),
  ],
});

// Grant ECR pull access for the scraper image.
scraperRepo.grantPull(scraperExecutionRole);

// ------------------------------------------------------------------
// Fargate Task Definition
// ------------------------------------------------------------------
const scraperTaskDef = new ecs.FargateTaskDefinition(
  this,
  'ScraperTaskDef',
  {
    family: `blacksmith-scraper-${env_name}`,
    cpu: 1024,        // 1 vCPU
    memoryLimitMiB: 2048,  // 2 GB
    taskRole: scraperTaskRole,
    executionRole: scraperExecutionRole,
  },
);

// Container definition references the ECR image.
// The image tag used here is 'latest'; CI/CD overrides this with
// the commit SHA tag at build time via the imageTag parameter.
const scraperContainer = scraperTaskDef.addContainer('ScraperContainer', {
  image: ecs.ContainerImage.fromEcrRepository(scraperRepo, 'latest'),
  logging: ecs.LogDrivers.awsLogs({
    logGroup: new logs.LogGroup(this, 'ScraperLogGroup', {
      logGroupName: `/ecs/blacksmith-scraper-${env_name}`,
      retention: env_name === 'prod'
        ? logs.RetentionDays.THREE_MONTHS
        : logs.RetentionDays.ONE_WEEK,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    }),
    streamPrefix: 'scraper',
  }),
  // Default environment variables present on every task run.
  // PORTAL_ID, SEED_URL, and S3_OUTPUT_PREFIX are injected as
  // container overrides at runtime by the Lambda Orchestrator.
  environment: {
    AWS_DEFAULT_REGION: 'us-east-1',
    RAW_IMAGES_BUCKET: storage.rawImagesBucket.bucketName,
  },
});
```

### How the Lambda Orchestrator Launches Fargate Tasks at Runtime

Inside `src/lambdas/orchestrator/handler.py`, the Orchestrator calls `ecs:RunTask` once per portal with container environment overrides:

```python
import boto3, os

ecs = boto3.client('ecs')

PORTALS = [
    {'id': 'asos',         'seed_url': 'https://www.asos.com/women/new-in/'},
    {'id': 'revolve',      'seed_url': 'https://www.revolve.com/new-arrivals/'},
    {'id': 'farfetch',     'seed_url': 'https://www.farfetch.com/shopping/women/new-in/'},
    {'id': 'net-a-porter', 'seed_url': 'https://www.net-a-porter.com/en-gb/shop/new-arrivals/'},
    {'id': 'ssense',       'seed_url': 'https://www.ssense.com/en-gb/women/new-arrivals'},
    {'id': 'shein',        'seed_url': 'https://www.shein.com/New-in-a-392.html'},
    {'id': 'zara',         'seed_url': 'https://www.zara.com/uk/en/woman-new-in-l1180.html'},
    {'id': 'hm',           'seed_url': 'https://www2.hm.com/en_gb/ladies/new-arrivals/'},
]

def lambda_handler(event, context):
    week_id = event.get('week_id', compute_iso_week())
    tasks = []
    for portal in PORTALS:
        resp = ecs.run_task(
            cluster=os.environ['ECS_CLUSTER_ARN'],
            taskDefinition=os.environ['SCRAPER_TASK_DEFINITION_ARN'],
            launchType='FARGATE',
            networkConfiguration={
                'awsvpcConfiguration': {
                    'subnets': os.environ['PRIVATE_SUBNET_IDS'].split(','),
                    'securityGroups': [os.environ['ECS_SECURITY_GROUP_ID']],
                    'assignPublicIp': 'DISABLED',
                }
            },
            overrides={
                'containerOverrides': [
                    {
                        'name': 'ScraperContainer',
                        'environment': [
                            {'name': 'PORTAL_ID',       'value': portal['id']},
                            {'name': 'SEED_URL',        'value': portal['seed_url']},
                            {'name': 'S3_OUTPUT_PREFIX','value': f"raw-images/{week_id}/{portal['id']}/"},
                            {'name': 'WEEK_ID',         'value': week_id},
                        ],
                    }
                ]
            },
        )
        tasks.append({'portal': portal['id'], 'taskArn': resp['tasks'][0]['taskArn']})
    return {'launched': tasks}
```

The Orchestrator does not wait for tasks to complete — it fires all 8 in parallel and returns. Task completion is tracked implicitly through S3 object arrivals.

---

## 6. Cross-Stack References

CDK cross-stack references are handled via typed TypeScript props interfaces. Each stack declares an output interface (e.g., `NetworkStackOutputs`) and passes a concrete instance of it to dependent stacks at instantiation time in `bin/app.ts`.

### Why Props, Not SSM

Using props instead of SSM lookups provides:

- **Type safety** — TypeScript catches missing or mis-typed references at compile time, not at deploy time.
- **Deterministic synthesis** — `cdk synth` does not make AWS SDK calls to resolve SSM values, so the synthesized template is reproducible offline.
- **Explicit dependency graph** — CDK knows at synthesis time which stacks depend on which, enabling correct deployment ordering without `--exclusively` flags.

The trade-off is that all dependent stacks must be deployed in a single `cdk deploy --all` invocation (or in the correct order manually). This is acceptable for this project's scope.

### `bin/app.ts` — Wiring All Stacks

```typescript
// bin/app.ts

import * as cdk from 'aws-cdk-lib';
import { Aspects } from 'aws-cdk-lib';
import { AwsSolutionsChecks } from 'cdk-nag';
import { NetworkStack } from '../lib/network-stack';
import { StorageStack } from '../lib/storage-stack';
import { IngestionStack } from '../lib/ingestion-stack';
import { ProcessingStack } from '../lib/processing-stack';
import { ConversationalStack } from '../lib/conversational-stack';

const app = new cdk.App();

// Read deployment environment from CDK context.
// Usage: cdk deploy --all -c env=prod
const env_name = app.node.tryGetContext('env') ?? 'dev';

if (!['dev', 'prod'].includes(env_name)) {
  throw new Error(`Invalid env context value: "${env_name}". Must be "dev" or "prod".`);
}

const awsEnv: cdk.Environment = {
  account: process.env.CDK_DEFAULT_ACCOUNT,
  region: 'us-east-1',
};

// -----------------------------------------------------------------------
// Stack instantiation — dependency order determines CloudFormation output
// -----------------------------------------------------------------------
const networkStack = new NetworkStack(app, `Blacksmith-Network-${env_name}`, {
  env: awsEnv,
  env_name,
});

const storageStack = new StorageStack(app, `Blacksmith-Storage-${env_name}`, {
  env: awsEnv,
  env_name,
  network: networkStack.outputs,
});

const ingestionStack = new IngestionStack(app, `Blacksmith-Ingestion-${env_name}`, {
  env: awsEnv,
  env_name,
  network: networkStack.outputs,
  storage: storageStack.outputs,
});

const processingStack = new ProcessingStack(app, `Blacksmith-Processing-${env_name}`, {
  env: awsEnv,
  env_name,
  network: networkStack.outputs,
  storage: storageStack.outputs,
});

const conversationalStack = new ConversationalStack(
  app,
  `Blacksmith-Conversational-${env_name}`,
  {
    env: awsEnv,
    env_name,
    network: networkStack.outputs,
    storage: storageStack.outputs,
  },
);

// -----------------------------------------------------------------------
// Cost tags applied at app level — propagate to all stacks and resources
// -----------------------------------------------------------------------
cdk.Tags.of(app).add('Project', 'blacksmith-bridge');
cdk.Tags.of(app).add('Environment', env_name);
cdk.Tags.of(app).add('ManagedBy', 'cdk');
cdk.Tags.of(app).add('Owner', 'blacksmith-research');

// -----------------------------------------------------------------------
// cdk-nag security checks (see section 9)
// -----------------------------------------------------------------------
Aspects.of(app).add(new AwsSolutionsChecks({ verbose: true }));
```

### Stack Output Interface Pattern

Each stack exposes its outputs as a typed interface property:

```typescript
// lib/network-stack.ts

export interface NetworkStackOutputs {
  readonly vpc: ec2.Vpc;
  readonly ecsSecurityGroup: ec2.SecurityGroup;
  readonly lambdaSecurityGroup: ec2.SecurityGroup;
  readonly privateSubnetIds: string[];
}

export class NetworkStack extends cdk.Stack {
  public readonly outputs: NetworkStackOutputs;

  constructor(scope: Construct, id: string, props: NetworkStackBaseProps) {
    super(scope, id, props);

    const vpc = new ec2.Vpc(this, 'Vpc', {
      vpcName: `blacksmith-vpc-${props.env_name}`,
      maxAzs: 2,
      natGateways: 1,
      subnetConfiguration: [
        {
          name: 'public',
          subnetType: ec2.SubnetType.PUBLIC,
          cidrMask: 24,
        },
        {
          name: 'private',
          subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS,
          cidrMask: 24,
        },
      ],
    });

    // VPC Endpoints
    vpc.addGatewayEndpoint('S3Endpoint', {
      service: ec2.GatewayVpcEndpointAwsService.S3,
    });

    vpc.addInterfaceEndpoint('BedrockEndpoint', {
      service: new ec2.InterfaceVpcEndpointService(
        `com.amazonaws.us-east-1.bedrock-runtime`,
        443,
      ),
      privateDnsEnabled: true,
    });

    vpc.addInterfaceEndpoint('EcrApiEndpoint', {
      service: ec2.InterfaceVpcEndpointAwsService.ECR,
      privateDnsEnabled: true,
    });

    vpc.addInterfaceEndpoint('EcrDkrEndpoint', {
      service: ec2.InterfaceVpcEndpointAwsService.ECR_DOCKER,
      privateDnsEnabled: true,
    });

    vpc.addInterfaceEndpoint('CloudWatchLogsEndpoint', {
      service: ec2.InterfaceVpcEndpointAwsService.CLOUDWATCH_LOGS,
      privateDnsEnabled: true,
    });

    const ecsSecurityGroup = new ec2.SecurityGroup(this, 'EcsSecurityGroup', {
      securityGroupName: `blacksmith-ecs-sg-${props.env_name}`,
      vpc,
      description: 'Security group for ECS Fargate scraper tasks',
      allowAllOutbound: false,
    });
    ecsSecurityGroup.addEgressRule(
      ec2.Peer.anyIpv4(),
      ec2.Port.tcp(443),
      'Allow HTTPS outbound',
    );

    const lambdaSecurityGroup = new ec2.SecurityGroup(
      this,
      'LambdaSecurityGroup',
      {
        securityGroupName: `blacksmith-lambda-sg-${props.env_name}`,
        vpc,
        description: 'Security group for Lambda functions in VPC',
        allowAllOutbound: false,
      },
    );
    lambdaSecurityGroup.addEgressRule(
      ec2.Peer.anyIpv4(),
      ec2.Port.tcp(443),
      'Allow HTTPS outbound',
    );

    this.outputs = {
      vpc,
      ecsSecurityGroup,
      lambdaSecurityGroup,
      privateSubnetIds: vpc.privateSubnets.map((s) => s.subnetId),
    };
  }
}
```

This pattern — `public readonly outputs: StackOutputs` — is consistent across all five stacks, making dependent stack props straightforward to compose.

---

## 7. Deployment Commands

### Prerequisites

1. AWS CLI configured with credentials for the target account.
2. Docker daemon running locally (required to build Lambda and ECS container images).
3. Node.js 20+ and npm installed.
4. CDK CLI installed globally: `npm install -g aws-cdk`.

```bash
# Install project dependencies
npm install

# Compile TypeScript to JavaScript (CDK CLI also does this automatically)
npx tsc
```

### Bootstrap

CDK bootstrap must be run once per AWS account/region combination before the first deploy. It creates the CDK toolkit stack (`CDKToolkit`) that holds the S3 staging bucket and ECR repository used for asset uploads.

```bash
# Bootstrap the us-east-1 region for CDK deployments
cdk bootstrap aws://<ACCOUNT_ID>/us-east-1
```

The default bootstrap qualifier (`hnb659fds`) is used. If multiple CDK apps share the same account, specify a custom qualifier to avoid toolkit stack conflicts:

```bash
cdk bootstrap \
  --qualifier blacksmith \
  --cloudformation-execution-policies arn:aws:iam::aws:policy/AdministratorAccess \
  aws://<ACCOUNT_ID>/us-east-1
```

If a custom qualifier is used, add it to `cdk.json`:

```json
{
  "app": "npx ts-node --prefer-ts-exts bin/app.ts",
  "toolkitStackName": "CDKToolkit-Blacksmith",
  "bootstrap": {
    "qualifier": "blacksmith"
  }
}
```

### Synthesize

Generate CloudFormation templates without deploying. Use this to review the templates before applying changes.

```bash
# Synthesize all stacks for dev environment
cdk synth -c env=dev

# Synthesize a specific stack
cdk synth Blacksmith-Network-dev -c env=dev

# Output templates to a directory for review
cdk synth -c env=dev --output ./cdk.out.dev
```

### Diff

Show what will change before deploying.

```bash
# Diff all stacks against the current deployed state
cdk diff --all -c env=dev

# Diff a single stack
cdk diff Blacksmith-Processing-dev -c env=dev
```

### Deploy

```bash
# Deploy all stacks — CDK resolves the correct order automatically
cdk deploy --all -c env=dev

# Deploy all stacks to production
cdk deploy --all -c env=prod

# Deploy a single stack (useful during development)
cdk deploy Blacksmith-Network-dev -c env=dev

# Deploy multiple specific stacks
cdk deploy \
  Blacksmith-Network-dev \
  Blacksmith-Storage-dev \
  -c env=dev

# Deploy with change set approval prompt disabled (CI/CD use only)
cdk deploy --all -c env=prod --require-approval never
```

### Destroy

```bash
# Destroy all dev stacks (does not touch prod; bucket removal policy = DESTROY for dev)
cdk destroy --all -c env=dev

# Destroy a single stack
cdk destroy Blacksmith-Ingestion-dev -c env=dev
```

Note: production S3 buckets have `RemovalPolicy.RETAIN` — they will be orphaned from the CloudFormation stack on `cdk destroy` and must be deleted manually.

### Useful Flags

| Flag | Purpose |
|---|---|
| `--profile <name>` | Use a named AWS CLI profile |
| `--output <dir>` | Write synthesized templates to a custom directory |
| `--exclusively` | Deploy only the named stacks, without dependencies |
| `--hotswap` | Fast Lambda/ECS deployments by updating in place (dev only; bypasses CloudFormation) |
| `--watch` | Re-deploy automatically when source files change (dev only) |

---

## 8. Environment Configuration

### CDK Context for Deploy-Time Configuration

Non-secret deploy-time configuration is stored in `cdk.json` under the `context` key. Context values are available in all stacks via `app.node.tryGetContext('key')` or `this.node.tryGetContext('key')`.

```json
{
  "app": "npx ts-node --prefer-ts-exts bin/app.ts",
  "@aws-cdk/aws-lambda:recognizeLayerVersion": true,
  "@aws-cdk/core:checkSecretUsage": true,
  "@aws-cdk/aws-ecs:enableImdsV2": true,
  "context": {
    "env": "dev",
    "bedrockModelId": "amazon.nova-pro-v2:0",
    "scraperPortals": [
      "asos", "revolve", "farfetch", "net-a-porter",
      "ssense", "shein", "zara", "hm"
    ],
    "stepFunctionsMaxConcurrency": 10,
    "lambdaProcessorMemoryMb": {
      "dev": 512,
      "prod": 1024
    },
    "logRetentionDays": {
      "dev": 7,
      "prod": 90
    }
  }
}
```

The `env` default in `cdk.json` is `dev`. Override at the command line with `-c env=prod` to target production. This means local synthesis without any flags operates against dev without risk of accidentally modifying production.

### Reading Context in Stacks

```typescript
// Read env from context in bin/app.ts
const env_name = app.node.tryGetContext('env') ?? 'dev';

// Read a nested context value inside a stack
const maxConcurrency = Number(
  this.node.tryGetContext('stepFunctionsMaxConcurrency') ?? 10,
);

const processorMemory = (
  this.node.tryGetContext('lambdaProcessorMemoryMb') as Record<string, number>
)[env_name] ?? 512;
```

### Secrets Manager for Runtime Secrets

Secrets that Lambda functions or Fargate tasks need at runtime are stored in AWS Secrets Manager, not in CDK context or environment variables. CDK only stores the secret name pattern — the secret value itself is never in the CDK app.

**Secret naming convention:**

```
blacksmith/portals/{portal-id}/credentials    # e.g., blacksmith/portals/asos/credentials
blacksmith/config/scraper-settings            # non-portal-specific runtime config
```

**Referencing a secret ARN in CDK (for IAM policy construction):**

```typescript
// Construct the secret ARN pattern for IAM — does not retrieve the secret value.
const portalSecretsArn = `arn:aws:secretsmanager:us-east-1:${this.account}:secret:blacksmith/portals/*`;

orchestratorRole.addToPolicy(new iam.PolicyStatement({
  actions: ['secretsmanager:GetSecretValue'],
  resources: [portalSecretsArn],
}));
```

**Fetching a secret at Lambda/ECS runtime (Python):**

```python
import boto3, json

sm = boto3.client('secretsmanager', region_name='us-east-1')

def get_portal_credentials(portal_id: str) -> dict:
    response = sm.get_secret_value(
        SecretId=f'blacksmith/portals/{portal_id}/credentials'
    )
    return json.loads(response['SecretString'])
```

### Summary: CDK Context vs Secrets Manager

| Configuration Type | Storage Location | Accessed By |
|---|---|---|
| Environment name (dev/prod) | CDK context (`cdk.json` or `-c env=`) | CDK synth/deploy |
| Bedrock model ID | CDK context | CDK constructs |
| Portal list, concurrency settings | CDK context | CDK constructs |
| Lambda memory, timeout, log retention | CDK context (per-env map) | CDK constructs |
| Portal login credentials | Secrets Manager | Lambda/ECS at runtime |
| API keys for authenticated portals | Secrets Manager | Lambda/ECS at runtime |
| Scraper runtime configuration | Secrets Manager | ECS tasks at runtime |

---

## 9. Security

### cdk-nag Integration

[cdk-nag](https://github.com/cdklabs/cdk-nag) performs static analysis of CDK constructs against AWS security best practices rule packs. The `AwsSolutionsChecks` rule pack is applied to the entire app in `bin/app.ts`:

```typescript
import { Aspects } from 'aws-cdk-lib';
import { AwsSolutionsChecks, NagSuppressions } from 'cdk-nag';

Aspects.of(app).add(new AwsSolutionsChecks({ verbose: true }));
```

By default, cdk-nag violations emit as warnings. To make the dev build fail on violations (enforcing the rules in CI), set `logIgnores: false` and configure the CDK pipeline to treat synthesis warnings as errors.

### Installation

```bash
npm install cdk-nag --save-dev
```

### Suppression Pattern

Some cdk-nag findings are acceptable by design and need to be suppressed with documented justification. Suppressions are added at the construct level (preferred) or the stack level.

**Suppress at construct level (most precise):**

```typescript
import { NagSuppressions } from 'cdk-nag';

// Example: Lambda Orchestrator uses an inline policy rather than a managed policy.
// AwsSolutions-IAM5 flags wildcard resource in the Secrets Manager policy.
// Justified: the portal ID is not known at synth time; the resource pattern
// blacksmith/portals/* scopes to exactly this project's secrets.
NagSuppressions.addResourceSuppressions(
  orchestratorRole,
  [
    {
      id: 'AwsSolutions-IAM5',
      reason:
        'Secrets Manager wildcard is scoped to blacksmith/portals/* prefix. ' +
        'Portal IDs are runtime values, not known at CDK synth time.',
      appliesTo: [
        'Resource::arn:aws:secretsmanager:us-east-1:<AWS::AccountId>:secret:blacksmith/portals/*',
      ],
    },
  ],
  true, // apply to child constructs (inline policies)
);
```

**Suppress at stack level (use sparingly — only for framework-generated resources):**

```typescript
NagSuppressions.addStackSuppressions(ingestionStack, [
  {
    id: 'AwsSolutions-L1',
    reason:
      'All Lambda functions use Docker image runtimes (DockerImageFunction). ' +
      'The runtime version is controlled by the base image tag in the Dockerfile, ' +
      'not by a Lambda runtime setting. CDK reports this finding because it cannot ' +
      'inspect the Dockerfile base image at synth time.',
  },
]);
```

### Common cdk-nag Findings and Resolutions

| Finding ID | Description | Resolution for This Project |
|---|---|---|
| `AwsSolutions-L1` | Lambda not using latest runtime | Suppress — DockerImageFunction manages runtime via Dockerfile base image |
| `AwsSolutions-IAM5` | IAM policy allows wildcard resource | Suppress with documented resource pattern justification (e.g., `blacksmith/portals/*`) |
| `AwsSolutions-S1` | S3 bucket missing server access logs | Add `serverAccessLogsBucket` to each bucket, or suppress with cost justification for non-prod |
| `AwsSolutions-SFN1` | Step Functions missing X-Ray tracing | Enable: set `tracingEnabled: true` on `sfn.StateMachine` |
| `AwsSolutions-ECS2` | ECS task definition missing read-only root filesystem | Add `readonlyRootFilesystem: true` to Fargate container definition |
| `AwsSolutions-VPC7` | VPC flow logs not enabled | Enable VPC flow logs: `vpc.addFlowLog('FlowLog')` |

### Enabling VPC Flow Logs (Recommended)

```typescript
vpc.addFlowLog('VpcFlowLog', {
  destination: ec2.FlowLogDestination.toCloudWatchLogs(
    new logs.LogGroup(this, 'VpcFlowLogGroup', {
      logGroupName: `/vpc/blacksmith-${props.env_name}/flow-logs`,
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    }),
  ),
  trafficType: ec2.FlowLogTrafficType.ALL,
});
```

---

## 10. Cost Tagging

### Tags Applied at App Level

Tags applied to the CDK `App` object propagate to every CloudFormation resource in every stack. This provides a baseline cost allocation tag set that covers all billable resources without per-stack configuration.

```typescript
// bin/app.ts — applied after all stacks are instantiated

cdk.Tags.of(app).add('Project',     'blacksmith-bridge');
cdk.Tags.of(app).add('Environment', env_name);          // 'dev' or 'prod'
cdk.Tags.of(app).add('ManagedBy',   'cdk');
cdk.Tags.of(app).add('Owner',       'blacksmith-research');
cdk.Tags.of(app).add('CostCenter',  'bridge-program');
```

### Per-Stack Layer Tags

In addition to the app-level tags, each stack adds a `Layer` tag to support cost breakdown by architectural layer (e.g., separate ingestion spend from processing spend):

```typescript
// lib/ingestion-stack.ts constructor
cdk.Tags.of(this).add('Layer', 'ingestion');

// lib/processing-stack.ts constructor
cdk.Tags.of(this).add('Layer', 'processing');

// lib/conversational-stack.ts constructor
cdk.Tags.of(this).add('Layer', 'conversational');

// lib/storage-stack.ts constructor
cdk.Tags.of(this).add('Layer', 'storage');

// lib/network-stack.ts constructor
cdk.Tags.of(this).add('Layer', 'network');
```

### Activating Cost Allocation Tags in AWS Billing

CDK tags are applied to CloudFormation resources but do not appear in AWS Cost Explorer until they are activated as cost allocation tags in the Billing console.

Steps to activate:
1. Open the AWS Billing console → **Cost allocation tags**.
2. Under **AWS-generated tags**, activate `aws:cloudformation:stack-name` (optional, useful for per-stack breakdown).
3. Under **User-defined tags**, activate: `Project`, `Environment`, `Layer`, `Owner`, `CostCenter`.
4. Allow 24 hours for tags to propagate into Cost Explorer.

### AWS Budgets Alert

Set a monthly budget alert via the CDK app using `budgets.CfnBudget`:

```typescript
// lib/storage-stack.ts or a dedicated governance stack

import * as budgets from 'aws-cdk-lib/aws-budgets';

new budgets.CfnBudget(this, 'MonthlyBudget', {
  budget: {
    budgetName: `blacksmith-bridge-monthly-${env_name}`,
    budgetType: 'COST',
    timeUnit: 'MONTHLY',
    budgetLimit: {
      amount: env_name === 'prod' ? 500 : 100,
      unit: 'USD',
    },
    costFilters: {
      TagKeyValue: [`user:Project$blacksmith-bridge`],
    },
  },
  notificationsWithSubscribers: [
    {
      notification: {
        notificationType: 'ACTUAL',
        comparisonOperator: 'GREATER_THAN',
        threshold: 80,
        thresholdType: 'PERCENTAGE',
      },
      subscribers: [
        {
          subscriptionType: 'EMAIL',
          address: 'ops@blacksmith-research.com',
        },
      ],
    },
  ],
});
```

This budget triggers an email alert when actual spend for the `blacksmith-bridge` project tag exceeds 80% of the monthly threshold ($400 for prod, $80 for dev).

---

*Document prepared for Blacksmith Research — BRIDGE Program. CDK infrastructure design aligned with solution architecture v1.0.*
