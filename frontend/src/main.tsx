import { Authenticator } from '@aws-amplify/ui-react';
import '@aws-amplify/ui-react/styles.css';
import { Amplify } from 'aws-amplify';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { ErrorBoundary } from './ErrorBoundary';
import { loadConfig } from './config';
import { Brand } from './Logo';
import './styles.css';

const root = createRoot(document.getElementById('root')!);

const authComponents = {
  Header() {
    return (
      <div className="auth-header">
        <Brand />
        <p>Sign in with the username your coordinator gave you.</p>
      </div>
    );
  },
  Footer() {
    return <p className="auth-footer">Need an account? Ask your myBuddy coordinator.</p>;
  },
};

loadConfig()
  .then((cfg) => {
    if (cfg.localMode && cfg.voiceLocalUrl) {
      // Local dev mode: skip Cognito entirely and talk straight to the local voice agent.
      root.render(
        <StrictMode>
          <ErrorBoundary>
            <App cfg={cfg} username="local-dev" signOut={() => window.location.reload()} />
          </ErrorBoundary>
        </StrictMode>,
      );
      return;
    }

    // Existing Cognito user pool "myBuddy" (created by infra/), signing in by username.
    Amplify.configure({
      Auth: { Cognito: { userPoolId: cfg.userPoolId, userPoolClientId: cfg.userPoolClientId, loginWith: { username: true } } },
    });
    root.render(
      <StrictMode>
        <div className="auth-shell">
          <Authenticator hideSignUp loginMechanisms={['username']} components={authComponents}>
            {({ signOut, user }) => (
              <ErrorBoundary>
                <App cfg={cfg} username={user?.username ?? ''} signOut={() => signOut?.()} />
              </ErrorBoundary>
            )}
          </Authenticator>
        </div>
      </StrictMode>,
    );
  })
  .catch((e: Error) => {
    root.render(<p style={{ padding: 24 }}>myBuddy is not configured: {e.message}</p>);
  });
