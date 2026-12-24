import { formatTokenCount, formatTotalCost } from '../../utils/usageFormat';
import { useT } from '../../i18n';

const DailyChart = ({ days, metric }) => {
  const t = useT();
  const max = Math.max(...days.map(metric.value), 0);
  if (days.length === 0 || max === 0) {
    return <p className="settings-description">{t('No usage in this period.')}</p>;
  }
  return (
    <div className="daily-chart" role="img"
      aria-label={t('{metric} per day; exact values are in the table below.', { metric: t(metric.label) })}>
      <div className="daily-chart__plot">
        {days.map((day) => {
          const value = metric.value(day);
          return (
            <div key={day.date} className="daily-chart__slot" tabIndex={0}>
              <div className="daily-chart__bar" style={{ height: `${Math.max((value / max) * 100, value ? 2 : 0)}%` }} />
              <div className="daily-chart__tip" role="tooltip">
                <strong>{day.date}</strong>
                <span>
                  {t('{input} in · {output} out', {
                    input: formatTokenCount(day.input_tokens),
                    output: formatTokenCount(day.output_tokens),
                  })}
                </span>
                <span>{t('{cost} · {count} tasks', { cost: formatTotalCost(day), count: day.task_count })}</span>
              </div>
            </div>
          );
        })}
      </div>
      <div className="daily-chart__axis">
        <span>{days[0].date}</span>
        <span>{t('max {value}', { value: metric.format(max) })}</span>
        <span>{days[days.length - 1].date}</span>
      </div>
    </div>
  );
};

export default DailyChart;
