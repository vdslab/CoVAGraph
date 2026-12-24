import { useRef, useEffect } from 'react';
import clsx from 'clsx';
import { ArrowUp, Paperclip, X } from 'lucide-react';
import { useT } from '../../i18n';

const MAX_HEIGHT = 160;

const placeholderFor = ({ importing, busy, answering }) => {
  if (importing) return 'Loading… you can send once it finishes.';
  if (busy) return 'Add another message…';
  if (answering) return 'Answer the question…';
  return 'Ask about this network…';
};

/**
 * The message box.
 *
 * It stays enabled while a turn is running. The backend accepts a message and
 * answers 202 immediately, and a chat is a queue rather than a lock, so making
 * the user wait for the previous answer before they may even type was a
 * restriction the system never needed. Anything sent mid-turn is held by the
 * store and dispatched when the turn ends — see `chatStore.sendMessage` —
 * unless that turn ended with a question, which holds it (ADR 0039).
 *
 * `importing` is the exception: a message sent before the network arrives would
 * be answered about an empty one. Typing still works; only sending waits.
 */
const Composer = ({
  value,
  onChange,
  onSubmit,
  onAttach,
  contextNode,
  onCancelContext,
  queuedCount,
  busy,
  answering = false,
  importing = false,
}) => {
  const t = useT();
  const textareaRef = useRef(null);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  }, [value]);

  const handleKeyDown = (event) => {
    if (event.key !== 'Enter' || event.shiftKey) return;
    if (event.nativeEvent.isComposing) return;
    event.preventDefault();
    onSubmit(event);
  };

  return (
    <form className="composer" onSubmit={onSubmit}>
      {contextNode && (
        <div className="composer__context">
          <span className="composer__context-label">
            {t('Node')} <strong>{contextNode.label}</strong>
          </span>
          <button
            type="button"
            onClick={onCancelContext}
            className="composer__context-clear"
            title={t('Remove context')}
          >
            <X size={13} aria-hidden />
          </button>
        </div>
      )}

      {queuedCount > 0 && (
        <div className="composer__queued">
          {t(queuedCount > 1
            ? '{count} messages waiting for the current turn to finish'
            : '{count} message waiting for the current turn to finish', { count: queuedCount })}
        </div>
      )}

      <div className={clsx('composer__row', onAttach && 'composer__row--has-attach')}>
        {onAttach && (
          <button
            type="button"
            className="composer__icon-btn"
            onClick={onAttach}
            title={t('Upload GraphML')}
          >
            <Paperclip size={16} aria-hidden />
          </button>
        )}
        <textarea
          ref={textareaRef}
          className="composer__input"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={t(placeholderFor({ importing, busy, answering }))}
          rows={1}
        />
        <button
          type="submit"
          className="composer__send"
          disabled={importing || !value.trim()}
          title={t('Send')}
        >
          <ArrowUp size={16} aria-hidden />
        </button>
      </div>
    </form>
  );
};

export default Composer;
