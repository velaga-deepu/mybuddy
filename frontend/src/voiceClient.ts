import { fetchAuthSession } from 'aws-amplify/auth';
import { fromBase64, levelOf, MicCapture, PcmPlayer, toBase64 } from './audio';
import type { AppConfig } from './config';

export type ServerMsg =
  | { type: 'ready' }
  | { type: 'transcript'; role: 'user' | 'assistant'; text: string; final: boolean }
  | { type: 'emotion'; label: string; confidence?: number }
  | { type: 'interrupted' }
  | { type: 'error'; reason: string };

export interface VoiceHandlers {
  onMessage: (msg: ServerMsg) => void;
  onState: (state: 'connecting' | 'live' | 'closed', detail?: string) => void;
  onLevel?: (level: number) => void;
  onSpeaking?: (speaking: boolean) => void;
}

function base64Url(s: string): string {
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/**
 * One conversation with the voice runtime over WebSocket.
 *
 * Auth: the Cognito access token goes in Sec-WebSocket-Protocol, because browsers can't set an
 * Authorization header on a WebSocket. This is the browser OAuth form documented in
 * https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-websocket.html
 */
export class VoiceSession {
  private ws?: WebSocket;
  private mic = new MicCapture();
  private player = new PcmPlayer();
  private speakingTimer?: number;

  constructor(private cfg: AppConfig, private handlers: VoiceHandlers) {}

  async start(voice = 'tiffany'): Promise<void> {
    this.handlers.onState('connecting');
    await this.player.resume();

    let url: string;
    let protocols: string[] | undefined;

    if (this.cfg.localMode && this.cfg.voiceLocalUrl) {
      // Local dev: connect directly to the local voice agent, no Cognito token needed.
      url = this.cfg.voiceLocalUrl;
      protocols = undefined;
    } else {
      const token = (await fetchAuthSession()).tokens?.accessToken?.toString();
      if (!token) throw new Error('Not signed in');
      const sessionId = crypto.randomUUID();
      url =
        `wss://bedrock-agentcore.${this.cfg.region}.amazonaws.com/runtimes/` +
        `${encodeURIComponent(this.cfg.voiceRuntimeArn)}/ws` +
        `?X-Amzn-Bedrock-AgentCore-Runtime-Session-Id=${sessionId}`;
      protocols = [`base64UrlBearerAuthorization.${base64Url(token)}`, 'base64UrlBearerAuthorization'];
    }

    const ws = protocols ? new WebSocket(url, protocols) : new WebSocket(url);
    this.ws = ws;

    let received = 0;
    ws.onopen = async () => {
      console.info('[myBuddy] websocket open', { protocol: ws.protocol });
      ws.send(JSON.stringify({ type: 'start', voice }));
      try {
        await this.mic.start((pcm) => {
          this.handlers.onLevel?.(levelOf(pcm));
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'audio', pcm_b64: toBase64(pcm) }));
        });
        let wasSpeaking = false;
        this.speakingTimer = window.setInterval(() => {
          const now = this.player.playing;
          if (now !== wasSpeaking) this.handlers.onSpeaking?.((wasSpeaking = now));
        }, 150);
        this.handlers.onState('live');
      } catch (e) {
        this.handlers.onState('closed', `Microphone unavailable: ${(e as Error).message}`);
        ws.close();
      }
    };
    ws.onmessage = (ev) => {
      received += 1;
      const msg = JSON.parse(ev.data as string) as ServerMsg & { pcm_b64?: string };
      if ((msg as { type: string }).type !== 'audio') console.info('[myBuddy] message', msg.type, msg.type === 'error' ? msg : '');
      if ((msg as { type: string }).type === 'audio' && msg.pcm_b64) {
        this.player.play(fromBase64(msg.pcm_b64));
        return;
      }
      if (msg.type === 'interrupted') this.player.flush();
      this.handlers.onMessage(msg);
    };
    ws.onclose = (ev) => {
      console.info('[myBuddy] websocket closed', { code: ev.code, reason: ev.reason, clean: ev.wasClean, received });
      window.clearInterval(this.speakingTimer);
      void this.mic.stop();
      this.handlers.onState('closed', ev.code === 1000 ? undefined : `Connection closed (code ${ev.code}${ev.reason ? `: ${ev.reason}` : ''})`);
    };
    ws.onerror = (ev) => {
      console.error('[myBuddy] websocket error', ev);
      this.handlers.onState('closed', 'Could not connect to myBuddy');
    };
  }

  async stop(): Promise<void> {
    console.info('[myBuddy] stop requested');
    window.clearInterval(this.speakingTimer);
    try {
      if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: 'stop' }));
    } finally {
      this.ws?.close(1000);
      await this.mic.stop();
      await this.player.close();
    }
  }
}
