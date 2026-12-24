import { Link } from 'react-router-dom';
import UsageReport from '../components/admin/UsageReport';
import { useT } from '../i18n';
import './AdminPage.css';

/** What every account spent, by period, user, chat and tag (ADR 0093). */
export default function UsageAdminPage() {
  const t = useT();
  return (
    <div className="admin-page">
      <div className="admin-page__head">
        <h2>{t('Usage and cost')}</h2>
        <Link to="/admin" className="admin-back">{t('← All chats')}</Link>
      </div>
      <UsageReport />
    </div>
  );
}
