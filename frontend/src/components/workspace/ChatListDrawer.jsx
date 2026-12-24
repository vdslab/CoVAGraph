import { X } from 'lucide-react';
import ChatList from '../ChatList';
import { useT } from '../../i18n';

/** The chat list as a drawer at the left edge of the workspace. */
const ChatListDrawer = ({ currentChatId, onClose }) => {
  const t = useT();
  return (
  <div
    className="fade-in workspace-drawer"
    style={{
      width: '280px',
      borderRight: '1px solid var(--md-sys-color-outline-subtle)',
      backgroundColor: 'var(--md-sys-color-surface-container-low)',
      display: 'flex',
      flexDirection: 'column',
      zIndex: 20,
    }}
  >
    <div
      style={{
        padding: '0.75rem 1rem',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        borderBottom: '1px solid var(--md-sys-color-outline-subtle)',
      }}
    >
      <span
        style={{
          fontSize: '0.875rem',
          fontWeight: 700,
          fontFamily: 'var(--font-family-brand)',
          color: 'var(--md-sys-color-on-surface)',
        }}
      >
        {t('Workspaces')}
      </span>
      <button
        onClick={onClose}
        className="btn btn-ghost"
        style={{
          width: '28px',
          height: '28px',
          padding: 0,
          borderRadius: '50%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
        aria-label={t('Close chat list')}
      >
        <X size={16} />
      </button>
    </div>
    <ChatList currentChatId={currentChatId} onClose={onClose} />
  </div>
  );
};

export default ChatListDrawer;
