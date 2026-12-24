import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import AccountSettings from '../components/admin/AccountSettings';
import ChatTable from '../components/admin/ChatTable';
import UsageReport from '../components/admin/UsageReport';
import { getAdminChats, getAdminUser } from '../services/api';
import { useT } from '../i18n';
import './AdminPage.css';

/** One account: its settings, spending and chats (ADR 0093). */
export default function UserDetailPage() {
  const { id } = useParams();
  const t = useT();
  const [user, setUser] = useState(null);
  const [chats, setChats] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let current = true;
    setUser(null);
    setChats(null);
    setFailed(false);
    Promise.all([getAdminUser(id), getAdminChats(id)])
      .then(([account, list]) => {
        if (!current) return;
        setUser(account.data);
        setChats(list.data);
      })
      .catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [id]);

  if (failed) return <div className="admin-page"><p role="alert">{t('The user could not be loaded.')}</p></div>;
  if (!user) return <div className="admin-page"><p role="status">{t('Loading…')}</p></div>;

  return (
    <div className="admin-page">
      <Link to="/admin/users" className="admin-back">{t('← Users')}</Link>
      <h2>{user.username} <span className="admin-muted">#{user.id}</span></h2>
      <section className="admin-card" aria-label={t('Settings')}>
        <h3>{t('Settings')}</h3>
        <AccountSettings user={user} onSaved={setUser} />
      </section>
      <UsageReport key={user.id} userId={user.id} />
      <h3>{t('Chats')} ({chats.length})</h3>
      <ChatTable chats={chats} showUser={false} />
    </div>
  );
}
