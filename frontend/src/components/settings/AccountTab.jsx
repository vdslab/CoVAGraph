import { useState } from 'react';
import { useAuthStore } from '../../stores/authStore';
import { useSettingsStore } from '../../stores/settingsStore';
import { getApiErrorMessage } from '../../services/api';
import SettingsStatus from './SettingsStatus';
import { LANGUAGES, getLanguage, useT } from '../../i18n';

const MIN_PASSWORD_LENGTH = 8;

/** The language of the account's screens (ADR 0085); saved as soon as it is picked. */
const LanguageField = () => {
  const t = useT();
  const language = useAuthStore((state) => state.user?.language) ?? getLanguage();
  const setLanguage = useSettingsStore((state) => state.setLanguage);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const handleChange = async (event) => {
    setSaving(true);
    setError('');
    try {
      await setLanguage(event.target.value);
    } catch (failure) {
      setError(getApiErrorMessage(failure));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="settings-field">
      <label className="settings-label" htmlFor="settings-language">{t('Language')}</label>
      <select id="settings-language" className="input" value={language} disabled={saving}
        aria-describedby="settings-language-hint" onChange={handleChange}>
        {LANGUAGES.map(({ id, label }) => <option key={id} value={id} lang={id}>{label}</option>)}
      </select>
      <span id="settings-language-hint" className="settings-hint">
        {t('Used for the screens. The agent replies in the language you write in.')}
      </span>
      {error && <span role="alert" className="settings-hint settings-hint--error">{error}</span>}
    </div>
  );
};

const AccountTab = () => {
  const t = useT();
  const user = useAuthStore((state) => state.user);
  const changePassword = useSettingsStore((state) => state.changePassword);
  const [form, setForm] = useState({ current: '', next: '', confirm: '' });
  const [status, setStatus] = useState({ kind: null, message: '' });
  const [saving, setSaving] = useState(false);

  const update = (field) => (event) => setForm({ ...form, [field]: event.target.value });

  const mismatch = form.confirm && form.next !== form.confirm;
  const tooShort = form.next && form.next.length < MIN_PASSWORD_LENGTH;
  const canSubmit = form.current && form.next && form.confirm && !mismatch && !tooShort && !saving;

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!canSubmit) return;
    setSaving(true);
    setStatus({ kind: null, message: '' });
    try {
      await changePassword(form.current, form.next);
      setForm({ current: '', next: '', confirm: '' });
      setStatus({
        kind: 'success',
        message: t('Password changed. Other devices have been signed out.'),
      });
    } catch (error) {
      setStatus({ kind: 'error', message: getApiErrorMessage(error) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="settings-section" aria-labelledby="settings-password">
      <div className="settings-field-row">
        <span className="settings-label">{t('Username')}</span>
        <span>{user?.username}</span>
      </div>
      <LanguageField />

      <h3 id="settings-password" className="settings-section__title">{t('Change password')}</h3>
      <form className="settings-form" onSubmit={handleSubmit}>
        <label className="settings-field">
          <span className="settings-label">{t('Current password')}</span>
          <input className="input" type="password" autoComplete="current-password"
            value={form.current} onChange={update('current')} />
        </label>
        <label className="settings-field">
          <span className="settings-label">{t('New password')}</span>
          <input className="input" type="password" autoComplete="new-password"
            value={form.next} onChange={update('next')} aria-invalid={Boolean(tooShort)} />
          <span className={`settings-hint${tooShort ? ' settings-hint--error' : ''}`}>
            {t('At least {count} characters.', { count: MIN_PASSWORD_LENGTH })}
          </span>
        </label>
        <label className="settings-field">
          <span className="settings-label">{t('Confirm new password')}</span>
          <input className="input" type="password" autoComplete="new-password"
            value={form.confirm} onChange={update('confirm')} aria-invalid={Boolean(mismatch)} />
          {mismatch && <span className="settings-hint settings-hint--error">{t('Passwords do not match.')}</span>}
        </label>
        <SettingsStatus status={status} />
        <div>
          <button className="btn btn-primary" type="submit" disabled={!canSubmit}>
            {saving ? t('Changing…') : t('Change password')}
          </button>
        </div>
      </form>
    </section>
  );
};

export default AccountTab;
