import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

const mocks = vi.hoisted(() => ({ workspace: undefined as 'student' | 'research' | undefined, status: vi.fn() }));

vi.mock('../context/WorkspaceContext', () => ({
  useWorkspace: () => ({
    workspace: mocks.workspace,
    files: [], messages: [], chatInput: '', answerFormat: '10',
    setChatInput: vi.fn(), setAnswerFormat: vi.fn(), sendMessage: vi.fn(),
    cancelMessage: vi.fn(), applyVoiceAnswer: vi.fn(), setTask: vi.fn(),
    startNewConversation: vi.fn(), addFiles: vi.fn(), removeFile: vi.fn(),
    refreshFiles: vi.fn(), reprocessFile: vi.fn(),
  }),
}));
vi.mock('../lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../lib/api')>(),
  apiConversationStatus: mocks.status,
}));

import { WorkspacePage } from './WorkspacePage';

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  mocks.workspace = undefined;
  mocks.status.mockReset();
});
afterEach(cleanup);

describe('source library disclosure', () => {
  it('opens and closes the panel with its controls and Escape', () => {
    render(<WorkspacePage onNavigate={() => {}} />);
    const toggle = screen.getByRole('button', { name: /Sources/ });
    const panel = document.getElementById('source-library')!;
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(panel.getAttribute('aria-hidden')).toBe('true');
    expect(panel.inert).toBe(true);
    expect(panel.querySelector('input[type=file]')).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(panel.getAttribute('aria-hidden')).toBe('false');
    expect(panel.inert).toBe(false);
    expect(panel.querySelector('input[type=file]')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close source library' }));
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(toggle);

    fireEvent.click(toggle);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(toggle);
  });
});

it('keeps one provider status request across workspace modes and cancels it on leave', () => {
  mocks.workspace = 'student';
  mocks.status.mockImplementation(() => new Promise(() => {}));
  const { rerender, unmount } = render(<WorkspacePage onNavigate={() => {}} />);
  expect(mocks.status).toHaveBeenCalledTimes(1);
  const signal = mocks.status.mock.calls[0][0] as AbortSignal;
  expect(signal.aborted).toBe(false);

  mocks.workspace = 'research';
  rerender(<WorkspacePage onNavigate={() => {}} />);
  expect(mocks.status).toHaveBeenCalledTimes(1);
  expect(signal.aborted).toBe(false);

  unmount();
  expect(signal.aborted).toBe(true);
});
