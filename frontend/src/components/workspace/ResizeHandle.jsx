import { SIDEBAR_MAX, SIDEBAR_MIN } from '../../hooks/useResizableSidebar';
import { useT } from '../../i18n';

/** The separator between graph and chat; see useResizableSidebar. */
const ResizeHandle = ({ width, isResizing, handlers }) => {
  const t = useT();
  return (
  <div
    className="workspace-separator"
    role="separator"
    tabIndex={0}
    aria-label={t('Chat panel width')}
    aria-controls="workspace-chat"
    aria-orientation="vertical"
    aria-valuemin={SIDEBAR_MIN}
    aria-valuemax={SIDEBAR_MAX}
    aria-valuenow={width}
    {...handlers}
    style={{
      width: '8px',
      cursor: 'col-resize',
      touchAction: 'none',
      flexShrink: 0,
      backgroundColor: isResizing
        ? 'var(--md-sys-color-primary)'
        : 'var(--md-sys-color-surface-container)',
      transition: 'all 0.2s',
      zIndex: 10,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      borderLeft: '1px solid var(--md-sys-color-outline-subtle)',
      borderRight: '1px solid var(--md-sys-color-outline-subtle)',
    }}
    title={t('Drag to resize chat panel')}
  >
    <div
      style={{
        width: '2px',
        height: '32px',
        borderRadius: '999px',
        backgroundColor: isResizing ? '#ffffff' : 'var(--md-sys-color-outline)',
      }}
    />
  </div>
  );
};

export default ResizeHandle;
