import { Component, type ReactNode } from 'react';

/** Shows render errors instead of a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error?: Error }> {
  state: { error?: Error } = {};

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error('[myBuddy] render error', error);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="card" style={{ maxWidth: 560, margin: '48px auto' }}>
        <h2>Something went wrong</h2>
        <p className="alert">{this.state.error.message}</p>
        <button className="pill" onClick={() => window.location.reload()}>Reload myBuddy</button>
      </div>
    );
  }
}
