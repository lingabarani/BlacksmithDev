import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { NetworkStack } from '../lib/network-stack';
import { StorageStack } from '../lib/storage-stack';
import { IngestionStack } from '../lib/ingestion-stack';

function buildStack() {
  const app = new cdk.App({ context: { env: 'test' } });
  const network = new NetworkStack(app, 'Net');
  const storage = new StorageStack(app, 'Storage', { env_name: 'test' });
  return new IngestionStack(app, 'Ingestion', {
    env_name: 'test',
    network: network.outputs,
    storage: storage.outputs,
  });
}

test('IngestionStack creates ECS cluster', () => {
  const template = Template.fromStack(buildStack());
  template.resourceCountIs('AWS::ECS::Cluster', 1);
});

test('IngestionStack creates EventBridge rule', () => {
  const template = Template.fromStack(buildStack());
  template.resourceCountIs('AWS::Events::Rule', 1);
});
