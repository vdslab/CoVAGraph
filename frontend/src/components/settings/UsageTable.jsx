import { formatTotalCost } from '../../utils/usageFormat';
import { useT } from '../../i18n';

const UsageTable = ({ caption, rows, nameOf }) => {
  const t = useT();
  return (
  <div className="usage-table-wrap">
  <table className="usage-table">
    <caption>{caption}</caption>
    <thead>
      <tr><th>{t('Name')}</th><th>{t('Input')}</th><th>{t('Cached')}</th><th>{t('Output')}</th><th>{t('Reasoning')}</th><th>{t('Requests')}</th><th>{t('Est. cost')}</th></tr>
    </thead>
    <tbody>
      {rows.map((row) => (
        <tr key={nameOf(row).key}>
          <td>{nameOf(row).node}</td>
          <td>{row.input_tokens.toLocaleString()}</td>
          <td>{row.cached_input_tokens.toLocaleString()}</td>
          <td>{row.output_tokens.toLocaleString()}</td>
          <td>{row.reasoning_tokens.toLocaleString()}</td>
          <td>{row.request_count.toLocaleString()}</td>
          <td>{formatTotalCost(row)}</td>
        </tr>
      ))}
    </tbody>
  </table>
  </div>
  );
};

export default UsageTable;
