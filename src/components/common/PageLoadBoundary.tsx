import { Component, type ReactNode } from 'react';

export class PageLoadBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return <div className="dm-auth-restore"><section>
      <p role="alert">This page could not open. Refresh to try again.</p>
      <button type="button" className="dm-button dm-primary" onClick={() => window.location.reload()}>Refresh page</button>
    </section></div>;
  }
}
