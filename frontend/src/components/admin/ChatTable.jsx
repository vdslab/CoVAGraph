import { Link } from 'react-router-dom';
import { useT } from '../../i18n';
import { when } from '../../utils/adminFormat';
import { formatCost, formatTokenCount } from '../../utils/usageFormat';

/** Chats with their counts and all-time cost, as the administrator lists them. */
const ChatTable = ({ chats, showUser = true }) => {
  const t = useT();
  return (
    <div className="admin-card admin-table-wrap">
      <table className="admin-table">
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col" className="admin-table__name">{t('Chat')}</th>
            {showUser && <th scope="col">{t('User')}</th>}
            <th scope="col">{t('Mode')}</th>
            <th scope="col">{t('Network')}</th>
            <th scope="col" className="num">{t('Turns')}</th>
            <th scope="col" className="num">{t('Tools')}</th>
            <th scope="col" className="num">{t('Tokens in / out')}</th>
            <th scope="col" className="num">{t('Est. cost')}</th>
            <th scope="col">{t('Last active')}</th>
          </tr>
        </thead>
        <tbody>
          {chats.map((chat) => (
            <tr key={chat.id}>
              <td className="num">{chat.id}</td>
              <td className="admin-table__name"><Link to={`/admin/chats/${chat.id}`}>{chat.name}</Link></td>
              {showUser && <td><Link to={`/admin/users/${chat.user_id}`}>{chat.username}</Link></td>}
              <td>{chat.presentation_mode}</td>
              <td>{chat.network ?? '—'}</td>
              <td className="num">{chat.turns}</td>
              <td className="num">{chat.tool_calls}</td>
              <td className="num">
                {formatTokenCount(chat.input_tokens)} / {formatTokenCount(chat.output_tokens)}
              </td>
              <td className="num">{formatCost(chat.estimated_cost_usd)}</td>
              <td>{when(chat.last_active_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {chats.length === 0 && <p className="admin-empty">{t('No chats match.')}</p>}
    </div>
  );
};

export default ChatTable;
