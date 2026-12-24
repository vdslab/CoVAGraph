import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { createAdminUser, getAdminUsers, getApiErrorMessage, updateAdminUser } from '../services/api';
import { useAuthStore } from '../stores/authStore';
import { LANGUAGES } from '../i18n';
import './AdminPage.css';

const PASSWORD_CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';

const generatePassword = (length = 12) => {
  const bytes = new Uint32Array(length);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (v) => PASSWORD_CHARS[v % PASSWORD_CHARS.length]).join('');
};

const LanguageSelect = (props) => (
  <select className="admin-language" {...props}>
    {LANGUAGES.map(({ id, label }) => <option key={id} value={id} lang={id}>{label}</option>)}
  </select>
);

export default function UserAdminPage() {
  const [users, setUsers] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [language, setLanguage] = useState('ja');
  const [savingId, setSavingId] = useState(null);
  const [listError, setListError] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    getAdminUsers()
      .then(({ data }) => setUsers(data))
      .catch(() => setLoadFailed(true));
  }, []);

  const handleGenerate = () => {
    setPassword(generatePassword(12));
    setShowPassword(true);
    setError('');
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    const trimmed = username.trim();
    setBusy(true);
    setStatus('');
    setError('');
    try {
      const { data } = await createAdminUser(trimmed, password, language);
      setUsers((prev) => (prev ? [data, ...prev] : [data]));
      setStatus(`Created user ${data.username}.`);
      setUsername('');
      setPassword('');
      setShowPassword(false);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  // The language of an account's screens (ADR 0085), saved as soon as it is picked.
  const changeLanguage = async (user, next) => {
    setSavingId(user.id);
    setListError('');
    try {
      const { data } = await updateAdminUser(user.id, { language: next });
      setUsers((prev) => prev.map((row) => (row.id === data.id ? data : row)));
      const { user: me, setUserLanguage } = useAuthStore.getState();
      if (me?.id === data.id) setUserLanguage(data.language);
    } catch (err) {
      setListError(getApiErrorMessage(err));
    } finally {
      setSavingId(null);
    }
  };

  const valid = /^[A-Za-z0-9._-]{1,50}$/.test(username.trim()) && password.length >= 8 && password.length <= 128;

  return (
    <div className="admin-page">
      <div className="admin-page__head">
        <h2>Users</h2>
        <Link to="/admin" className="admin-back">← All chats</Link>
      </div>

      <section className="admin-card" aria-label="Create user">
        <h3>Create user</h3>
        <form className="admin-user-form" onSubmit={handleSubmit}>
          <div className="admin-user-form__row">
            <label htmlFor="admin-new-username">Username</label>
            <input
              id="admin-new-username"
              type="text"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              minLength={1}
              maxLength={50}
              pattern="[A-Za-z0-9._-]+"
              autoComplete="off"
              required
              placeholder="e.g. participant01"
            />
          </div>
          <div className="admin-user-form__row">
            <label htmlFor="admin-new-password">Password</label>
            <div className="admin-user-form__password">
              <input
                id="admin-new-password"
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                minLength={8}
                maxLength={128}
                autoComplete="new-password"
                required
                placeholder="At least 8 characters"
              />
              <button
                type="button"
                className="btn btn-outline"
                onClick={() => setShowPassword((prev) => !prev)}
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
              <button
                type="button"
                className="btn btn-outline"
                onClick={handleGenerate}
              >
                Generate
              </button>
            </div>
          </div>
          <div className="admin-user-form__row">
            <label htmlFor="admin-new-language">Language</label>
            <LanguageSelect id="admin-new-language" value={language}
              onChange={(event) => setLanguage(event.target.value)} />
          </div>
          <div className="admin-page__actions">
            <button type="submit" className="btn btn-primary" disabled={busy || !valid}>
              {busy ? 'Creating…' : 'Create user'}
            </button>
            {status && <span role="status">{status}</span>}
            {error && <span role="alert" className="admin-user-form__error">{error}</span>}
          </div>
        </form>
      </section>

      <section className="admin-card admin-table-wrap" aria-label="Existing users">
        <div className="admin-user-list__head">
          <h3>Existing users{users ? ` (${users.length})` : ''}</h3>
        </div>
        {listError && <p role="alert" className="admin-user-form__error admin-user-list__error">{listError}</p>}
        {loadFailed && <p role="alert" className="admin-empty">The users could not be loaded.</p>}
        {!loadFailed && !users && <p role="status" className="admin-empty">Loading…</p>}
        {users && (
          <table className="admin-table">
            <thead>
              <tr>
                <th scope="col" className="num">ID</th>
                <th scope="col">Username</th>
                <th scope="col">Role</th>
                <th scope="col">Language</th>
                <th scope="col" className="num">Chats</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.id}>
                  <td className="num">{user.id}</td>
                  <td>{user.username}</td>
                  <td>{user.is_admin ? 'Admin' : 'User'}</td>
                  <td>
                    <LanguageSelect value={user.language} disabled={savingId !== null}
                      aria-label={`Language of ${user.username}`}
                      onChange={(event) => changeLanguage(user, event.target.value)} />
                  </td>
                  <td className="num">{user.chat_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
