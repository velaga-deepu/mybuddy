import * as path from 'path';
import { CfnOutput, Duration, Stack, type StackProps } from 'aws-cdk-lib';
import * as agentcore from 'aws-cdk-lib/aws-bedrockagentcore';
import type * as cognito from 'aws-cdk-lib/aws-cognito';
import { Platform } from 'aws-cdk-lib/aws-ecr-assets';
import * as iam from 'aws-cdk-lib/aws-iam';
import type { Construct } from 'constructs';

const AGENTS_DIR = path.join(__dirname, '..', '..', 'agents', 'app');
const SONIC_MODEL_ID = 'amazon.nova-2-5-sonic';

export interface AgentsStackProps extends StackProps {
  readonly userPool: cognito.IUserPool;
  readonly webClient: cognito.IUserPoolClient;
}

/**
 * The two AgentCore runtimes (design.md §3):
 * - SER: speech emotion recognition, IAM-only, called by the voice runtime.
 * - Voice: WebSocket relay to Nova Sonic, gated by the myBuddy Cognito user pool.
 *
 * Images are built locally by the CDK toolkit (Docker required) for linux/arm64.
 */
export class AgentsStack extends Stack {
  readonly voiceRuntime: agentcore.Runtime;
  readonly serRuntime: agentcore.Runtime;

  constructor(scope: Construct, id: string, props: AgentsStackProps) {
    super(scope, id, props);

    this.serRuntime = new agentcore.Runtime(this, 'SerRuntime', {
      runtimeName: 'myBuddySer',
      description: 'mybuddy speech emotion recognition (wav2vec2 + prosody), IAM-only',
      agentRuntimeArtifact: agentcore.AgentRuntimeArtifact.fromAsset(path.join(AGENTS_DIR, 'ser'), {
        platform: Platform.LINUX_ARM64,
      }),
      platformVersion: agentcore.PlatformVersion.V2,
      // Warms the model before the V2 snapshot (memory) and the files after it (disk): app/ser/main.py
      buildHooks: { warmup: agentcore.LifecycleHook.httpPost({ path: '/warmup', port: 8080 }) },
      lifecycleConfiguration: {
        idleRuntimeSessionTimeout: Duration.minutes(15),
        maxLifetime: Duration.hours(1),
      },
      environmentVariables: { LOG_LEVEL: 'INFO', TORCH_THREADS: '2' },
    });

    this.voiceRuntime = new agentcore.Runtime(this, 'VoiceRuntime', {
      runtimeName: 'myBuddyVoice',
      description: 'mybuddy voice agent: relays browser audio to Nova Sonic (WebSocket /ws)',
      agentRuntimeArtifact: agentcore.AgentRuntimeArtifact.fromAsset(path.join(AGENTS_DIR, 'voice'), {
        platform: Platform.LINUX_ARM64,
      }),
      platformVersion: agentcore.PlatformVersion.V2,
      // Only access tokens issued to the myBuddy web client are accepted (client_id claim check).
      authorizerConfiguration: agentcore.RuntimeAuthorizerConfiguration.usingCognito(props.userPool, [props.webClient]),
      lifecycleConfiguration: {
        idleRuntimeSessionTimeout: Duration.minutes(5),
        maxLifetime: Duration.hours(1),
      },
      environmentVariables: {
        SONIC_MODEL_ID,
        MYBUDDY_REGION: this.region,
        LOG_LEVEL: 'INFO',
        SER_RUNTIME_ARN: this.serRuntime.agentRuntimeArn,
        SER_TIMEOUT_S: '3.0',
      },
    });

    // The InvokeModelWithBidirectionalStream API is authorized by the bedrock:InvokeModel IAM action
    // (IAM service reference for Amazon Bedrock); there is no separate bidirectional-stream action.
    this.voiceRuntime.addToRolePolicy(
      new iam.PolicyStatement({
        sid: 'InvokeNovaSonicBidirectional',
        actions: ['bedrock:InvokeModel'],
        resources: [`arn:${this.partition}:bedrock:${this.region}::foundation-model/${SONIC_MODEL_ID}*`],
      }),
    );
    // Covers the runtime ARN and runtimeArn/* (runtime-endpoint/DEFAULT), per the IAM service reference.
    this.serRuntime.grantInvokeRuntime(this.voiceRuntime);

    new CfnOutput(this, 'VoiceRuntimeArn', { value: this.voiceRuntime.agentRuntimeArn });
    new CfnOutput(this, 'VoiceRuntimeId', { value: this.voiceRuntime.agentRuntimeId });
    new CfnOutput(this, 'SerRuntimeArn', { value: this.serRuntime.agentRuntimeArn });
    new CfnOutput(this, 'SerRuntimeId', { value: this.serRuntime.agentRuntimeId });
  }
}
