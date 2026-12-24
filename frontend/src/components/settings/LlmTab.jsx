import { useEffect, useState } from 'react';
import { useChatStore } from '../../stores/chatStore';
import { useSettingsStore } from '../../stores/settingsStore';
import { getApiErrorMessage } from '../../services/api';
import DefaultModelSelect from './DefaultModelSelect';
import SettingsStatus from './SettingsStatus';
import { useT } from '../../i18n';

const NONE = { provider: null, model: null };

const LlmTab = () => {
  const t = useT();
  const llmProviders = useChatStore((state) => state.llmProviders);
  const fetchLlmProviders = useChatStore((state) => state.fetchLlmProviders);
  const settings = useSettingsStore((state) => state.settings);
  const fetchSettings = useSettingsStore((state) => state.fetchSettings);
  const setDefaultModel = useSettingsStore((state) => state.setDefaultModel);
  const [value, setValue] = useState(NONE);
  const [status, setStatus] = useState({ kind: null, message: '' });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    fetchLlmProviders().catch(() => {});
    fetchSettings({ force: true }).catch(() => {});
  }, [fetchLlmProviders, fetchSettings]);

  const savedProvider = settings?.default_provider ?? null;
  const savedModel = settings?.default_model ?? null;
  useEffect(() => {
    setValue({ provider: savedProvider, model: savedModel });
  }, [savedProvider, savedModel]);
  const unchanged = value.provider === savedProvider && value.model === savedModel;

  const handleSave = async () => {
    setSaving(true);
    setStatus({ kind: null, message: '' });
    try {
      await setDefaultModel(value.provider, value.model);
      setStatus({ kind: 'success', message: t('Saved. Chats without their own model now use it.') });
    } catch (error) {
      setStatus({ kind: 'error', message: getApiErrorMessage(error) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="settings-section" aria-labelledby="settings-llm">
      <h3 id="settings-llm" className="settings-section__title">{t('Default model')}</h3>
      <p className="settings-description">
        {t("The model a chat uses unless you pick one for that chat in its header. A chat's own choice always wins.")}
      </p>
      <label className="settings-field">
        <span className="settings-label">{t('Model')}</span>
        <DefaultModelSelect className="input" providers={llmProviders} provider={value.provider}
          model={value.model} disabled={llmProviders.length === 0}
          onChange={(provider, model) => setValue({ provider, model })} />
      </label>
      <SettingsStatus status={status} />
      <div>
        <button className="btn btn-primary" type="button" onClick={handleSave}
          disabled={saving || unchanged}>
          {saving ? t('Saving…') : t('Save')}
        </button>
      </div>
    </section>
  );
};

export default LlmTab;
