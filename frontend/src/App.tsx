import { useEffect, useRef, useState } from 'react';
import type { AppConfig } from './config';
import { Brand } from './Logo';
import { type ServerMsg, VoiceSession } from './voiceClient';

interface Line {
  role: 'user' | 'assistant';
  text: string;
}

type ConnState = 'idle' | 'connecting' | 'live' | 'closed';

export default function App({ cfg, username, signOut }: { cfg: AppConfig; username: string; signOut: () => void }) {
  const [consented, setConsented] = useState(false);
  const [state, setState] = useState<ConnState>('idle');
  const [detail, setDetail] = useState<string>();
  const [lines, setLines] = useState<Line[]>([]);
  const [level, setLevel] = useState(0);
  const [speaking, setSpeaking] = useState(false);
  const session = useRef<VoiceSession | undefined>(undefined);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Braces matter: an effect must return nothing or a cleanup function. Newer browsers return a
    // Promise from scrollIntoView(), which React would try to call as a cleanup function.
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [lines]);
  useEffect(() => {
    return () => {
      void session.current?.stop();
    };
  }, []);

  const endSession = async () => {
    await session.current?.stop();
    session.current = undefined;
    setLevel(0);
    setSpeaking(false);
  };

  const onMessage = (msg: ServerMsg) => {
    if (msg.type === 'transcript' && msg.final && msg.text.trim()) {
      setLines((prev) => {
        const last = prev[prev.length - 1];
        if (last && last.role === msg.role) return [...prev.slice(0, -1), { role: msg.role, text: `${last.text} ${msg.text}`.trim() }];
        return [...prev, { role: msg.role, text: msg.text.trim() }];
      });
    } else if (msg.type === 'error') {
      const fatal = ['model_stream_error', 'model_stream_ended', 'could not start conversation'].includes(msg.reason);
      setDetail(fatal ? "myBuddy couldn't reach its voice service, so this conversation has ended. Please try again in a moment." : msg.reason);
      if (fatal) {
        void endSession();
        setState('closed');
      }
    }
  };

  const start = async () => {
    setDetail(undefined);
    setLines([]);
    const s = new VoiceSession(cfg, {
      onMessage,
      onState: (st, d) => {
        setState(st);
        if (d) setDetail(d);
        if (st === 'closed') {
          setLevel(0);
          setSpeaking(false);
        }
      },
      onLevel: (l) => setLevel((prev) => prev * 0.6 + l * 0.4),
      onSpeaking: setSpeaking,
    });
    session.current = s;
    try {
      await s.start();
    } catch (e) {
      setState('closed');
      setDetail((e as Error).message);
    }
  };

  const stop = async () => {
    await endSession();
    setState('idle');
  };

  const active = state === 'live' || state === 'connecting';
  const status = state === 'connecting' ? 'Connecting…' : state === 'live' ? (speaking ? 'myBuddy is speaking' : 'Listening…') : 'Ready when you are';

  return (
    <div className="shell">
      <div className="blob blob-a" />
      <div className="blob blob-b" />
      <div className="blob blob-c" />

      <header className="topbar">
        <Brand />
        <div className="account">
          <span className="avatar">{username.slice(0, 1).toUpperCase()}</span>
          <span className="username">{username}</span>
          <button className="ghost" onClick={signOut}>Sign out</button>
        </div>
      </header>

      <main className="content">
        {!consented ? (
          <section className="card consent">
            <h1>Hi {username} 👋</h1>
            <p className="lead">A quick note before we start talking.</p>
            <div className="notes">
              <div className="note violet">
                <span className="note-icon">🤝</span>
                <div><strong>A supportive companion</strong><p>myBuddy is a friendly listener. It is not a medical, counselling or emergency service.</p></div>
              </div>
              <div className="note teal">
                <span className="note-icon">🎙️</span>
                <div><strong>Listens to how you sound</strong><p>It estimates tone, energy and pauses in your voice. These estimates can be wrong.</p></div>
              </div>
              <div className="note amber">
                <span className="note-icon">🔒</span>
                <div><strong>Private by design</strong><p>Your audio is processed in real time and never stored.</p></div>
              </div>
              <div className="note rose">
                <span className="note-icon">🆘</span>
                <div><strong>If you're not safe</strong><p>Please contact local emergency services or someone you trust right now.</p></div>
              </div>
            </div>
            <button className="cta" onClick={() => setConsented(true)}>I understand, let's talk</button>
          </section>
        ) : (
          <section className="card talk">
            <div className="stage">
              <button
                className={`orb ${state} ${speaking ? 'speaking' : ''}`}
                style={{ ['--level' as string]: String(level) }}
                onClick={active ? stop : start}
                aria-label={active ? 'End conversation' : 'Start talking'}
              >
                <span className="ring r1" />
                <span className="ring r2" />
                <span className="core">
                  {active ? (
                    <svg viewBox="0 0 24 24" width="34" height="34"><rect x="6" y="6" width="12" height="12" rx="3" fill="currentColor" /></svg>
                  ) : (
                    <svg viewBox="0 0 24 24" width="38" height="38"><path fill="currentColor" d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12h-2Z" /></svg>
                  )}
                </span>
              </button>
              <div className="status">
                <span className={`dot ${state} ${speaking ? 'speaking' : ''}`} />
                {status}
              </div>
              <div className="actions">
                {active ? <button className="pill danger" onClick={stop}>End conversation</button> : <button className="pill" onClick={start}>Start talking</button>}
              </div>
              {detail && <p className="alert">{detail}</p>}
            </div>

            <div className="chat">
              {lines.length === 0 && (
                <div className="empty">
                  {state === 'live' ? 'Say hello 👋  Headphones help avoid echo.' : 'Tap the microphone to start a conversation.'}
                </div>
              )}
              {lines.map((l, i) => (
                <div key={i} className={`bubble ${l.role}`}>
                  <span className="who">{l.role === 'user' ? 'You' : 'myBuddy'}</span>
                  {l.text}
                </div>
              ))}
              <div ref={bottom} />
            </div>
          </section>
        )}
      </main>

      <footer className="foot">Proof of concept · Not a medical service · In an emergency, contact local emergency services</footer>
    </div>
  );
}
