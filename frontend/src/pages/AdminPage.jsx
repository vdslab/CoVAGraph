import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { getAdminChats } from '../services/api';
import { formatCost, formatTokenCount } from '../utils/usageFormat';
import './AdminPage.css';

const when = (iso) => (iso ? new Date(iso).toLocaleString() : '—');

/** Every user's chats, most recently active first (ADR 0075). Read only. */
const AdminPage = () => {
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
        <h2>All chats</h2>
        <div className="admin-page__actions">
          <Link className="btn btn-outline" to="/admin/users">Manage users</Link>
          <Link className="btn btn-outline" to="/admin/models">Manage models</Link>
        </div>
        <input
          type="search"
          className="admin-search"
          placeholder="Filter by ID, chat, user, mode or network"
          aria-label="Filter chats"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      {failed && <p role="alert">The chats could not be loaded.</p>}
      {!failed && !chats && <p role="status">Loading…</p>}
      {shown && (
        <div className="admin-card admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col" className="admin-table__name">Chat</th>
                <th scope="col">User</th>
                <th scope="col">Mode</th>
                <th scope="col">Network</th>
                <th scope="col" className="num">Turns</th>
                <th scope="col" className="num">Tools</th>
                <th scope="col" className="num">Tokens in / out</th>
                <th scope="col" className="num">Cost</th>
                <th scope="col">Last active</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((chat) => (
                <tr key={chat.id}>
                  <td className="num">{chat.id}</td>
                  <td className="admin-table__name"><Link to={`/admin/chats/${chat.id}`}>{chat.name}</Link></td>
                  <td>{chat.username}</td>
                  <td>{chat.presentation_mode}</td>
                  <td>{chat.network ?? '—'}</td>
                  <td className="num">{chat.turns}</td>
                  <td className="num">{chat.tool_calls}</td>
                  <td className="num">
                    {formatTokenCount(chat.input_tokens)} / {formatTokenCount(chat.output_tokens)}
                  </td>
                  <td className="num">{formatCost(chat.estimated_cost_usd)}</td>
                  <td>{when(chat.last_active_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {shown.length === 0 && <p className="admin-empty">No chats match.</p>}
        </div>
      )}
    </div>
  );
};

export default AdminPage;
