import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WorkspaceDivider } from './WorkspaceDivider';

function resizeWindow(width: number) {
  act(() => {
    window.innerWidth = width;
    window.dispatchEvent(new Event('resize'));
  });
}

function dragEvent(handle: HTMLElement, type: string, clientX: number) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX });
  Object.defineProperty(event, 'pointerId', { value: 1 });
  fireEvent(handle, event);
}

function layout(sourcesOpen = true) {
  return <div className="dm-app">
    <WorkspaceDivider panel="navigation" />
    <div className="dm-workspace">
      <WorkspaceDivider panel="sources" hidden={!sourcesOpen} />
    </div>
  </div>;
}

let originalWidth: number;
beforeEach(() => {
  originalWidth = window.innerWidth;
  resizeWindow(1440);
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  resizeWindow(originalWidth);
  localStorage.clear();
});

describe('workspace dividers', () => {
  it('widens the Sources panel as the divider moves left and restores the saved width on remount', () => {
    const view = render(layout());
    const divider = screen.getByRole('separator', { name: 'Resize Sources panel' });
    const workspace = divider.closest<HTMLElement>('.dm-workspace')!;
    divider.setPointerCapture = () => {};

    dragEvent(divider, 'pointerdown', 1130);
    dragEvent(divider, 'pointermove', 1065);
    expect(workspace.style.getPropertyValue('--dm-library-width')).toBe('375px');
    expect(workspace.classList.contains('is-resizing-panel')).toBe(true);
    dragEvent(divider, 'pointerup', 1065);
    expect(workspace.classList.contains('is-resizing-panel')).toBe(false);

    view.unmount();
    render(layout());
    const restored = screen.getByRole('separator', { name: 'Resize Sources panel' });
    expect(restored.getAttribute('aria-valuenow')).toBe('375');
    fireEvent.doubleClick(restored);
    expect(restored.getAttribute('aria-valuenow')).toBe('310');
  });

  it('keeps keyboard sizes within the desktop bounds and hides inactive dividers', () => {
    const view = render(layout(false));
    const divider = screen.getByRole('separator', { name: 'Resize navigation sidebar' });
    expect(screen.queryByRole('separator', { name: 'Resize Sources panel' })).toBeNull();
    fireEvent.keyDown(divider, { key: 'Home' });
    fireEvent.keyDown(divider, { key: 'ArrowLeft' });
    expect(divider.getAttribute('aria-valuenow')).toBe(divider.getAttribute('aria-valuemin'));
    fireEvent.keyDown(divider, { key: 'End' });
    expect(divider.getAttribute('aria-valuenow')).toBe('360');

    view.rerender(layout());
    resizeWindow(390);
    expect(screen.queryByRole('separator')).toBeNull();
    resizeWindow(1060);
    expect(divider.getAttribute('aria-valuenow')).toBe('265');
    resizeWindow(1440);
    expect(divider.getAttribute('aria-valuenow')).toBe('360');
  });
});
