import { useEffect, useState } from 'react';
import { useChatStore } from '../../stores/chatStore';
import { useSettingsStore } from '../../stores/settingsStore';
import { serverDefaultLabel } from '../../utils/llmModels';
import { getApiErrorMessage } from '../../services/api';
import SettingsStatus from './SettingsStatus';
import { useT } from '../../i18n';

const encodeValue = (provider, model) => `${provider}::${model}`;
const SERVER_DEFAULT = 'server-default';

const LlmTab = () => {
  const t = useT();
  const llmProviders = useChatStore((state) => state.llmProviders);
  const fetchLlmProviders = useChatStore((state) => state.fetchLlmProviders);
  const settings = useSettingsStore((state) => state.settings);
  const fetchSettings = useSettingsStore((state) => state.fetchSettings);
  const setDefaultModel = useSettingsStore((state) => state.setDefaultModel);
  const [value, setValue] = useState(SERVER_DEFAULT);
  const [status, setStatus] = useState({ kind: null, message: '' });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    fetchLlmProviders().catch(() => {});
    fetchSettings({ force: true }).catch(() => {});
  }, [fetchLlmProviders, fetchSettings]);

  const saved = settings?.default_provider && settings?.default_model
    ? encodeValue(settings.default_provider, settings.default_model)
    : SERVER_DEFAULT;

  useEffect(() => { setValue(saved); }, [saved]);

  const savedIsOffered = saved === SERVER_DEFAULT || llmProviders.some((provider) =>
    provider.models.some((model) => encodeValue(provider.id, model.id) === saved));

  const handleSave = async () => {
    setSaving(true);
    setStatus({ kind: null, message: '' });
    try {
      if (value === SERVER_DEFAULT) {
        await setDefaultModel(null, null);
      } else {
        const [provider, model] = value.split('::');
        await setDefaultModel(provider, model);
      }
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
        <select className="input" value={value} onChange={(e) => setValue(e.target.value)}
          disabled={llmProviders.length === 0}>
          <option value={SERVER_DEFAULT}>{serverDefaultLabel(llmProviders)}</option>
          {!savedIsOffered && (
            <option value={saved}>{t('{model} (unavailable)', { model: settings.default_model })}</option>
          )}
          {llmProviders.map((provider) => (
            <optgroup key={provider.id} label={provider.label}>
              {provider.models.map((model) => (
                <option key={model.id} value={encodeValue(provider.id, model.id)}>{model.label}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      <SettingsStatus status={status} />
      <div>
        <button className="btn btn-primary" type="button" onClick={handleSave}
          disabled={saving || value === saved}>
          {saving ? t('Saving…') : t('Save')}
        </button>
      </div>
    </section>
  );
};

export default LlmTab;
