import * as cdk from 'aws-cdk-lib';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as ecr_assets from 'aws-cdk-lib/aws-ecr-assets';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Construct } from 'constructs';

export interface FargateScraperProps {
  readonly cluster: ecs.ICluster;
  /** Path to the src/scrapers directory (build context root) */
  readonly scrapersContextPath: string;
  /** Subdirectory within scrapersContextPath for this portal's Dockerfile */
  readonly portalDockerfilePath: string;
  readonly portalId: string;
  readonly rawBucketName: string;
  readonly dedupTableName?: string;
  readonly cpu?: number;
  readonly memoryLimitMiB?: number;
}

export class FargateScraper extends Construct {
  public readonly taskDefinition: ecs.FargateTaskDefinition;

  constructor(scope: Construct, id: string, props: FargateScraperProps) {
    super(scope, id);

    const executionRole = new iam.Role(this, 'ExecutionRole', {
      assumedBy: new iam.ServicePrincipal('ecs-tasks.amazonaws.com'),
      managedPolicies: [
        iam.ManagedPolicy.fromAwsManagedPolicyName(
          'service-role/AmazonECSTaskExecutionRolePolicy'
        ),
      ],
    });

    const taskRole = new iam.Role(this, 'TaskRole', {
      assumedBy: new iam.ServicePrincipal('ecs-tasks.amazonaws.com'),
    });
    taskRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['s3:PutObject'],
        resources: [`arn:aws:s3:::${props.rawBucketName}/*`],
      })
    );
    taskRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['dynamodb:GetItem', 'dynamodb:PutItem', 'dynamodb:Query'],
        resources: ['*'],
      })
    );

    this.taskDefinition = new ecs.FargateTaskDefinition(this, 'TaskDef', {
      executionRole,
      taskRole,
      cpu: props.cpu ?? 1024,
      memoryLimitMiB: props.memoryLimitMiB ?? 2048,
    });

    const image = ecs.ContainerImage.fromAsset(props.scrapersContextPath, {
      file: `${props.portalDockerfilePath}/Dockerfile`,
      platform: ecr_assets.Platform.LINUX_AMD64,
    });

    const logGroup = new logs.LogGroup(this, 'LogGroup', {
      logGroupName: `/blacksmith/scrapers/${props.portalId}`,
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    this.taskDefinition.addContainer('ScraperContainer', {
      image,
      logging: ecs.LogDrivers.awsLogs({
        streamPrefix: props.portalId,
        logGroup,
      }),
      environment: {
        PORTAL_ID: props.portalId,
        S3_BUCKET: props.rawBucketName,
        DEDUP_TABLE_NAME: props.dedupTableName ?? '',
      },
    });
  }
}
