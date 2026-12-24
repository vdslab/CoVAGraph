import { useEffect, useRef, useState } from 'react';
import { Download, Image as ImageIcon, Menu, Tag } from 'lucide-react';
import { useNetworkStore } from '../../stores/networkStore';
import { useChatStore } from '../../stores/chatStore';
import { IMAGE_FORMATS, captureGraph, downloadBlob, extensionOf } from '../../utils/graphImage';
import { useT } from '../../i18n';

const PILL = {
  padding: '6px 12px',
  fontSize: '0.8125rem',
  borderRadius: 'var(--md-sys-shape-full)',
  gap: '6px',
};

// Local time, as the user reads their clock: 20261213-153149.
const stamp = (now = new Date()) => {
  const two = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}${two(now.getMonth() + 1)}${two(now.getDate())}-`
    + `${two(now.getHours())}${two(now.getMinutes())}${two(now.getSeconds())}`;
};

/** Download the whole drawing as PNG or WebP (ADR 0064). */
const ImageDownload = ({ chatId }) => {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const close = (event) => {
      if (!ref.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);

  const save = async (format) => {
    setOpen(false);
    setBusy(true);
    try {
      const blob = await captureGraph({ format, legend: useNetworkStore.getState().legend });
      if (blob) downloadBlob(blob, `network-chat${chatId ?? ''}-${stamp()}.${extensionOf(blob)}`);
    } catch (error) {
      console.error('Image export failed:', error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={busy}
        className="btn btn-ghost"
        title={t('Download the drawing as an image')}
        aria-haspopup="menu"
        aria-expanded={open}
        style={{ ...PILL, color: 'var(--md-sys-color-on-surface-variant)', border: 'none' }}
      >
        <ImageIcon size={14} />
        <span>{busy ? t('Saving…') : t('Image')}</span>
      </button>
      {open && (
        <div
          role="menu"
          style={{
            position: 'absolute',
            top: 'calc(100% + 6px)',
            left: 0,
            display: 'flex',
            flexDirection: 'column',
            minWidth: 120,
            padding: 4,
            backgroundColor: 'var(--md-sys-color-surface)',
            border: '1px solid var(--md-sys-color-outline-subtle)',
            borderRadius: 10,
            boxShadow: 'var(--md-sys-elevation-2)',
          }}
        >
          {Object.entries(IMAGE_FORMATS).map(([format, { label }]) => (
            <button
              key={format}
              type="button"
              role="menuitem"
              onClick={() => save(format)}
              className="btn btn-ghost"
              style={{ ...PILL, justifyContent: 'flex-start', border: 'none' }}
            >
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

/**
 * The floating bar over the graph: open the chat list, toggle labels,
 * download the displayed network and save the drawing as an image.
 */
const GraphToolbar = ({ chatId, hasNetwork, showChatListButton, onOpenChatList, showLabels, onToggleLabels }) => {
  const t = useT();
  const exportNetworkAsGraphML = useChatStore((state) => state.exportNetworkAsGraphML);
  const [isExporting, setIsExporting] = useState(false);

  const handleExport = async () => {
    setIsExporting(true);
    try {
      await exportNetworkAsGraphML(chatId);
    } catch (error) {
      // The api-error event has already shown the reason.
      console.error('GraphML export failed:', error);
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <div
      style={{
        position: 'absolute',
        top: 14,
        left: 14,
        maxWidth: 'calc(100% - 28px)',
        zIndex: 10,
        display: 'flex',
        flexWrap: 'wrap',
        whiteSpace: 'nowrap',
        alignItems: 'center',
        gap: '6px',
        padding: '4px 6px',
        backgroundColor: 'rgba(255, 255, 255, 0.92)',
        backdropFilter: 'blur(16px)',
        borderRadius: 22,
        border: '1px solid var(--md-sys-color-outline-subtle)',
        boxShadow: 'var(--md-sys-elevation-2)',
      }}
    >
      {showChatListButton && (
        <button
          onClick={onOpenChatList}
          className="btn btn-ghost"
          style={{ ...PILL, color: 'var(--md-sys-color-on-surface)' }}
        >
          <Menu size={15} />
          <span>{t('Chats')}</span>
        </button>
      )}

      {hasNetwork && (
        <button
          type="button"
          onClick={onToggleLabels}
          className={showLabels ? 'btn btn-secondary' : 'btn btn-ghost'}
          style={{
            ...PILL,
            backgroundColor: showLabels
              ? 'var(--md-sys-color-primary-container)'
              : 'transparent',
            color: showLabels
              ? 'var(--md-sys-color-on-primary-container)'
              : 'var(--md-sys-color-on-surface-variant)',
            border: 'none',
          }}
        >
          <Tag size={14} />
          <span>{t('Labels')}</span>
        </button>
      )}

      {hasNetwork && (
        <button
          type="button"
          onClick={handleExport}
          disabled={isExporting}
          className="btn btn-ghost"
          title={t('Download the displayed network as GraphML')}
          style={{ ...PILL, color: 'var(--md-sys-color-on-surface-variant)', border: 'none' }}
        >
          <Download size={14} />
          <span>{isExporting ? t('Exporting…') : t('Export')}</span>
        </button>
      )}

      {hasNetwork && <ImageDownload chatId={chatId} />}
    </div>
  );
};

export default GraphToolbar;
