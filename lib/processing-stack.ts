import * as cdk from 'aws-cdk-lib';
import * as sfn from 'aws-cdk-lib/aws-stepfunctions';
import * as tasks from 'aws-cdk-lib/aws-stepfunctions-tasks';
import * as logs from 'aws-cdk-lib/aws-logs';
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
      },
    });

    // Step Functions: Map state over image batch
    const processImage = new tasks.LambdaInvoke(this, 'ProcessImage', {
      lambdaFunction: processor.fn,
      outputPath: '$.Payload',
    });

    const mapState = new sfn.Map(this, 'ProcessImageBatch', {
      maxConcurrency: 10,
      itemsPath: '$.images',
    }).itemProcessor(processImage);

    const logGroup = new logs.LogGroup(this, 'StateMachineLogGroup', {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    new sfn.StateMachine(this, 'ProcessingStateMachine', {
      stateMachineName: `blacksmith-processing-${props.env_name}`,
      definitionBody: sfn.DefinitionBody.fromChainable(mapState),
      logs: { destination: logGroup, level: sfn.LogLevel.ERROR },
    });
  }
}
