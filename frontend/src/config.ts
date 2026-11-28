export interface AppConfig {
  region: string;
  userPoolId: string;
  userPoolClientId: string;
  voiceRuntimeArn: string;
  /** Local dev: when set, the browser connects straight to this WebSocket (no Cognito, no AgentCore). */
  voiceLocalUrl?: string;
  /** Local dev: skip the Authenticator and run unauthenticated against voiceLocalUrl. */
  localMode?: boolean;
}

/** Loaded at runtime from /config.json, which infra/deploy.sh writes from the stack outputs. */
export async function loadConfig(): Promise<AppConfig> {
  const res = await fetch('/config.json', { cache: 'no-store' });
  // Dev servers and SPA rewrites answer a missing file with index.html, so check the type too.
  if (!res.ok || !(res.headers.get('content-type') ?? '').includes('json')) {
    throw new Error('config.json is missing. Run ./infra/deploy.sh, or create frontend/public/config.json for local dev.');
  }
  const cfg = (await res.json()) as Partial<AppConfig>;
  if (cfg.localMode && cfg.voiceLocalUrl) return cfg as AppConfig;
  for (const key of ['region', 'userPoolId', 'userPoolClientId', 'voiceRuntimeArn'] as const) {
    if (!cfg[key]) throw new Error(`config.json is missing "${key}"`);
  }
  return cfg as AppConfig;
}
