import { useState } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import Logo from '../components/Logo';
import { LogIn, AlertCircle } from 'lucide-react';
import { useT } from '../i18n';

const LoginPage = () => {
  const t = useT();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const login = useAuthStore((state) => state.login);
  const { state } = useLocation();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);

  if (isAuthenticated) return <Navigate to={state?.from ?? '/'} replace />;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    try {
      await login(username, password);
    } catch {
      setError(t('Login failed. Please check your credentials.'));
    }
  };

  return (
    <div className="auth-container">
      <div className="auth-card fade-in">
        <div style={{ textAlign: 'center', marginBottom: '1.5rem' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.5rem', marginBottom: '1.5rem', fontWeight: 650, fontSize: '1.0625rem', letterSpacing: '-0.015em' }}>
            <Logo size={28} />
            CoVAGraph
          </div>
          <h2
            className="auth-title"
            style={{
              marginBottom: '0.5rem',
              fontSize: '1.375rem',
              color: 'var(--md-sys-color-on-surface)',
            }}
          >
            {t('Sign in')}
          </h2>
          <p style={{ margin: 0, color: 'var(--md-sys-color-on-surface-variant)', fontSize: '0.875rem' }}>
            {t('Sign in to continue your network analysis')}
          </p>
        </div>

        {error && (
          <div className="error-message">
            <AlertCircle size={16} />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label className="form-label" htmlFor="auth-username">{t('Username')}</label>
            <input
              type="text"
              id="auth-username"
              autoComplete="username"
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder={t('Enter your username')}
              required
              autoFocus
            />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="auth-password">{t('Password')}</label>
            <input
              type="password"
              id="auth-password"
              autoComplete="current-password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={t('Enter your password')}
              required
            />
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            style={{
              width: '100%',
              padding: '0.75rem',
              fontSize: '0.9375rem',
              marginTop: '0.5rem',
              boxShadow: 'var(--md-sys-elevation-2)',
            }}
          >
            <LogIn size={18} />
            <span>{t('Sign in')}</span>
          </button>
        </form>

        {import.meta.env.VITE_ALLOW_REGISTRATION !== 'false' && (
          <div
            style={{
              marginTop: '1.75rem',
              textAlign: 'center',
              fontSize: '0.875rem',
              color: 'var(--md-sys-color-on-surface-variant)',
            }}
          >
            {t("Don't have an account?")}{' '}
            <Link
              to="/register"
              state={state}
              style={{
                color: 'var(--md-sys-color-primary)',
                fontWeight: 600,
              }}
            >
              {t('Sign up')}
            </Link>
          </div>
        )}
      </div>
    </div>
  );
};

export default LoginPage;
