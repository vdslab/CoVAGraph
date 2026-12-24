import { formatTokenCount, formatTotalCost } from '../../utils/usageFormat';
import { useT } from '../../i18n';
import './usage.css';

// The token counts and cost of a usage total, in the normalized meaning of
// ADR 0025: input includes cache reads/writes, output includes reasoning.
const UsageSummary = ({ totals, showRequests = true }) => {
  const t = useT();
  const uncached = Math.max(
    (totals.input_tokens || 0) - (totals.cached_input_tokens || 0) - (totals.cache_write_tokens || 0),
    0,
  );
  const cells = [
    {
      label: t('Input'),
      value: totals.input_tokens,
      detail: [
        t('{count} new', { count: formatTokenCount(uncached) }),
        totals.cached_input_tokens ? t('{count} cache read', { count: formatTokenCount(totals.cached_input_tokens) }) : null,
        totals.cache_write_tokens ? t('{count} cache write', { count: formatTokenCount(totals.cache_write_tokens) }) : null,
      ].filter(Boolean).join(' · '),
    },
    {
      label: t('Output'),
      value: totals.output_tokens,
      detail: totals.reasoning_tokens
        ? t('{count} reasoning', { count: formatTokenCount(totals.reasoning_tokens) })
        : null,
    },
  ];

  return (
    <div className="usage-summary">
      {cells.map((cell) => (
        <div key={cell.label} className="usage-summary__cell">
          <span className="usage-summary__label">{cell.label}</span>
          <span className="usage-summary__value" title={(cell.value || 0).toLocaleString()}>
            {formatTokenCount(cell.value)}
          </span>
          {cell.detail && <span className="usage-summary__detail">{cell.detail}</span>}
        </div>
      ))}
      <div className="usage-summary__cell">
        <span className="usage-summary__label">{t('Est. cost')}</span>
        <span className="usage-summary__value">{formatTotalCost(totals)}</span>
        <span className="usage-summary__detail">
          {[
            showRequests && totals.request_count ? t('{count} requests', { count: totals.request_count }) : null,
            totals.unpriced_count ? t('{count} unpriced', { count: totals.unpriced_count }) : null,
          ].filter(Boolean).join(' · ') || null}
        </span>
      </div>
    </div>
  );
};

export default UsageSummary;
