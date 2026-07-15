import * as cdk from 'aws-cdk-lib';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as glue from 'aws-cdk-lib/aws-glue';
import * as athena from 'aws-cdk-lib/aws-athena';
import { Construct } from 'constructs';

export interface StorageStackProps extends cdk.StackProps {
  readonly env_name: string;
}

export interface StorageStackOutputs {
  readonly rawBucket: s3.IBucket;
  readonly processedBucket: s3.IBucket;
  readonly athenaResultsBucket: s3.IBucket;
  readonly glueDatabaseName: string;
  readonly athenaWorkgroupName: string;
}

export class StorageStack extends cdk.Stack {
  public readonly outputs: StorageStackOutputs;

  constructor(scope: Construct, id: string, props: StorageStackProps) {
    super(scope, id, props);

    const rawBucket = new s3.Bucket(this, 'RawImages', {
      bucketName: `blacksmith-raw-images-${props.env_name}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      versioned: false,
      eventBridgeEnabled: true,
      lifecycleRules: [{ expiration: cdk.Duration.days(90) }],
      removalPolicy: cdk.RemovalPolicy.RETAIN,
    });

    const processedBucket = new s3.Bucket(this, 'Processed', {
      bucketName: `blacksmith-processed-${props.env_name}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      versioned: true,
      removalPolicy: cdk.RemovalPolicy.RETAIN,
    });

    const athenaResultsBucket = new s3.Bucket(this, 'AthenaResults', {
      bucketName: `blacksmith-athena-results-${props.env_name}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      lifecycleRules: [{ expiration: cdk.Duration.days(30) }],
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const glueDatabaseName = `fashion_trends_${props.env_name}`;
    new glue.CfnDatabase(this, 'GlueDatabase', {
      catalogId: this.account,
      databaseInput: {
        name: glueDatabaseName,
      },
    });

    new athena.CfnWorkGroup(this, 'AthenaWorkgroup', {
      name: `blacksmith-${props.env_name}`,
      workGroupConfiguration: {
        resultConfiguration: {
          outputLocation: `s3://${athenaResultsBucket.bucketName}/`,
        },
        bytesScannedCutoffPerQuery: 1_073_741_824, // 1 GB
        enforceWorkGroupConfiguration: true,
      },
    });

    this.outputs = { rawBucket, processedBucket, athenaResultsBucket, glueDatabaseName, athenaWorkgroupName: `blacksmith-${props.env_name}` };
  }
}
