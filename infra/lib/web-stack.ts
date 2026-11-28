import * as amplify from '@aws-cdk/aws-amplify-alpha';
import { CfnOutput, Stack, type StackProps } from 'aws-cdk-lib';
import * as assets from 'aws-cdk-lib/aws-s3-assets';
import type { Construct } from 'constructs';

export interface WebStackProps extends StackProps {
  /** Built frontend (frontend/dist), including the generated config.json. */
  readonly distDir: string;
}

/**
 * Amplify Hosting app "myBuddy", deployed from a zipped S3 asset (no git repository).
 * The site is a public static shell: it holds no secrets, and every agent call needs a Cognito sign-in.
 */
export class WebStack extends Stack {
  constructor(scope: Construct, id: string, props: WebStackProps) {
    super(scope, id, props);

    const app = new amplify.App(this, 'App', {
      appName: 'myBuddy',
      description: 'mybuddy POC frontend',
    });
    app.addCustomRule(amplify.CustomRule.SINGLE_PAGE_APPLICATION_REDIRECT);

    const site = new assets.Asset(this, 'Site', { path: props.distDir });
    const branch = app.addBranch('main', { asset: site, autoBuild: false });

    new CfnOutput(this, 'AppUrl', { value: `https://${branch.branchName}.${app.defaultDomain}` });
    new CfnOutput(this, 'AmplifyAppId', { value: app.appId });
  }
}
