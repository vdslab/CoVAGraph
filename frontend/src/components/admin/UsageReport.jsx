import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { getAdminUsage, getApiErrorMessage } from '../../services/api';
import { useT } from '../../i18n';
import { startOfDay, toLocalInput } from '../../utils/adminFormat';
import { fillDays } from '../../utils/usageDays';
import { formatCost, formatTokenCount } from '../../utils/usageFormat';
import DailyChart from '../settings/DailyChart';
import UsageTable from '../settings/UsageTable';
import UsageSummary from '../usage/UsageSummary';
import UsageTags from './UsageTags';
import '../../pages/SettingsPage.css';

// Whole days in local time, today included.
const PERIODS = [
  { id: '1', label: 'Today', since: () => startOfDay() },
  { id: '7', label: 'Last 7 days', since: () => startOfDay(6) },
  { id: '30', label: 'Last 30 days', since: () => startOfDay(29) },
  { id: 'all', label: 'All time', since: () => null },
];
const METRICS = [
  { id: 'cost', label: 'Cost', value: (d) => d.estimated_cost_usd, format: formatCost },
  { id: 'tokens', label: 'Tokens', value: (d) => d.input_tokens + d.output_tokens, format: formatTokenCount },
];
const CHATS_SHOWN = 20;

/** Spending over a period, of everyone or of `userId` (ADR 0093). */
const UsageReport = ({ userId }) => {
  const t = useT();
  const everyone = userId === undefined;
  const [period, setPeriod] = useState({ id: '30', since: startOfDay(29), until: null });
  const [metricId, setMetricId] = useState('cost');
  const [allChats, setAllChats] = useState(false);
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');
  const [reloads, setReloads] = useState(0);

  const { since, until } = period;
  const backwards = Boolean(since && until && until <= since);

  useEffect(() => {
    if (backwards) return undefined;
    // A slower answer for a period already left must not replace this one's.
    let current = true;
    setError('');
    getAdminUsage({
      since: since?.toISOString(),
      until: until?.toISOString(),
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
      userId,
    })
      .then(({ data }) => { if (current) setReport(data); })
      .catch((err) => { if (current) setError(getApiErrorMessage(err)); });
    return () => { current = false; };
  }, [since, until, backwards, userId, reloads]);

  const metric = METRICS.find((m) => m.id === metricId);
  const days = useMemo(
    () => (report ? fillDays(report.by_day, report.since, report.until) : []),
    [report],
  );
  const setEdge = (edge) => (event) => setPeriod({
    ...period, id: 'custom', [edge]: event.target.value ? new Date(event.target.value) : null,
  });
  const chats = report ? report.by_chat.slice(0, allChats ? undefined : CHATS_SHOWN) : [];

  return (
    <>
      {report && (
        <UsageTags tags={report.tags}
          onShow={(tag) => setPeriod({
            id: 'custom',
            since: new Date(tag.starts_at),
            until: tag.ends_at ? new Date(tag.ends_at) : null,
          })}
          onChanged={everyone ? () => setReloads((n) => n + 1) : undefined} />
      )}
      <section className="admin-card settings-section" aria-label={t('Usage')}>
        <div className="admin-usage__controls">
          <label>
            <span>{t('Period')}</span>
            <select value={period.id} onChange={(event) => {
              const { id, since: from } = PERIODS.find((p) => p.id === event.target.value);
              setPeriod({ id, since: from(), until: null });
            }}>
              {period.id === 'custom' && <option value="custom">{t('Custom')}</option>}
              {PERIODS.map((p) => <option key={p.id} value={p.id}>{t(p.label)}</option>)}
            </select>
          </label>
          <label>
            <span>{t('From')}</span>
            <input type="datetime-local" value={toLocalInput(since)} onChange={setEdge('since')} />
          </label>
          <label>
            <span>{t('To (empty: now)')}</span>
            <input type="datetime-local" value={toLocalInput(until)} onChange={setEdge('until')} />
          </label>
        </div>
        {backwards && <p role="alert" className="admin-user-form__error">{t('The end must be after the start.')}</p>}
        {error && <p role="alert" className="admin-user-form__error">{error}</p>}
        {!report && !error && <p role="status">{t('Loading…')}</p>}
        {report && (
          <>
            <UsageSummary totals={report.totals} />
            <div className="settings-toolbar">
              <h4 className="settings-subtitle">{t('Per day')}</h4>
              <div className="segmented" role="radiogroup" aria-label={t('Chart metric')}>
                {METRICS.map((m) => (
                  <button key={m.id} type="button" role="radio" aria-checked={m.id === metricId}
                    onClick={() => setMetricId(m.id)}>{t(m.label)}</button>
                ))}
              </div>
            </div>
            <DailyChart days={days} metric={metric} />
            {everyone && report.by_user.length > 0 && (
              <UsageTable caption={t('By user')} rows={report.by_user}
                nameOf={(row) => ({
                  key: `user-${row.user_id}`,
                  node: row.username
                    ? <Link to={`/admin/users/${row.user_id}`}>{row.username}</Link>
                    : t('Deleted user'),
                })} />
            )}
            {chats.length > 0 && (
              <UsageTable caption={t('By chat')} rows={chats}
                nameOf={(row) => ({
                  key: `chat-${row.chat_id}`,
                  node: (
                    <>
                      <Link to={`/admin/chats/${row.chat_id}`}>{row.chat_name || t('Chat {id}', { id: row.chat_id })}</Link>
                      {everyone && <span className="usage-table__sub">{row.username}</span>}
                    </>
                  ),
                })} />
            )}
            {!allChats && report.by_chat.length > CHATS_SHOWN && (
              <div>
                <button type="button" className="btn btn-outline" onClick={() => setAllChats(true)}>
                  {t('Show all {count} chats', { count: report.by_chat.length })}
                </button>
              </div>
            )}
            {report.by_model.length > 0 && (
              <UsageTable caption={t('By model')} rows={report.by_model}
                nameOf={(row) => ({
                  key: `${row.provider}/${row.model}`,
                  node: <>{row.model}<span className="usage-table__sub">{row.provider}</span></>,
                })} />
            )}
            {report.by_day.length > 0 && (
              <UsageTable caption={t('By day')} rows={[...report.by_day].reverse()}
                nameOf={(row) => ({ key: row.date, node: row.date })} />
            )}
            <p className="admin-muted admin-usage__hint">
              {t('Costs are estimates from list prices, not the provider’s bill. “+” marks totals that leave out models without a known price.')}
            </p>
          </>
        )}
      </section>
    </>
  );
};

export default UsageReport;
