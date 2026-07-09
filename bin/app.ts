#!/usr/bin/env node
import 'source-map-support/register';
import * as cdk from 'aws-cdk-lib';
import { NetworkStack } from '../lib/network-stack';
import { StorageStack } from '../lib/storage-stack';
import { IngestionStack } from '../lib/ingestion-stack';
import { ProcessingStack } from '../lib/processing-stack';
import { ConversationalStack } from '../lib/conversational-stack';

const app = new cdk.App();

const envName = app.node.tryGetContext('env') ?? 'dev';
const awsEnv = { account: process.env.CDK_DEFAULT_ACCOUNT, region: 'us-east-1' };

cdk.Tags.of(app).add('Project', 'BlacksmithFashionTrendsBridge');
cdk.Tags.of(app).add('ManagedBy', 'CDK');
cdk.Tags.of(app).add('Environment', envName);

const network = new NetworkStack(app, `Blacksmith-Network-${envName}`, { env: awsEnv });

const storage = new StorageStack(app, `Blacksmith-Storage-${envName}`, {
  env: awsEnv,
  env_name: envName,
});

new IngestionStack(app, `Blacksmith-Ingestion-${envName}`, {
  env: awsEnv,
  env_name: envName,
  network: network.outputs,
  storage: storage.outputs,
});

new ProcessingStack(app, `Blacksmith-Processing-${envName}`, {
  env: awsEnv,
  env_name: envName,
  network: network.outputs,
  storage: storage.outputs,
});

new ConversationalStack(app, `Blacksmith-Conversational-${envName}`, {
  env: awsEnv,
  env_name: envName,
  network: network.outputs,
  storage: storage.outputs,
});
