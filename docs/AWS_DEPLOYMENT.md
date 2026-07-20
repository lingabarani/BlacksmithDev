# AWS Production Mode

In AWS Production Mode, the Blacksmith project runs as a highly scalable, serverless scraping fleet. The orchestration is handled by AWS Lambda, execution by ECS Fargate, and storage by Amazon S3.

## Architecture Overview

* **Scheduling**: Amazon EventBridge triggers the Orchestrator Lambda.
* **Orchestration**: A Python Lambda function (`src/lambdas/orchestrator/handler.py`) receives a list of portals to scrape and launches an ECS Fargate task for each.
* **Execution**: ECS Fargate runs the containerized Playwright scrapers (`src/scrapers/{portal}/Dockerfile`).
* **Storage**: `S3Writer` handles writing raw images and metadata directly to an S3 bucket.

## Activating AWS Mode

AWS Mode is the default mode for the framework. To explicitly enable it via the environment:

```env
RUN_MODE=aws
```

*(Note: When deployed to AWS, the `RUN_MODE` does not need to be manually specified if `S3_BUCKET` is present and it is running in ECS, as the codebase defaults to production behavior).*

## Deployment

The AWS infrastructure is managed entirely via AWS CDK (TypeScript).

1. **Prerequisites**
   Ensure you have AWS CLI configured and Node dependencies installed:
   ```bash
   npm install
   ```

2. **Synthesize CDK Template**
   Verify the infrastructure configuration:
   ```bash
   npx cdk synth
   ```

3. **Deploy**
   Deploy the stacks to your AWS account. This will build the Docker images, push them to ECR, deploy the Lambda orchestrator, and configure the EventBridge schedule:
   ```bash
   npx cdk deploy --all
   ```

## Switching Modes

The codebase is unified (`src/scrapers/base/scraper_base/portal_runner.py`). The application uses a Storage Provider abstraction (`S3Writer` vs `LocalWriter`) to handle output dynamically based on `RUN_MODE`.

* When `RUN_MODE=local`, output flows to the local filesystem.
* When `RUN_MODE=aws` (or is unset), output flows to Amazon S3 using `boto3`.

No code changes are required to deploy the scrapers to AWS after testing them locally. Simply deploy via CDK, and the infrastructure will automatically run the containers in AWS Mode.
