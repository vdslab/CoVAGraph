import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { createAdminUser, getAdminUsers, getApiErrorMessage, updateAdminUser } from '../services/api';
import { useChatStore } from '../stores/chatStore';
import { LanguageSelect } from '../components/admin/AccountSettings';
import { applyToOwnAccount } from '../components/admin/ownAccount';
import DefaultModelSelect from '../components/settings/DefaultModelSelect';
import { useT } from '../i18n';
import './AdminPage.css';

const PASSWORD_CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';

const generatePassword = (length = 12) => {
  const bytes = new Uint32Array(length);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (v) => PASSWORD_CHARS[v % PASSWORD_CHARS.length]).join('');
};

export default function UserAdminPage() {
  const t = useT();
  const llmProviders = useChatStore((state) => state.llmProviders);
  const fetchLlmProviders = useChatStore((state) => state.fetchLlmProviders);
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
    fetchLlmProviders().catch(() => {});
  }, [fetchLlmProviders]);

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
      setStatus(t('Created user {name}.', { name: data.username }));
      setUsername('');
      setPassword('');
      setShowPassword(false);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  // An account's language or default model, saved as soon as it is picked.
  const save = async (user, change) => {
    setSavingId(user.id);
    setListError('');
    try {
      const { data } = await updateAdminUser(user.id, change);
      setUsers((prev) => prev.map((row) => (row.id === data.id ? data : row)));
      applyToOwnAccount(data);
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
        <h2>{t('Users')}</h2>
        <Link to="/admin" className="admin-back">{t('← All chats')}</Link>
      </div>

      <section className="admin-card" aria-label={t('Create user')}>
        <h3>{t('Create user')}</h3>
        <form className="admin-user-form" onSubmit={handleSubmit}>
          <div className="admin-user-form__row">
            <label htmlFor="admin-new-username">{t('Username')}</label>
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
              placeholder={t('e.g. participant01')}
            />
          </div>
          <div className="admin-user-form__row">
            <label htmlFor="admin-new-password">{t('Password')}</label>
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
                placeholder={t('At least 8 characters')}
              />
              <button
                type="button"
                className="btn btn-outline"
                onClick={() => setShowPassword((prev) => !prev)}
              >
                {showPassword ? t('Hide') : t('Show')}
              </button>
              <button
                type="button"
                className="btn btn-outline"
                onClick={handleGenerate}
              >
                {t('Generate')}
              </button>
            </div>
          </div>
          <div className="admin-user-form__row">
            <label htmlFor="admin-new-language">{t('Language')}</label>
            <LanguageSelect id="admin-new-language" value={language}
              onChange={(event) => setLanguage(event.target.value)} />
          </div>
          <div className="admin-page__actions">
            <button type="submit" className="btn btn-primary" disabled={busy || !valid}>
              {busy ? t('Creating…') : t('Create user')}
            </button>
            {status && <span role="status">{status}</span>}
            {error && <span role="alert" className="admin-user-form__error">{error}</span>}
          </div>
        </form>
      </section>

      <section className="admin-card admin-table-wrap" aria-label={t('Existing users')}>
        <div className="admin-user-list__head">
          <h3>{t('Existing users')}{users ? ` (${users.length})` : ''}</h3>
        </div>
        {listError && <p role="alert" className="admin-user-form__error admin-user-list__error">{listError}</p>}
        {loadFailed && <p role="alert" className="admin-empty">{t('The users could not be loaded.')}</p>}
        {!loadFailed && !users && <p role="status" className="admin-empty">{t('Loading…')}</p>}
        {users && (
          <table className="admin-table">
            <thead>
              <tr>
                <th scope="col" className="num">ID</th>
                <th scope="col">{t('Username')}</th>
                <th scope="col">{t('Role')}</th>
                <th scope="col" className="num">{t('Chats')}</th>
                <th scope="col">{t('Language')}</th>
                <th scope="col">{t('Default model')}</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.id}>
                  <td className="num">{user.id}</td>
                  <td><Link to={`/admin/users/${user.id}`}>{user.username}</Link></td>
                  <td>{user.is_admin ? t('Administrator') : t('User')}</td>
                  <td className="num">{user.chat_count}</td>
                  <td>
                    <LanguageSelect value={user.language} disabled={savingId !== null}
                      aria-label={t('Language of {name}', { name: user.username })}
                      onChange={(event) => save(user, { language: event.target.value })} />
                  </td>
                  <td>
                    <DefaultModelSelect className="admin-language" providers={llmProviders}
                      provider={user.default_provider} model={user.default_model}
                      disabled={savingId !== null || llmProviders.length === 0}
                      aria-label={t('Default model of {name}', { name: user.username })}
                      onChange={(provider, model) => save(user, {
                        default_provider: provider, default_model: model,
                      })} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
