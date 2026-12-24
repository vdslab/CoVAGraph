import { useSearchParams } from 'react-router-dom';
import AccountTab from '../components/settings/AccountTab';
import LlmTab from '../components/settings/LlmTab';
import UsageTab from '../components/settings/UsageTab';
import '../components/usage/usage.css';
import './SettingsPage.css';
import { useT } from '../i18n';

const TABS = [
  { id: 'account', label: 'Account' },
  { id: 'llm', label: 'LLM' },
  { id: 'usage', label: 'Usage' },
];

const SettingsPage = () => {
  const t = useT();
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = searchParams.get('tab');
  const tab = TABS.some(({ id }) => id === requested) ? requested : 'account';

  return (
    <div className="settings-page">
      <h2 className="settings-page__title">{t('Settings')}</h2>
      <div className="settings-tabs" role="tablist" aria-label={t('Settings sections')}>
        {TABS.map(({ id, label }) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id}
            onClick={() => setSearchParams({ tab: id })}>
            {t(label)}
          </button>
        ))}
      </div>
      <div className="settings-card" role="tabpanel">
        {tab === 'account' && <AccountTab />}
        {tab === 'llm' && <LlmTab />}
        {tab === 'usage' && <UsageTab />}
      </div>
    </div>
  );
};

export default SettingsPage;
