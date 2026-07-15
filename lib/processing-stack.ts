import * as cdk from 'aws-cdk-lib';
import * as sfn from 'aws-cdk-lib/aws-stepfunctions';
import * as tasks from 'aws-cdk-lib/aws-stepfunctions-tasks';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as glue from 'aws-cdk-lib/aws-glue';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import { Construct } from 'constructs';
import * as path from 'path';
import { DockerLambda } from './constructs/docker-lambda';
import { NetworkStackOutputs } from './network-stack';
import { StorageStackOutputs } from './storage-stack';

export interface ProcessingStackProps extends cdk.StackProps {
  readonly network: NetworkStackOutputs;
  readonly storage: StorageStackOutputs;
  readonly env_name: string;
}

export class ProcessingStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: ProcessingStackProps) {
    super(scope, id, props);

    // ── Lambda Image Processor ───────────────────────────────────────────────
    const processor = new DockerLambda(this, 'ImageProcessor', {
      assetPath: path.join(__dirname, '../src/lambdas/image-processor'),
      vpc: props.network.vpc,
      securityGroups: [props.network.lambdaSecurityGroup],
      memorySize: 1024,
      timeout: cdk.Duration.minutes(5),
      logRetention: logs.RetentionDays.ONE_MONTH,
      environment: {
        RAW_BUCKET: (props.storage.rawBucket as any).bucketName,
        PROCESSED_BUCKET: (props.storage.processedBucket as any).bucketName,
        BEDROCK_MODEL_ID: 'amazon.nova-pro-v1:0',
        CONFIDENCE_THRESHOLD: '0.5',
      },
    });

    // Grant Bedrock invoke permission (scoped to Nova Pro 2)
    processor.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['bedrock:InvokeModel'],
      resources: [
        `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0`,
      ],
    }));
    // Grant S3 read/write
    props.storage.rawBucket.grantRead(processor.fn);
    props.storage.processedBucket.grantReadWrite(processor.fn);

    // ── Glue Table: image_analysis_results (Parquet, Hive partitioned) ───────
    new glue.CfnTable(this, 'ImageAnalysisResultsTable', {
      catalogId: this.account,
      databaseName: props.storage.glueDatabaseName,
      tableInput: {
        name: 'image_analysis_results',
        tableType: 'EXTERNAL_TABLE',
        parameters: {
          'classification': 'parquet',
          'parquet.compression': 'SNAPPY',
        },
        storageDescriptor: {
          location: `s3://${(props.storage.processedBucket as any).bucketName}/image-analysis-results/`,
          inputFormat: 'org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat',
          outputFormat: 'org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat',
          serdeInfo: {
            serializationLibrary: 'org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe',
          },
          columns: [
            { name: 'week', type: 'string' },
            { name: 'portal', type: 'string' },
            { name: 'category', type: 'string' },
            { name: 'position', type: 'string' },
            { name: 'subcategory', type: 'string' },
            { name: 'garment_type', type: 'string' },
            { name: 'predominant_color', type: 'string' },
            { name: 'pattern', type: 'string' },
            { name: 'design', type: 'array<string>' },
            { name: 'image_ref', type: 'string' },
            { name: 'confidence_score', type: 'double' },
            { name: 'image_id', type: 'string' },
            { name: 'source_url', type: 'string' },
            { name: 'scraped_at', type: 'string' },
            { name: 'processed_at', type: 'string' },
          ],
        },
        partitionKeys: [
          { name: 'week_id', type: 'string' },
          { name: 'portal_id', type: 'string' },
          { name: 'category', type: 'string' },
        ],
      },
    });

    // ── Step Functions: Map state with retry logic ────────────────────────────
    const processImage = new tasks.LambdaInvoke(this, 'ProcessImage', {
      lambdaFunction: processor.fn,
      outputPath: '$.Payload',
      retryOnServiceExceptions: true,
    });
    processImage.addRetry({
      errors: ['ThrottlingException', 'TooManyRequestsException', 'ServiceException'],
      interval: cdk.Duration.seconds(5),
      maxAttempts: 3,
      backoffRate: 2,
    });
    processImage.addCatch(new sfn.Pass(this, 'CatchProcessError', {
      resultPath: '$.error',
    }), { resultPath: '$.error' });

    const mapState = new sfn.Map(this, 'ProcessImageBatch', {
      maxConcurrency: 20,
      itemsPath: '$.images',
    }).itemProcessor(processImage);

    const logGroup = new logs.LogGroup(this, 'StateMachineLogGroup', {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const stateMachine = new sfn.StateMachine(this, 'ProcessingStateMachine', {
      stateMachineName: `blacksmith-processing-${props.env_name}`,
      definitionBody: sfn.DefinitionBody.fromChainable(mapState),
      logs: { destination: logGroup, level: sfn.LogLevel.ERROR },
      tracingEnabled: true,
    });

    // ── Glue Table: weekly_trend_aggregates (Parquet, Hive partitioned) ────────
    new glue.CfnTable(this, 'WeeklyTrendAggregatesTable', {
      catalogId: this.account,
      databaseName: props.storage.glueDatabaseName,
      tableInput: {
        name: 'weekly_trend_aggregates',
        tableType: 'EXTERNAL_TABLE',
        parameters: {
          'classification': 'parquet',
          'parquet.compression': 'SNAPPY',
        },
        storageDescriptor: {
          location: `s3://${(props.storage.processedBucket as any).bucketName}/weekly-trend-aggregates/`,
          inputFormat: 'org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat',
          outputFormat: 'org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat',
          serdeInfo: {
            serializationLibrary: 'org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe',
          },
          columns: [
            { name: 'portal_id', type: 'string' },
            { name: 'category', type: 'string' },
            { name: 'position', type: 'string' },
            { name: 'subcategory', type: 'string' },
            { name: 'garment_type', type: 'string' },
            { name: 'attribute_type', type: 'string' },
            { name: 'attribute_value', type: 'string' },
            { name: 'presence_pct', type: 'double' },
            { name: 'prev_week_pct', type: 'double' },
            { name: 'week_over_week_delta', type: 'double' },
            { name: 'trend_label', type: 'string' },
            { name: 'sample_size', type: 'bigint' },
            { name: 'computed_at', type: 'string' },
          ],
        },
        partitionKeys: [
          { name: 'week_id', type: 'string' },
        ],
      },
    });

    // ── Lambda Trend Aggregator ──────────────────────────────────────────────
    const aggregator = new DockerLambda(this, 'TrendAggregator', {
      assetPath: path.join(__dirname, '../src/lambdas/trend-aggregator'),
      vpc: props.network.vpc,
      securityGroups: [props.network.lambdaSecurityGroup],
      memorySize: 1024,
      timeout: cdk.Duration.minutes(10),
      logRetention: logs.RetentionDays.ONE_MONTH,
      environment: {
        GLUE_DATABASE: props.storage.glueDatabaseName,
        ATHENA_WORKGROUP: props.storage.athenaWorkgroupName,
        PROCESSED_BUCKET: (props.storage.processedBucket as any).bucketName,
        CONFIDENCE_THRESHOLD: '0.5',
        MIN_SAMPLE_SIZE: '5',
        MIN_NOISE_THRESHOLD_PCT: '1.0',
      },
    });

    // Grant aggregator Athena + Glue + S3 access
    aggregator.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: [
        'athena:StartQueryExecution',
        'athena:GetQueryExecution',
        'athena:GetQueryResults',
      ],
      resources: [
        `arn:aws:athena:us-east-1:${this.account}:workgroup/${props.storage.athenaWorkgroupName}`,
      ],
    }));
    aggregator.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['glue:GetTable', 'glue:GetDatabase', 'glue:GetPartitions'],
      resources: [
        `arn:aws:glue:us-east-1:${this.account}:catalog`,
        `arn:aws:glue:us-east-1:${this.account}:database/${props.storage.glueDatabaseName}`,
        `arn:aws:glue:us-east-1:${this.account}:table/${props.storage.glueDatabaseName}/*`,
      ],
    }));
    props.storage.processedBucket.grantReadWrite(aggregator.fn);
    props.storage.rawBucket.grantRead(aggregator.fn);
    (props.storage.athenaResultsBucket as any).grantReadWrite(aggregator.fn);

    // ── EventBridge Rule: Trigger aggregation on Tuesday (after Monday scraping + processing) ─
    new events.Rule(this, 'WeeklyAggregationSchedule', {
      schedule: events.Schedule.cron({ weekDay: 'TUE', hour: '12', minute: '0' }),
      targets: [new targets.LambdaFunction(aggregator.fn)],
    });

    // ── S3 Event → Step Functions Trigger ─────────────────────────────────────
    // S3 bucket has eventBridgeEnabled: true (set in StorageStack).
    // EventBridge rule routes Object Created events to the state machine.
    const s3EventRule = new events.Rule(this, 'RawImageCreatedRule', {
      eventPattern: {
        source: ['aws.s3'],
        detailType: ['Object Created'],
        detail: {
          bucket: { name: [(props.storage.rawBucket as any).bucketName] },
          object: { key: [{ prefix: 'raw-images/' }] },
        },
      },
    });

    // Transformer Lambda: batches S3 events into Step Functions input
    const triggerFn = new lambda.Function(this, 'ProcessingTrigger', {
      functionName: `blacksmith-processing-trigger-${props.env_name}`,
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'index.handler',
      code: lambda.Code.fromInline(`
import json
import os
import boto3

sfn = boto3.client('stepfunctions')
STATE_MACHINE_ARN = os.environ['STATE_MACHINE_ARN']

def handler(event, context):
    """Batch S3 object-created events into Step Functions execution."""
    detail = event.get('detail', {})
    bucket = detail.get('bucket', {}).get('name', '')
    key = detail.get('object', {}).get('key', '')
    
    # Only process .json metadata sidecars (they signal a complete image)
    if not key.endswith('.json'):
        return {'status': 'skipped', 'reason': 'not_metadata'}
    
    # Read the metadata to get image info
    s3 = boto3.client('s3')
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
        metadata = json.loads(resp['Body'].read())
    except Exception as e:
        return {'status': 'error', 'reason': str(e)}
    
    # Derive image key from metadata key
    image_key = key.replace('.json', '.jpg')
    s3_path = f's3://{bucket}/{image_key}'
    
    # Start Step Functions execution for this single image
    sfn_input = {
        'images': [{
            's3_path': s3_path,
            'metadata': metadata,
        }]
    }
    
    execution_name = metadata.get('image_id', key.split('/')[-1].replace('.json', ''))[:80]
    
    sfn.start_execution(
        stateMachineArn=STATE_MACHINE_ARN,
        name=execution_name,
        input=json.dumps(sfn_input),
    )
    return {'status': 'triggered', 'image': s3_path}
`),
      timeout: cdk.Duration.seconds(30),
      environment: {
        STATE_MACHINE_ARN: stateMachine.stateMachineArn,
      },
    });

    stateMachine.grantStartExecution(triggerFn);
    props.storage.rawBucket.grantRead(triggerFn);
    s3EventRule.addTarget(new targets.LambdaFunction(triggerFn));
  }
}
