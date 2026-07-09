import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { NetworkStack } from '../lib/network-stack';

test('NetworkStack creates a VPC', () => {
  const app = new cdk.App({ context: { env: 'test' } });
  const stack = new NetworkStack(app, 'TestNetwork');
  const template = Template.fromStack(stack);
  template.resourceCountIs('AWS::EC2::VPC', 1);
});

test('NetworkStack creates Lambda and ECS security groups', () => {
  const app = new cdk.App({ context: { env: 'test' } });
  const stack = new NetworkStack(app, 'TestNetwork2');
  const template = Template.fromStack(stack);
  // 2 explicit SGs (Lambda + ECS) + 4 interface VPC endpoint SGs (Bedrock, ECR API, ECR Docker, CloudWatch)
  template.resourceCountIs('AWS::EC2::SecurityGroup', 6);
});
