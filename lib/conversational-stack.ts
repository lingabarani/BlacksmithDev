import * as cdk from 'aws-cdk-lib';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as bedrock from 'aws-cdk-lib/aws-bedrock';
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

    // ── Action Group Lambda ──────────────────────────────────────────────────
    const actionGroupLambda = new DockerLambda(this, 'ActionGroupLambda', {
      assetPath: path.join(__dirname, '../src/lambdas/action-group'),
      vpc: props.network.vpc,
      securityGroups: [props.network.lambdaSecurityGroup],
      memorySize: 512,
      timeout: cdk.Duration.seconds(60),
      logRetention: logs.RetentionDays.ONE_MONTH,
      environment: {
        ATHENA_WORKGROUP: props.storage.athenaWorkgroupName,
        GLUE_DATABASE: props.storage.glueDatabaseName,
        ATHENA_RESULTS_BUCKET: (props.storage.athenaResultsBucket as any).bucketName,
      },
    });

    // Grant Athena + Glue + S3 access
    actionGroupLambda.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: [
        'athena:StartQueryExecution',
        'athena:GetQueryExecution',
        'athena:GetQueryResults',
      ],
      resources: [
        `arn:aws:athena:us-east-1:${this.account}:workgroup/${props.storage.athenaWorkgroupName}`,
      ],
    }));
    actionGroupLambda.fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['glue:GetTable', 'glue:GetDatabase', 'glue:GetPartitions'],
      resources: [
        `arn:aws:glue:us-east-1:${this.account}:catalog`,
        `arn:aws:glue:us-east-1:${this.account}:database/${props.storage.glueDatabaseName}`,
        `arn:aws:glue:us-east-1:${this.account}:table/${props.storage.glueDatabaseName}/*`,
      ],
    }));
    props.storage.athenaResultsBucket.grantReadWrite(actionGroupLambda.fn);
    props.storage.processedBucket.grantRead(actionGroupLambda.fn);

    // ── Bedrock Agent IAM Role ───────────────────────────────────────────────
    const agentRole = new iam.Role(this, 'BedrockAgentRole', {
      roleName: `blacksmith-agent-role-${props.env_name}`,
      assumedBy: new iam.ServicePrincipal('bedrock.amazonaws.com'),
    });
    agentRole.addToPolicy(new iam.PolicyStatement({
      actions: ['bedrock:InvokeModel'],
      resources: ['arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0'],
    }));

    // ── Bedrock Agent (L1 CfnAgent) ─────────────────────────────────────────
    const agent = new bedrock.CfnAgent(this, 'TrendAgent', {
      agentName: `blacksmith-trends-agent-${props.env_name}`,
      agentResourceRoleArn: agentRole.roleArn,
      foundationModel: 'amazon.nova-pro-v1:0',
      instruction: `You are a fashion trends analyst for the Blacksmith Fashion Trends Bridge platform. You answer natural-language questions about fashion trend data collected weekly from 8 portals (ASOS, Revolve, Zara, H&M, Hypebeast, Vogue, Mango, Shein).

Available data dimensions:
- Trend parameters: predominant_color, pattern, design (silhouette, sleeves, neckline, details, length, waist_rise)
- Taxonomy: category (Hombre/Mujer/Infantil), position (Prenda superior/Prenda inferior/Calzado), subcategory (Ropa exterior/Ropa interior), garment_type
- Temporal: weekly data with week_id format YYYY-WNN
- Portals: asos, revolve, zara, hm, hypebeast, vogue, mango, shein

Use the TrendQueryActionGroup to query the data. Synthesize results into clear, insightful answers in the same language the user asks in. Include specific percentages and comparisons when available.`,
      idleSessionTtlInSeconds: 600,
      actionGroups: [{
        actionGroupName: 'TrendQueryActionGroup',
        actionGroupExecutor: {
          lambda: actionGroupLambda.fn.functionArn,
        },
        functionSchema: {
          functions: [
            {
              name: 'queryCurrentTrends',
              description: 'Query current week trend presence for a given attribute type with optional segment filters',
              parameters: {
                parameter: { type: 'string', description: 'Trend attribute: predominant_color, pattern, or design attribute type', required: true },
                category: { type: 'string', description: 'Filter: Hombre, Mujer, or Infantil', required: false },
                garment_type: { type: 'string', description: 'Filter: specific garment type', required: false },
              },
            },
            {
              name: 'queryTrendHistory',
              description: 'Track how a specific attribute value changed over past weeks',
              parameters: {
                parameter: { type: 'string', description: 'Trend dimension to query', required: true },
                attribute: { type: 'string', description: 'Specific value to track (e.g., animal print)', required: true },
                weeks: { type: 'integer', description: 'Number of past weeks (default 4)', required: false },
              },
            },
            {
              name: 'comparePortals',
              description: 'Compare trend attribute distribution across portals',
              parameters: {
                parameter: { type: 'string', description: 'Trend dimension to compare', required: true },
                category: { type: 'string', description: 'Filter: Hombre, Mujer, or Infantil', required: false },
              },
            },
            {
              name: 'getEmergingTrends',
              description: 'Find emerging trends with significant growth vs prior week',
              parameters: {
                parameter: { type: 'string', description: 'Trend dimension to check', required: true },
                threshold: { type: 'string', description: 'Minimum presence % to qualify', required: false },
              },
            },
          ],
        },
      }],
    });

    // ── Bedrock Agent Action Group ───────────────────────────────────────────
    // Grant Bedrock permission to invoke the Action Group Lambda
    actionGroupLambda.fn.addPermission('BedrockAgentInvoke', {
      principal: new iam.ServicePrincipal('bedrock.amazonaws.com'),
      action: 'lambda:InvokeFunction',
      sourceArn: agent.attrAgentArn,
    });

    // ── Bedrock Agent Alias (for invocation) ─────────────────────────────────
    new bedrock.CfnAgentAlias(this, 'TrendAgentAlias', {
      agentId: agent.attrAgentId,
      agentAliasName: 'live',
    });

    // ── Outputs ──────────────────────────────────────────────────────────────
    new cdk.CfnOutput(this, 'ActionGroupLambdaArn', {
      value: actionGroupLambda.fn.functionArn,
      description: 'ARN of the Action Group Lambda',
    });
    new cdk.CfnOutput(this, 'AgentId', {
      value: agent.attrAgentId,
      description: 'Bedrock Agent ID',
    });
  }
}
