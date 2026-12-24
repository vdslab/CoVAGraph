import { useState } from 'react';
import { useLocation, useNavigate, Link } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import Logo from '../components/Logo';
import { AlertCircle, ArrowRight } from 'lucide-react';
import { useT } from '../i18n';

const RegisterPage = () => {
  const t = useT();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const register = useAuthStore((state) => state.register);
  const navigate = useNavigate();
  const { state } = useLocation();

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    try {
      await register(username, password);
      navigate(state?.from ?? '/', { replace: true });
    } catch {
      setError(t('Registration failed. Username might be taken.'));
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
            {t('Create account')}
          </h2>
          <p style={{ margin: 0, color: 'var(--md-sys-color-on-surface-variant)', fontSize: '0.875rem' }}>
            {t('Choose a username and password to start.')}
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
              placeholder={t('Choose a username')}
              required
              autoFocus
            />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="auth-password">{t('Password')}</label>
            <input
              type="password"
              id="auth-password"
              autoComplete="new-password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={t('Choose a password')}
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
            <span>{t('Create account')}</span>
            <ArrowRight size={18} />
          </button>
        </form>

        <div
          style={{
            marginTop: '1.75rem',
            textAlign: 'center',
            fontSize: '0.875rem',
            color: 'var(--md-sys-color-on-surface-variant)',
          }}
        >
          {t('Already have an account?')}{' '}
          <Link
            to="/login"
            state={state}
            style={{
              color: 'var(--md-sys-color-primary)',
              fontWeight: 600,
            }}
          >
            {t('Sign in')}
          </Link>
        </div>
      </div>
    </div>
  );
};

export default RegisterPage;
