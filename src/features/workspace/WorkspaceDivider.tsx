import { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { KeyboardEvent, PointerEvent } from 'react';

const desktopMinimum = 1050;
const panels = {
  navigation: {
    label: 'Resize navigation sidebar',
    controls: 'workspace-navigation',
    selector: '.dm-app',
    cssWidth: '--dm-sidebar-width',
    minimum: 210,
    maxFraction: 0.25,
    maxPixels: 420,
    direction: 1,
  },
  sources: {
    label: 'Resize Sources panel',
    controls: 'source-library',
    selector: '.dm-workspace',
    cssWidth: '--dm-library-width',
    minimum: 245,
    maxFraction: 0.30,
    maxPixels: 540,
    direction: -1,
  },
} as const;

function subscribeToViewport(onChange: () => void) {
  window.addEventListener('resize', onChange);
  return () => window.removeEventListener('resize', onChange);
}

const viewportWidth = () => window.innerWidth;
const defaultViewportWidth = () => 1440;

function readWidth(key: string) {
  try {
    const saved = Number(localStorage.getItem(key));
    return Number.isFinite(saved) && saved > 0 ? saved : null;
  } catch {
    return null;
  }
}

function saveWidth(key: string, width: number | null) {
  try {
    if (width === null) localStorage.removeItem(key);
    else localStorage.setItem(key, String(width));
  } catch {
    // A browser can disable storage; resizing still works in this session.
  }
}

export function WorkspaceDivider({ panel, hidden = false }: { panel: keyof typeof panels; hidden?: boolean }) {
  const config = panels[panel];
  const storageKey = `documind.workspace-width.v1.${panel}`;
  const viewport = useSyncExternalStore(subscribeToViewport, viewportWidth, defaultViewportWidth);
  const [preferred, setPreferred] = useState(() => readWidth(storageKey));
  const [dragWidth, setDragWidth] = useState<number | null>(null);
  const grip = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: number; startX: number; startWidth: number } | null>(null);
  const visible = !hidden && viewport > desktopMinimum;
  const maximum = Math.max(config.minimum, Math.min(config.maxPixels, Math.floor(viewport * config.maxFraction)));
  const defaultWidth = panel === 'sources' ? 310 : viewport <= 1250 ? 226 : 254;
  const clamp = (size: number) => Math.max(config.minimum, Math.min(maximum, Math.round(size)));
  const width = clamp(dragWidth ?? preferred ?? defaultWidth);
  const dragging = visible && dragWidth !== null;

  // Only the divider needs to rerender. A scoped CSS variable updates the
  // panel and its neighbor without rerendering the rest of the workspace.
  useLayoutEffect(() => {
    const layout = grip.current?.closest<HTMLElement>(config.selector);
    layout?.style.setProperty(config.cssWidth, `${width}px`);
  }, [config, width]);

  useLayoutEffect(() => {
    const layout = grip.current?.closest(config.selector);
    if (!layout || !dragging) return;
    layout.classList.add('is-resizing-panel');
    return () => layout.classList.remove('is-resizing-panel');
  }, [config, dragging]);

  useLayoutEffect(() => {
    if (visible || !drag.current) return;
    const { id } = drag.current;
    drag.current = null;
    if (grip.current?.hasPointerCapture(id)) grip.current.releasePointerCapture(id);
    setDragWidth(null);
  }, [visible]);

  function commit(size: number | null) {
    setPreferred(size);
    saveWidth(storageKey, size);
  }

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (!visible || drag.current || event.button !== 0) return;
    event.preventDefault();
    const divider = event.currentTarget;
    divider.focus({ preventScroll: true });
    divider.setPointerCapture(event.pointerId);
    drag.current = { id: event.pointerId, startX: event.clientX, startWidth: width };
    setDragWidth(width);
  }

  function widthAt(pointerX: number, start: { startX: number; startWidth: number }) {
    return clamp(start.startWidth + (pointerX - start.startX) * config.direction);
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.id === event.pointerId) setDragWidth(widthAt(event.clientX, drag.current));
  }

  function finishDrag(event: PointerEvent<HTMLDivElement>, save: boolean) {
    const start = drag.current;
    if (!start || start.id !== event.pointerId) return;
    drag.current = null;
    if (save && event.clientX !== start.startX) commit(widthAt(event.clientX, start));
    setDragWidth(null);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (!visible || drag.current) return;
    const step = event.shiftKey ? 48 : 16;
    let next: number;
    switch (event.key) {
      case 'ArrowLeft': next = width - step * config.direction; break;
      case 'ArrowRight': next = width + step * config.direction; break;
      case 'Home': next = config.minimum; break;
      case 'End': next = maximum; break;
      default: return;
    }
    event.preventDefault();
    commit(clamp(next));
  }

  return <div ref={grip} className={`dm-workspace-divider dm-workspace-divider-${panel}`}
    role="separator" aria-label={config.label} aria-orientation="vertical" aria-controls={config.controls}
    aria-valuemin={config.minimum} aria-valuemax={maximum} aria-valuenow={width} aria-valuetext={`${width} pixels`}
    title="Drag to resize. Double-click to reset." tabIndex={0} hidden={!visible}
    onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={(event) => finishDrag(event, true)}
    onPointerCancel={(event) => finishDrag(event, false)} onLostPointerCapture={(event) => finishDrag(event, false)}
    onKeyDown={onKeyDown} onDoubleClick={() => commit(null)}
  />;
}
