import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Settings } from 'lucide-react';
import Logo from './Logo';
import { useAuthStore } from '../stores/authStore';
import { useSettingsStore } from '../stores/settingsStore';
import { useT } from '../i18n';

const Layout = ({ children, fullScreen = false }) => {
  const t = useT();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const user = useAuthStore((state) => state.user);
  const logout = useAuthStore((state) => state.logout);
  const location = useLocation();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    useSettingsStore.getState().reset();
    navigate('/login');
  };

  return (
    <div
      className="layout-root"
      style={{
        display: 'flex',
        flexDirection: 'column',
        height: '100dvh',
        backgroundColor: 'var(--md-sys-color-surface-container-low)',
      }}
    >
      {/* Top app bar */}
      <header className="app-header"
        style={{
          minHeight: '56px',
          flexShrink: 0,
          backgroundColor: 'var(--md-sys-color-surface-container-lowest)',
          borderBottom: '1px solid var(--md-sys-color-outline-subtle)',
          display: 'flex',
          alignItems: 'center',
          padding: '0 1.75rem',
          justifyContent: 'space-between',
          zIndex: 50,
          position: 'sticky',
          top: 0,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '2rem' }}>
          <Link
            to="/"
            style={{
              fontSize: '1.0625rem',
              fontFamily: 'var(--font-family-brand)',
              fontWeight: 650,
              letterSpacing: '-0.015em',
              color: 'var(--md-sys-color-on-surface)',
              textDecoration: 'none',
              display: 'flex',
              alignItems: 'center',
              gap: '0.5rem',
            }}
          >
            <Logo />
            CoVAGraph
          </Link>

          {isAuthenticated && (
            <nav className="app-nav" style={{ display: 'flex', gap: '0.5rem' }}>
              <Link
                to="/"
                style={{
                  padding: '0.375rem 1rem',
                  borderRadius: 'var(--md-sys-shape-full)',
                  backgroundColor:
                    location.pathname === '/'
                      ? 'var(--md-sys-color-secondary-container)'
                      : 'transparent',
                  color:
                    location.pathname === '/'
                      ? 'var(--md-sys-color-on-secondary-container)'
                      : 'var(--md-sys-color-on-surface-variant)',
                  fontWeight: 600,
                  fontSize: '0.875rem',
                  textDecoration: 'none',
                  transition: 'all 0.15s ease',
                }}
              >
                {t('Home')}
              </Link>
              {user?.is_admin && (
                <Link
                  to="/admin"
                  aria-current={location.pathname.startsWith('/admin') ? 'page' : undefined}
                  style={{
                    padding: '0.375rem 1rem',
                    borderRadius: 'var(--md-sys-shape-full)',
                    backgroundColor: location.pathname.startsWith('/admin')
                      ? 'var(--md-sys-color-secondary-container)'
                      : 'transparent',
                    color: location.pathname.startsWith('/admin')
                      ? 'var(--md-sys-color-on-secondary-container)'
                      : 'var(--md-sys-color-on-surface-variant)',
                    fontWeight: 600,
                    fontSize: '0.875rem',
                    textDecoration: 'none',
                  }}
                >
                  {t('Admin')}
                </Link>
              )}
            </nav>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          {isAuthenticated ? (
            <>
              <Link
                to="/settings"
                title={t('Settings')}
                aria-current={location.pathname === '/settings' ? 'page' : undefined}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.625rem',
                  padding: '0.25rem 0.875rem 0.25rem 0.375rem',
                  backgroundColor:
                    location.pathname === '/settings'
                      ? 'var(--md-sys-color-secondary-container)'
                      : 'var(--md-sys-color-surface-container)',
                  borderRadius: 'var(--md-sys-shape-full)',
                  border: '1px solid var(--md-sys-color-outline-subtle)',
                  fontSize: '0.8125rem',
                  fontWeight: 600,
                  color: 'var(--md-sys-color-on-surface)',
                  textDecoration: 'none',
                }}
              >
                <div
                  style={{
                    width: '26px',
                    height: '26px',
                    borderRadius: '50%',
                    backgroundColor: 'var(--md-sys-color-primary)',
                    color: 'var(--md-sys-color-on-primary)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: '0.75rem',
                    fontWeight: 700,
                  }}
                >
                  {user?.username?.[0]?.toUpperCase() || 'U'}
                </div>
                <span className="app-username">{user?.username}</span>
                <Settings size={14} aria-hidden style={{ color: 'var(--md-sys-color-on-surface-variant)' }} />
              </Link>

              <button
                onClick={handleLogout}
                className="btn btn-ghost"
                style={{
                  padding: '0.4rem 0.875rem',
                  fontSize: '0.8125rem',
                  color: 'var(--md-sys-color-on-surface-variant)',
                }}
              >
                {t('Logout')}
              </button>
            </>
          ) : (
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
              <Link
                to="/login"
                className="btn btn-ghost"
                style={{ fontSize: '0.875rem', padding: '0.5rem 1rem' }}
              >
                {t('Sign in')}
              </Link>
              {import.meta.env.VITE_ALLOW_REGISTRATION !== 'false' && (
                <Link
                  to="/register"
                  className="btn btn-outline"
                  style={{
                    padding: '0.4375rem 1rem',
                    fontSize: '0.875rem',
                  }}
                >
                  {t('Create account')}
                </Link>
              )}
            </div>
          )}
        </div>
      </header>

      {/* Main Content */}
      <main
        style={{
          flex: 1,
          minHeight: 0,
          minWidth: 0,
          overflow: fullScreen ? 'hidden' : 'auto',
          position: 'relative',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        {children}
      </main>
    </div>
  );
};

export default Layout;
