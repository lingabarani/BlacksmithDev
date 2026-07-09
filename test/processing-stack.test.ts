import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { NetworkStack } from '../lib/network-stack';
import { StorageStack } from '../lib/storage-stack';
import { ProcessingStack } from '../lib/processing-stack';

function buildStack() {
  const app = new cdk.App({ context: { env: 'test' } });
  const network = new NetworkStack(app, 'Net');
  const storage = new StorageStack(app, 'Storage', { env_name: 'test' });
  return new ProcessingStack(app, 'Processing', {
    env_name: 'test',
    network: network.outputs,
    storage: storage.outputs,
  });
}

test('ProcessingStack creates Step Functions state machine', () => {
  const template = Template.fromStack(buildStack());
  template.resourceCountIs('AWS::StepFunctions::StateMachine', 1);
});
