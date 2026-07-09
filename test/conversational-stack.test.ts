import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { NetworkStack } from '../lib/network-stack';
import { StorageStack } from '../lib/storage-stack';
import { ConversationalStack } from '../lib/conversational-stack';

function buildStack() {
  const app = new cdk.App({ context: { env: 'test' } });
  const network = new NetworkStack(app, 'Net');
  const storage = new StorageStack(app, 'Storage', { env_name: 'test' });
  return new ConversationalStack(app, 'Conversational', {
    env_name: 'test',
    network: network.outputs,
    storage: storage.outputs,
  });
}

test('ConversationalStack produces ActionGroupLambdaArn output', () => {
  const template = Template.fromStack(buildStack());
  template.hasOutput('ActionGroupLambdaArn', {});
});
