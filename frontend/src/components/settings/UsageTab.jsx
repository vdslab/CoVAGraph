import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import UsageSummary from '../usage/UsageSummary';
import { getApiErrorMessage, getUserUsage } from '../../services/api';
import { formatCost, formatTokenCount } from '../../utils/usageFormat';
import { fillDays } from '../../utils/usageDays';
import DailyChart from './DailyChart';
import UsageTable from './UsageTable';
import { downloadUsageOnAltClick } from '../../utils/usageExport';
import { useT } from '../../i18n';

const PERIODS = [
  { id: '7', label: 'Last 7 days', params: { days: 7 } },
  { id: '30', label: 'Last 30 days', params: { days: 30 } },
  { id: '90', label: 'Last 90 days', params: { days: 90 } },
  { id: 'all', label: 'All time', params: { allTime: true } },
];

const METRICS = [
  { id: 'tokens', label: 'Tokens', value: (d) => d.input_tokens + d.output_tokens, format: formatTokenCount },
  { id: 'cost', label: 'Cost', value: (d) => d.estimated_cost_usd, format: formatCost },
];

/** The signed-in user's token usage and estimated cost over a period. */
const UsageTab = () => {
  const t = useT();
  const [period, setPeriod] = useState('30');
  const [metricId, setMetricId] = useState('tokens');
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    // A slower answer for a period the user already left must not replace
    // the report for the one now selected.
    let current = true;
    setError(null);
    const { params } = PERIODS.find((p) => p.id === period);
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    getUserUsage({ ...params, tz })
      .then((res) => { if (current) setReport(res.data); })
      .catch((err) => { if (current) setError(getApiErrorMessage(err)); });
    return () => { current = false; };
  }, [period]);

  const metric = METRICS.find((m) => m.id === metricId);
  const days = useMemo(
    () => (report ? fillDays(report.by_day, report.since) : []),
    [report],
  );

  return (
    <section className="settings-section" aria-labelledby="settings-usage">
      <div className="settings-toolbar">
        <h3 id="settings-usage" className="settings-section__title"
          onClick={(event) => downloadUsageOnAltClick(event)}>{t('Token usage')}</h3>
        <select className="input settings-toolbar__select" value={period}
          onChange={(e) => setPeriod(e.target.value)} aria-label={t('Period')}>
          {PERIODS.map((p) => <option key={p.id} value={p.id}>{t(p.label)}</option>)}
        </select>
      </div>

      {error && <p className="settings-status settings-status--error">{error}</p>}
      {!report && !error && <p className="settings-description">{t('Loading…')}</p>}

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

          {report.by_model.length > 0 && (
            <UsageTable caption={t('By model')} rows={report.by_model}
              nameOf={(row) => ({ key: `${row.provider}/${row.model}`, node: <>{row.model}<span className="usage-table__sub">{row.provider}</span></> })} />
          )}
          {report.by_chat.length > 0 && (
            <UsageTable caption={t('By chat')} rows={report.by_chat}
              nameOf={(row) => ({
                key: `chat-${row.chat_id}`,
                node: row.chat_id
                  ? <Link to={`/chat/${row.chat_id}`}>{row.chat_name || t('Chat {id}', { id: row.chat_id })}</Link>
                  : t('Deleted chat'),
              })} />
          )}
          {report.by_day.length > 0 && (
            <UsageTable caption={t('By day')} rows={[...report.by_day].reverse()}
              nameOf={(row) => ({ key: row.date, node: row.date })} />
          )}

          <p className="usage-popover__note">
            {t('Input includes cached tokens; output includes reasoning. Costs are estimates from list prices; “+” marks totals that leave out models without a known price. Usage recorded before this breakdown existed lacks cache-write and reasoning counts.')}
          </p>
        </>
      )}
    </section>
  );
};

export default UsageTab;
