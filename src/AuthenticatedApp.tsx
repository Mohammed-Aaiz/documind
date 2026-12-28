import { lazy, Suspense, useCallback, useRef, useState } from 'react';
import type { UIEvent } from 'react';
import { PageLoadBoundary } from './components/common/PageLoadBoundary';
import { SettingsProvider } from './context/SettingsContext';
import { WorkspaceProvider, useWorkspace } from './context/WorkspaceContext';
import { WorkspaceSidebar, Icon } from './features/workspace/WorkspaceSidebar';
import { WorkspaceDivider } from './features/workspace/WorkspaceDivider';
import { WorkspacePage } from './pages/WorkspacePage';
import type { Page } from './types';

const VerificationPage = lazy(() => import('./pages/VerificationPage').then(({ VerificationPage }) => ({ default: VerificationPage })));
const ReliabilityPage = lazy(() => import('./pages/ReliabilityPage').then(({ ReliabilityPage }) => ({ default: ReliabilityPage })));
const SettingsPage = lazy(() => import('./pages/SettingsPage').then(({ SettingsPage }) => ({ default: SettingsPage })));

function AuthenticatedShell() {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState<Page>('workspace');
  const [settingsVisited, setSettingsVisited] = useState(false);
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [headerCompact, setHeaderCompact] = useState(false);
  const scrollPosition = useRef({ element: null as HTMLElement | null, top: 0 });
  const closeNavigation = useCallback(() => setNavigationOpen(false), []);
  const navigate = useCallback((next: Page) => {
    if (next === 'settings') setSettingsVisited(true);
    setPage(next === 'login' ? 'workspace' : next);
    setHeaderCompact(false);
  }, []);

  const onWorkspaceScroll = (event: UIEvent<HTMLElement>) => {
    const target = event.target;
    if (!(target instanceof HTMLElement) || !target.classList.contains('dm-conversation-body')) return;
    const previous = scrollPosition.current;
    if (previous.element !== target) {
      scrollPosition.current = { element: target, top: target.scrollTop };
      setHeaderCompact(false);
      return;
    }
    const delta = target.scrollTop - previous.top;
    if (target.scrollTop <= 8) setHeaderCompact(false);
    else if (delta > 8) setHeaderCompact(true);
    else if (delta < -8) setHeaderCompact(false);
    if (Math.abs(delta) > 8 || target.scrollTop <= 8) previous.top = target.scrollTop;
  };

  return <div className="dm-app" data-workspace={workspace}>
    <a className="dm-skip-link" href="#main-content">Skip to content</a>
    <WorkspaceSidebar page={page} onNavigate={navigate} open={navigationOpen} onClose={closeNavigation} />
    <WorkspaceDivider panel="navigation" hidden={page !== 'workspace'} />
    <main className={`dm-main ${page === 'workspace' && headerCompact ? 'is-header-compact' : ''}`} id="main-content" onScrollCapture={onWorkspaceScroll}>
      <header className="dm-topbar" onFocusCapture={() => setHeaderCompact(false)}><div><button className="dm-icon-button dm-menu-toggle" aria-label="Open navigation" onClick={() => setNavigationOpen(true)}><Icon name="menu" /></button><span>My workspace</span><Icon name="chevron_right" /><strong>{page === 'workspace' ? (workspace === 'student' ? 'Study & learn' : 'Research & discover') : page === 'reliability' ? 'Evidence & reliability' : page === 'verification' ? 'Media analysis' : 'Settings'}</strong></div><span className="dm-topbar-note"><span />Evidence comes first</span></header>
      <SettingsProvider enabled={settingsVisited}>
        {page === 'workspace' ? <WorkspacePage onNavigate={navigate} /> : <div className="dm-utility-page">
          <PageLoadBoundary key={page}>
            <Suspense fallback={<p role="status">Opening page…</p>}>
              {page === 'verification' && <VerificationPage onNavigate={navigate} />}
              {page === 'reliability' && <ReliabilityPage onNavigate={navigate} />}
              {page === 'settings' && <SettingsPage onNavigate={navigate} />}
            </Suspense>
          </PageLoadBoundary>
        </div>}
      </SettingsProvider>
    </main>
  </div>;
}

export default function AuthenticatedApp() {
  return <WorkspaceProvider><AuthenticatedShell /></WorkspaceProvider>;
}
