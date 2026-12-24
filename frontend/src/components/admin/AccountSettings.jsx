import { useEffect, useState } from 'react';
import { getApiErrorMessage, updateAdminUser } from '../../services/api';
import { useChatStore } from '../../stores/chatStore';
import { LANGUAGES, useT } from '../../i18n';
import DefaultModelSelect from '../settings/DefaultModelSelect';
import { applyToOwnAccount } from './ownAccount';

export const LanguageSelect = (props) => (
  <select className="admin-language" {...props}>
    {LANGUAGES.map(({ id, label }) => <option key={id} value={id} lang={id}>{label}</option>)}
  </select>
);

/** An account's language and default model, saved as soon as they are picked. */
const AccountSettings = ({ user, onSaved }) => {
  const t = useT();
  const llmProviders = useChatStore((state) => state.llmProviders);
  const fetchLlmProviders = useChatStore((state) => state.fetchLlmProviders);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState({ error: false, text: '' });

  useEffect(() => { fetchLlmProviders().catch(() => {}); }, [fetchLlmProviders]);

  const save = async (change) => {
    setSaving(true);
    setMessage({ error: false, text: '' });
    try {
      const { data } = await updateAdminUser(user.id, change);
      applyToOwnAccount(data);
      onSaved(data);
      setMessage({ error: false, text: 'Saved.' });
    } catch (err) {
      setMessage({ error: true, text: getApiErrorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="admin-usage__controls">
      <label>
        <span>{t('Language')}</span>
        <LanguageSelect value={user.language} disabled={saving}
          onChange={(event) => save({ language: event.target.value })} />
      </label>
      <label>
        <span>{t('Default model')}</span>
        <DefaultModelSelect className="admin-language" providers={llmProviders}
          provider={user.default_provider} model={user.default_model}
          disabled={saving || llmProviders.length === 0}
          onChange={(provider, model) => save({ default_provider: provider, default_model: model })} />
      </label>
      {message.text && (
        <span role={message.error ? 'alert' : 'status'}
          className={message.error ? 'admin-user-form__error' : undefined}>{t(message.text)}</span>
      )}
      <p className="admin-muted admin-usage__hint">
        {t('The default model applies to chats that have not picked their own.')}
      </p>
    </div>
  );
};

export default AccountSettings;
