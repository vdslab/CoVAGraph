import { lazy, Suspense, useEffect, useState } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { useAuthStore } from './stores/authStore';
const HomePage = lazy(() => import('./pages/HomePage'));
const LoginPage = lazy(() => import('./pages/LoginPage'));
const RegisterPage = lazy(() => import('./pages/RegisterPage'));
const NetworkChatPage = lazy(() => import('./pages/NetworkChatPage'));
const PrivacyPage = lazy(() => import('./pages/PrivacyPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const ModelAdminPage = lazy(() => import('./pages/ModelAdminPage'));
const UserAdminPage = lazy(() => import('./pages/UserAdminPage'));
const UsageAdminPage = lazy(() => import('./pages/UsageAdminPage'));
const UserDetailPage = lazy(() => import('./pages/UserDetailPage'));
const AdminPage = lazy(() => import('./pages/AdminPage'));
const AdminChatPage = lazy(() => import('./pages/AdminChatPage'));
import Layout from './components/Layout';
import { webMcpRequested } from './webmcp/modelContext';
import { useT } from './i18n';

// Development only (ADR 0076): the tools load only when VITE_WEBMCP=true.
const WebMcpTools = webMcpRequested() ? lazy(() => import('./webmcp/WebMcpTools')) : null;

// `adminOnly`: the backend refuses others anyway (ADR 0075); this only spares
// them an empty page.
const ProtectedRoute = ({ children, adminOnly = false }) => {
  const t = useT();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const isAdmin = useAuthStore((state) => Boolean(state.user?.is_admin));
  const isLoading = useAuthStore((state) => state.isLoading);
  const { pathname, search, hash } = useLocation();

  if (isLoading) return <div>{t('Loading…')}</div>;
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: { pathname, search, hash } }} />;
  }
  if (adminOnly && !isAdmin) return <Navigate to="/" replace />;
  
  return children;
};

const ERROR_BANNER_MS = 5000;

// Shows the latest `api-error` event (dispatched by services/api).
const ErrorBanner = () => {
  const t = useT();
  const [error, setError] = useState(null);

  useEffect(() => {
    const handleError = (event) => setError(event.detail);
    window.addEventListener('api-error', handleError);
    return () => window.removeEventListener('api-error', handleError);
  }, []);

  // Each error gets its full time on screen: the timer restarts with a new
  // one instead of an earlier timer dismissing it early.
  useEffect(() => {
    if (!error) return undefined;
    const timer = setTimeout(() => setError(null), ERROR_BANNER_MS);
    return () => clearTimeout(timer);
  }, [error]);

  if (!error) return null;

  return (
    <div style={{
      position: 'fixed',
      top: '20px',
      left: '50%',
      transform: 'translateX(-50%)',
      backgroundColor: '#f44336',
      color: 'white',
      padding: '12px 24px',
      borderRadius: '4px',
      boxShadow: '0 2px 4px rgba(0,0,0,0.2)',
      zIndex: 9999,
      display: 'flex',
      alignItems: 'center',
      gap: '10px'
    }}>
      <span>⚠️ {error.message || t('Connection Error')}</span>
      <button 
        onClick={() => setError(null)}
        style={{
          background: 'none',
          border: 'none',
          color: 'white',
          cursor: 'pointer',
          padding: 0,
          marginLeft: '10px'
        }}
      >
        ✕
      </button>
    </div>
  );
};

function App() {
  const t = useT();
  const checkAuth = useAuthStore((state) => state.checkAuth);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  return (
    <Router>
      <ErrorBanner />
      {WebMcpTools && <Suspense fallback={null}><WebMcpTools /></Suspense>}
      <Suspense fallback={<div role="status" className="page-loading">{t('Loading…')}</div>}>
      <Routes>
        <Route path="/" element={<Layout><HomePage /></Layout>} />
        <Route path="/privacy" element={<Layout><PrivacyPage /></Layout>} />
        <Route path="/login" element={<LoginPage />} />
        {import.meta.env.VITE_ALLOW_REGISTRATION !== 'false' && (
          <Route path="/register" element={<RegisterPage />} />
        )}
        <Route 
          path="/chat/:id" 
          element={
            <ProtectedRoute>
              <Layout fullScreen={true}>
                <NetworkChatPage />
              </Layout>
            </ProtectedRoute>
          } 
        />
        <Route
          path="/settings"
          element={
            <ProtectedRoute>
              <Layout>
                <SettingsPage />
              </Layout>
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin"
          element={<ProtectedRoute adminOnly><Layout><AdminPage /></Layout></ProtectedRoute>}
        />
        <Route
          path="/admin/models"
          element={<ProtectedRoute adminOnly><Layout><ModelAdminPage /></Layout></ProtectedRoute>}
        />
        <Route
          path="/admin/users"
          element={<ProtectedRoute adminOnly><Layout><UserAdminPage /></Layout></ProtectedRoute>}
        />
        <Route
          path="/admin/users/:id"
          element={<ProtectedRoute adminOnly><Layout><UserDetailPage /></Layout></ProtectedRoute>}
        />
        <Route
          path="/admin/usage"
          element={<ProtectedRoute adminOnly><Layout><UsageAdminPage /></Layout></ProtectedRoute>}
        />
        <Route
          path="/admin/chats/:id"
          element={<ProtectedRoute adminOnly><Layout><AdminChatPage /></Layout></ProtectedRoute>}
        />
        <Route path="*" element={<Navigate to="/" />} />
      </Routes>
      </Suspense>
    </Router>
  );
}

export default App;
