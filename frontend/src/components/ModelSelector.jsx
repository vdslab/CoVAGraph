import { useEffect, useState } from 'react';
import { useChatStore } from '../stores/chatStore';
import { useSettingsStore } from '../stores/settingsStore';
import { defaultModelLabel } from '../utils/llmModels';
import { useT } from '../i18n';

const DEFAULT_VALUE = 'default';
const encodeValue = (provider, model) => `${provider}::${model}`;

const ModelSelector = () => {
  const t = useT();
  const chatId = useChatStore((state) => state.chatId);
  const chatProvider = useChatStore((state) => state.chatProvider);
  const chatModel = useChatStore((state) => state.chatModel);
  const llmProviders = useChatStore((state) => state.llmProviders);
  const fetchLlmProviders = useChatStore((state) => state.fetchLlmProviders);
  const updateChatSettings = useChatStore((state) => state.updateChatSettings);
  const settings = useSettingsStore((state) => state.settings);
  const fetchSettings = useSettingsStore((state) => state.fetchSettings);
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    fetchLlmProviders().catch(() => {});
    fetchSettings().catch(() => {});
  }, [fetchLlmProviders, fetchSettings]);

  if (llmProviders.length === 0 || !chatId) return null;

  const value = chatProvider && chatModel ? encodeValue(chatProvider, chatModel) : DEFAULT_VALUE;
  const defaultLabel = defaultModelLabel(llmProviders, settings);

  const handleChange = async (e) => {
    const raw = e.target.value;
    setIsSaving(true);
    try {
      if (raw === DEFAULT_VALUE) {
        await updateChatSettings(chatId, { provider: null, model: null });
      } else {
        const [provider, model] = raw.split('::');
        await updateChatSettings(chatId, { provider, model });
      }
    } catch (error) {
      console.error('Failed to update chat model:', error);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <select
      value={value}
      onFocus={() => fetchLlmProviders().catch(() => {})}
      onChange={handleChange}
      disabled={isSaving}
      title={t('LLM provider/model used for this chat. Default follows your settings.')}
      style={{
        padding: '0.3125rem 0.75rem',
        borderRadius: 'var(--md-sys-shape-full)',
        border: '1px solid var(--md-sys-color-outline-subtle)',
        backgroundColor: 'var(--md-sys-color-surface-container)',
        color: 'var(--md-sys-color-on-surface-variant)',
        fontSize: '0.78125rem',
        fontWeight: 500,
        cursor: isSaving ? 'wait' : 'pointer',
        maxWidth: '180px',
        minWidth: 0,
        flexShrink: 1,
        textOverflow: 'ellipsis',
        outline: 'none',
        transition: 'all 0.15s ease',
      }}
    >
      <option value={DEFAULT_VALUE}>{defaultLabel}</option>
      {value !== DEFAULT_VALUE && !llmProviders.some((p) => p.id === chatProvider
        && p.models.some((m) => m.id === chatModel)) && (
        <option disabled value={value}>{t('{model} unavailable — choose another', { model: chatModel })}</option>
      )}
      {llmProviders.map((provider) => (
        <optgroup key={provider.id} label={provider.label}>
          {provider.models.map((model) => (
            <option key={model.id} value={encodeValue(provider.id, model.id)}>
              {model.label}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
};

export default ModelSelector;
