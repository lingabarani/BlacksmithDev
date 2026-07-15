import * as cdk from 'aws-cdk-lib';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as iam from 'aws-cdk-lib/aws-iam';
import { Construct } from 'constructs';
import * as path from 'path';
import { DockerLambda } from './constructs/docker-lambda';
import { NetworkStackOutputs } from './network-stack';
import { StorageStackOutputs } from './storage-stack';
import * as bedrock from 'aws-cdk-lib/aws-bedrock';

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

    // Bedrock Agent execution role
    const agentRole = new iam.Role(this, 'BedrockAgentRole', {
      assumedBy: new iam.ServicePrincipal('bedrock.amazonaws.com'),
      inlinePolicies: {
        BedrockAgentPolicy: new iam.PolicyDocument({
          statements: [
            new iam.PolicyStatement({
              actions: ['bedrock:InvokeModel'],
              resources: [
                'arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0'
              ],
            }),
          ],
        }),
      },
    });

    // Bedrock Agent
    const agent = new bedrock.CfnAgent(this, 'FashionTrendsAgent', {
      agentName: `blacksmith-trends-agent-${props.env_name}`,
      description: 'Fashion trends analytics agent for Blacksmith BRIDGE program',
      foundationModel: 'amazon.nova-pro-v1:0',
      instruction: `You are an expert fashion trends data analyst for the Blacksmith BRIDGE program. Your primary job is to answer user questions about fashion trends, colors, patterns, and garments by querying the Blacksmith Data Lake. You have access to an Action Group that can run SQL queries against the fashion trends database in Amazon Athena. When a user asks a question, you must use your action group to query the database, analyze the results returned, and provide a clear, business-friendly answer to the user.`,
      agentResourceRoleArn: agentRole.roleArn,
      autoPrepare: true,
      actionGroups: [
        {
          actionGroupName: 'trend-query-action-group',
          actionGroupExecutor: {
            lambda: actionGroupLambda.fn.functionArn,
          },
          actionGroupState: 'ENABLED',
          functionSchema: {
            functions: [
              {
                name: 'queryCurrentTrends',
                description: 'Returns current trends from the database.',
                parameters: {
                  attribute_type: {
                    type: 'string',
                    description: 'The trend to look for, like color or pattern.',
                    required: true,
                  },
                },
              },
            ],
          },
        },
      ],
    });

    // Grant Bedrock permission to invoke the Action Group Lambda
    actionGroupLambda.fn.addPermission('AllowBedrockInvoke', {
      principal: new iam.ServicePrincipal('bedrock.amazonaws.com'),
      action: 'lambda:InvokeFunction',
      sourceArn: agent.attrAgentArn,
    });

    new cdk.CfnOutput(this, 'ActionGroupLambdaArn', {
      value: actionGroupLambda.fn.functionArn,
      description: 'Action Group Lambda ARN',
    });
    
    new cdk.CfnOutput(this, 'BedrockAgentId', {
      value: agent.attrAgentId,
      description: 'The Bedrock Agent ID',
    });
  }
}
