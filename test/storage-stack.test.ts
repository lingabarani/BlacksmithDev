import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { StorageStack } from '../lib/storage-stack';

test('StorageStack creates 3 S3 buckets', () => {
  const app = new cdk.App();
  const stack = new StorageStack(app, 'TestStorage', { env_name: 'test' });
  const template = Template.fromStack(stack);
  template.resourceCountIs('AWS::S3::Bucket', 3);
});

test('StorageStack creates Glue database', () => {
  const app = new cdk.App();
  const stack = new StorageStack(app, 'TestStorage2', { env_name: 'test' });
  const template = Template.fromStack(stack);
  template.resourceCountIs('AWS::Glue::Database', 1);
});
