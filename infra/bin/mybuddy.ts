#!/usr/bin/env node
import * as fs from 'fs';
import * as path from 'path';
import { App, Tags } from 'aws-cdk-lib';
import { AgentsStack } from '../lib/agents-stack';
import { AuthStack } from '../lib/auth-stack';
import { WebStack } from '../lib/web-stack';

const app = new App();

// The solution is deployed to us-east-1 only.
const env = { account: process.env.CDK_DEFAULT_ACCOUNT, region: 'us-east-1' };

const auth = new AuthStack(app, 'MyBuddyAuth', { env, description: 'mybuddy: Cognito user pool myBuddy' });
const agents = new AgentsStack(app, 'MyBuddyAgents', {
  env,
  description: 'mybuddy: AgentCore voice and SER runtimes',
  userPool: auth.userPool,
  webClient: auth.webClient,
});

// The web stack needs a built frontend that includes config.json (written by deploy.sh from the
// Auth and Agents stack outputs). It's skipped until that build exists.
const distDir = path.join(__dirname, '..', '..', 'frontend', 'dist');
if (fs.existsSync(path.join(distDir, 'config.json'))) {
  const web = new WebStack(app, 'MyBuddyWeb', { env, description: 'mybuddy: Amplify Hosting frontend', distDir });
  web.addDependency(agents);
}

Tags.of(app).add('project', 'mybuddy');
Tags.of(app).add('environment', 'poc');
