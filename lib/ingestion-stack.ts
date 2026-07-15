import * as cdk from 'aws-cdk-lib';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import { Construct } from 'constructs';
import * as path from 'path';
import { DockerLambda } from './constructs/docker-lambda';
import { FargateScraper } from './constructs/fargate-scraper';
import { NetworkStackOutputs } from './network-stack';
import { StorageStackOutputs } from './storage-stack';

export interface IngestionStackProps extends cdk.StackProps {
  readonly network: NetworkStackOutputs;
  readonly storage: StorageStackOutputs;
  readonly env_name: string;
}

const PORTALS = ['asos', 'revolve', 'zara', 'hm', 'hypebeast', 'vogue', 'mango', 'shein'];

export class IngestionStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: IngestionStackProps) {
    super(scope, id, props);

    // DynamoDB table for cross-week image deduplication
    const dedupTable = new dynamodb.Table(this, 'DedupRegistry', {
      tableName: `blacksmith-image-registry-${props.env_name}`,
      partitionKey: { name: 'sha256', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.RETAIN,
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
    });

    const cluster = new ecs.Cluster(this, 'ScrapersCluster', {
      clusterName: `blacksmith-scrapers-${props.env_name}`,
      vpc: props.network.vpc,
      containerInsightsV2: ecs.ContainerInsights.ENABLED,
    });

    const scrapersContextPath = path.join(__dirname, '../src/scrapers');

    // Create one Fargate task definition per portal
    PORTALS.forEach((portalId) => {
      new FargateScraper(this, `Scraper-${portalId}`, {
        cluster,
        scrapersContextPath,
        portalDockerfilePath: portalId,
        portalId,
        rawBucketName: (props.storage.rawBucket as s3.Bucket).bucketName,
        dedupTableName: dedupTable.tableName,
      });
    });

    // Lambda Orchestrator — triggers ECS tasks on schedule
    const orchestrator = new DockerLambda(this, 'Orchestrator', {
      assetPath: path.join(__dirname, '../src/lambdas/orchestrator'),
      vpc: props.network.vpc,
      securityGroups: [props.network.lambdaSecurityGroup],
      memorySize: 512,
      timeout: cdk.Duration.minutes(5),
      logRetention: logs.RetentionDays.ONE_MONTH,
      environment: {
        CLUSTER_ARN: cluster.clusterArn,
        RAW_BUCKET: (props.storage.rawBucket as s3.Bucket).bucketName,
        PORTALS: PORTALS.join(','),
        ENV_NAME: props.env_name,
        DEDUP_TABLE_NAME: dedupTable.tableName,
        MAX_IMAGES_PER_PORTAL: '300',
        SUBNET_IDS: props.network.vpc.privateSubnets.map(s => s.subnetId).join(','),
        SECURITY_GROUP_ID: props.network.ecsSecurityGroup.securityGroupId,
      },
    });

    // Grant orchestrator permission to run ECS tasks
    orchestrator.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['ecs:RunTask', 'ecs:DescribeTaskDefinition', 'ecs:ListTaskDefinitions', 'ecs:TagResource'],
      resources: ['*'],
    }));
    orchestrator.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['iam:PassRole'],
      resources: ['*'],
      conditions: {
        StringLike: { 'iam:PassedToService': 'ecs-tasks.amazonaws.com' },
      },
    }));

    // Grant scrapers access to dedup table
    dedupTable.grantReadWriteData(orchestrator.fn);

    // EventBridge Scheduler — weekly Monday 06:00 UTC
    new events.Rule(this, 'WeeklySchedule', {
      schedule: events.Schedule.cron({ weekDay: 'MON', hour: '6', minute: '0' }),
      targets: [new targets.LambdaFunction(orchestrator.fn)],
    });
  }
}
