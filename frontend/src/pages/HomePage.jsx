import { Link } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import ChatList from '../components/ChatList';
import Logo from '../components/Logo';
import { Plus } from 'lucide-react';
import { useT } from '../i18n';
import './HomePage.css';

const HomeFooter = () => {
  const t = useT();
  return (
    <footer className="home-footer">
      <span>{t("CoVAGraph — Master's Thesis Network Analytics")}</span>
      <Link to="/privacy">{t('Privacy')}</Link>
    </footer>
  );
};

/**
 * Signed in, Home is a workspace: the chats, one click from a new analysis.
 * Signed out, it says what the tool does and where to sign in — no more.
 */
const HomePage = () => {
  const t = useT();
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);
  const user = useAuthStore((state) => state.user);

  if (isAuthenticated) {
    return (
      <div
        className="container home"
        style={{
          maxWidth: '860px',
          minHeight: '100%',
          padding: '2.5rem 1.5rem 0',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'flex-end',
            gap: '1rem',
            marginBottom: '1.25rem',
          }}
        >
          <div>
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.25rem' }}>{t('Chats')}</h1>
            <p style={{ margin: 0, color: 'var(--md-sys-color-on-surface-variant)', fontSize: '0.875rem' }}>
              {t('Signed in as {username}', { username: user?.username })}
            </p>
          </div>
          <Link to="/chat/new" className="btn btn-primary">
            <Plus size={16} aria-hidden />
            <span>{t('New Analysis')}</span>
          </Link>
        </div>

        <div
          style={{
            backgroundColor: 'var(--md-sys-color-surface-container-lowest)',
            borderRadius: 'var(--md-sys-shape-lg)',
            border: '1px solid var(--md-sys-color-outline-subtle)',
            overflow: 'hidden',
          }}
        >
          <ChatList showHeader={false} />
        </div>
        <HomeFooter />
      </div>
    );
  }

  return (
    <div
      className="container home"
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        minHeight: '100%',
        padding: '0 1.5rem',
      }}
    >
      <div style={{ margin: 'auto 0', textAlign: 'center', maxWidth: '560px', padding: '3rem 0' }}>
        <Logo size={48} />
        <h1 style={{ fontSize: '2rem', margin: '1.25rem 0 0.75rem' }}>
          {t('Network analysis, by conversation')}
        </h1>
        <p
          style={{
            fontSize: '1rem',
            color: 'var(--md-sys-color-on-surface-variant)',
            lineHeight: 1.7,
            margin: '0 0 2rem',
          }}
        >
          {t('Upload a GraphML file and ask questions about it. An agent runs the NetworkX analysis and redraws the network as you go.')}
        </p>
        <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'center', flexWrap: 'wrap' }}>
          {import.meta.env.VITE_ALLOW_REGISTRATION !== 'false' && (
            <Link to="/register" className="btn btn-primary">{t('Create account')}</Link>
          )}
          <Link to="/login" className="btn btn-outline">{t('Sign in')}</Link>
        </div>
      </div>

      <HomeFooter />
    </div>
  );
};

export default HomePage;
