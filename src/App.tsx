import { lazy, Suspense } from 'react';
import { PageLoadBoundary } from './components/common/PageLoadBoundary';
import { useAuth } from './context/AuthContext';
import { LoginPage } from './pages/LoginPage';

const AuthenticatedApp = lazy(() => import('./AuthenticatedApp'));

export default function App() {
  const { isAuthenticated, user } = useAuth();
  if (!isAuthenticated) return <LoginPage />;
  return <PageLoadBoundary key={user?.email}>
    <Suspense fallback={<main className="dm-auth-restore"><section role="status">Opening your workspace…</section></main>}>
      <AuthenticatedApp />
    </Suspense>
  </PageLoadBoundary>;
}
