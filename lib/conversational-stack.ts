import * as cdk from 'aws-cdk-lib';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as iam from 'aws-cdk-lib/aws-iam';
import { Construct } from 'constructs';
import * as path from 'path';
import { DockerLambda } from './constructs/docker-lambda';
import { NetworkStackOutputs } from './network-stack';
import { StorageStackOutputs } from './storage-stack';

export interface ConversationalStackProps extends cdk.StackProps {
  readonly network: NetworkStackOutputs;
  readonly storage: StorageStackOutputs;
  readonly env_name: string;
}

export class ConversationalStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: ConversationalStackProps) {
    super(scope, id, props);

    const actionGroupLambda = new DockerLambda(this, 'ActionGroupLambda', {
      assetPath: path.join(__dirname, '../src/lambdas/action-group'),
      vpc: props.network.vpc,
      securityGroups: [props.network.lambdaSecurityGroup],
      memorySize: 512,
      timeout: cdk.Duration.seconds(30),
      logRetention: logs.RetentionDays.ONE_MONTH,
      environment: {
        ATHENA_WORKGROUP: `blacksmith-${props.env_name}`,
        GLUE_DATABASE: props.storage.glueDatabaseName,
        ATHENA_RESULTS_BUCKET: (props.storage.athenaResultsBucket as any).bucketName,
      },
    });

    // Grant Athena + Glue + S3 read access
    actionGroupLambda.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: [
        'athena:StartQueryExecution',
        'athena:GetQueryExecution',
        'athena:GetQueryResults',
        'glue:GetTable',
        'glue:GetPartitions',
      ],
      resources: ['*'],
    }));
    props.storage.athenaResultsBucket.grantReadWrite(actionGroupLambda.fn);
    props.storage.processedBucket.grantRead(actionGroupLambda.fn);

    // Bedrock Agent is provisioned via the console / custom resource (Phase 4)
    // Placeholder output for agent Lambda ARN
    new cdk.CfnOutput(this, 'ActionGroupLambdaArn', {
      value: actionGroupLambda.fn.functionArn,
      description: 'ARN to register as the Action Group Lambda in Bedrock Agent',
    });
  }
}
