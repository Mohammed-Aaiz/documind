import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import type { Page } from './types';
import * as api from './lib/api';

vi.mock('./context/AuthContext', () => ({ useAuth: () => ({ isAuthenticated: true, user: { email: 'student@example.com' } }) }));
vi.mock('./context/WorkspaceContext', () => ({
  useWorkspace: () => ({ workspace: 'student' }),
  WorkspaceProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock('./features/workspace/WorkspaceSidebar', () => ({
  WorkspaceSidebar: ({ onNavigate }: { onNavigate: (page: Page) => void }) => <>
    <button onClick={() => onNavigate('workspace')}>Open workspace</button>
    <button onClick={() => onNavigate('settings')}>Open settings</button>
  </>,
  Icon: () => null,
}));
vi.mock('./pages/WorkspacePage', () => ({
  WorkspacePage: () => <div className="dm-workspace"><div className="dm-conversation-body" data-testid="chat-scroll" /></div>,
}));
vi.mock('./pages/LoginPage', () => ({ LoginPage: () => null }));
vi.mock('./pages/VerificationPage', () => ({ VerificationPage: () => null }));
vi.mock('./pages/ReliabilityPage', () => ({ ReliabilityPage: () => null }));
vi.mock('./pages/SettingsPage', () => ({ SettingsPage: () => null }));

import App from './App';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('workspace breadcrumb', () => {
  it('slides away on downward conversation scroll and returns on upward scroll', async () => {
    render(<App />);
    const scroller = await screen.findByTestId('chat-scroll');
    const main = document.getElementById('main-content')!;
    fireEvent.scroll(scroller, { target: { scrollTop: 0 } });
    fireEvent.scroll(scroller, { target: { scrollTop: 100 } });
    expect(main.classList.contains('is-header-compact')).toBe(true);
    fireEvent.scroll(scroller, { target: { scrollTop: 70 } });
    expect(main.classList.contains('is-header-compact')).toBe(false);
  });
});

it('loads account settings on first visit and retains them while navigating', async () => {
  const load = vi.spyOn(api, 'apiGetSettings').mockResolvedValue({
    processingDepth: 3, contextWindow: 'persistent', theme: 'dark-cyber', density: 'high', glassIntensity: 70,
  });
  render(<App />);
  await screen.findByTestId('chat-scroll');
  expect(load).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: 'Open settings' }));
  await waitFor(() => expect(load).toHaveBeenCalledTimes(1));

  fireEvent.click(screen.getByRole('button', { name: 'Open workspace' }));
  await screen.findByTestId('chat-scroll');
  fireEvent.click(screen.getByRole('button', { name: 'Open settings' }));
  expect(load).toHaveBeenCalledTimes(1);
});
