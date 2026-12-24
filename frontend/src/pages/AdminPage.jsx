import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { getAdminChats } from '../services/api';
import ChatTable from '../components/admin/ChatTable';
import { useT } from '../i18n';
import './AdminPage.css';

/** Every user's chats, most recently active first (ADR 0075). Read only. */
const AdminPage = () => {
  const t = useT();
  const [chats, setChats] = useState(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState('');

  useEffect(() => {
    getAdminChats()
      .then(({ data }) => setChats(data))
      .catch(() => setFailed(true));
  }, []);

  const shown = useMemo(() => {
    const words = query.trim().toLowerCase();
    if (!chats || !words) return chats;
    return chats.filter((chat) =>
      [chat.id, chat.name, chat.username, chat.presentation_mode, chat.network]
        .some((value) => String(value ?? '').toLowerCase().includes(words)));
  }, [chats, query]);

  return (
    <div className="admin-page">
      <div className="admin-page__head">
        <h2>{t('All chats')}</h2>
        <div className="admin-page__actions">
          <Link className="btn btn-outline" to="/admin/usage">{t('Usage and cost')}</Link>
          <Link className="btn btn-outline" to="/admin/users">{t('Manage users')}</Link>
          <Link className="btn btn-outline" to="/admin/models">{t('Manage models')}</Link>
        </div>
        <input
          type="search"
          className="admin-search"
          placeholder={t('Filter by ID, chat, user, mode or network')}
          aria-label={t('Filter chats')}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {failed && <p role="alert">{t('The chats could not be loaded.')}</p>}
      {!failed && !chats && <p role="status">{t('Loading…')}</p>}
      {shown && <ChatTable chats={shown} />}
    </div>
  );
};

export default AdminPage;
