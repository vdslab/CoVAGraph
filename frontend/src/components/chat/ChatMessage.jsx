import { useMemo } from 'react';
import { Brain, ListChecks, Clock, AlertCircle, AlertTriangle, RotateCw } from 'lucide-react';
import { parseMessageContent } from '../../utils/parseMessageContent';
import Disclosure from './Disclosure';
import ToolCall from './ToolCall';
import ToolActivity from './ToolActivity';
import Markdown from './Markdown';
import ViewRestore from './ViewRestore';
import { interactionForExecution, interactionKey } from '../../utils/chatInteraction';
import { useStrings, useT } from '../../i18n';

/**
 * Tool calls this message made but did not place inline.
 *
 * Markers are emitted as the turn streams; a message reloaded from the database
 * has the executions but the markers too, so this only fires for the legacy
 * `meta_data` shape and for turns whose markers were lost.
 */
const legacyExecutions = (metaData) => {
  if (!metaData) return [];
  const steps = Array.isArray(metaData) ? metaData : metaData.steps || [];
  return steps.flatMap((step) =>
    (step.tool_calls || []).map((call) => ({
      tool_name: call.name,
      status: call.status,
      arguments: call.args,
    })),
  );
};

const ThoughtBlock = ({ block }) => {
  const t = useT();
  return (
  <Disclosure
    icon={<Brain size={13} aria-hidden />}
    label={t('Thinking')}
    tone="thought"
    forceOpen={!block.complete}
  >
    <pre className="thought__text">{block.content}</pre>
  </Disclosure>
  );
};

const StepsBlock = ({ block }) => {
  const t = useT();
  return (
  <Disclosure
    icon={<ListChecks size={13} aria-hidden />}
    label={t('Steps')}
    meta={`${block.steps.length}`}
    tone="steps"
  >
    <ol className="steps__list">
      {block.steps.map((step, idx) => (
        <li key={idx}>{step}</li>
      ))}
    </ol>
  </Disclosure>
  );
};

// A failed turn: what happened up front, the raw error folded away.
const ErrorBlock = ({ block }) => {
  const t = useT();
  return (
  <div className="msg-error" role="alert">
    <div className="msg-error__title">
      <AlertTriangle size={14} aria-hidden />
      <span>{block.title}</span>
    </div>
    {block.summary && (
      <div className="msg-error__summary">
        <Markdown>{block.summary}</Markdown>
      </div>
    )}
    {block.detail && (
      <Disclosure label={t('Details')} tone="section">
        <pre className="thought__text">{block.detail}</pre>
      </Disclosure>
    )}
  </div>
  );
};

const isRetriedAskUserFailure = (execution, allExecutions, currentIndex) => {
  if (execution.tool_name !== 'ask_user' || execution.status !== 'failed') {
    return false;
  }
  return allExecutions.some(
    (e, idx) =>
      idx > currentIndex &&
      e.tool_name === 'ask_user' &&
      e.result?.input_request,
  );
};

// Tool calls that render as a UI the user answers, not as a log line.
const isInteractive = (execution) =>
  (execution.tool_name === 'ask_user' && Boolean(execution.result?.input_request))
  || (execution.tool_name === 'offer_parameter_tuning' && Boolean(execution.result?.parameter_tuning));

const HELD_TEXT = {
  en: {
    held: 'Held: a question or panel arrived before this was sent',
    asRequest: 'Send as new request',
    asAnswer: 'Send as answer',
    discard: 'Discard',
  },
  ja: {
    held: '保留中：送信前に質問・調整パネルが届きました',
    asRequest: '新しい依頼として送る',
    asAnswer: '回答として送る',
    discard: '取り消す',
  },
};

const ChatMessage = ({
  message,
  onRetry,
  onRelease,
  onDiscard,
  canAnswer = false,
  activeInteractionKey = null,
  viewVersion = null,
  railKey = undefined,
  streaming = false,
}) => {
  const t = useT();
  const heldText = useStrings(HELD_TEXT);
  const blocks = useMemo(
    () => parseMessageContent(message.content),
    [message.content],
  );

  const executions = message.tool_executions || [];
  const inlineToolIndexes = new Set(
    blocks.filter((b) => b.type === 'tool').map((b) => b.index),
  );
  const isActive = (e) => Boolean(activeInteractionKey)
    && interactionKey(interactionForExecution(e)) === activeInteractionKey;
  const unplaced = executions.filter(
    (e, idx) => !inlineToolIndexes.has(idx) && !isRetriedAskUserFailure(e, executions, idx),
  );
  // An unplaced active UI must not end up folded away under "Actions".
  const activeOrphan = unplaced.find(isActive);
  const orphanExecutions = [
    ...unplaced.filter((e) => !isActive(e)),
    ...(executions.length ? [] : legacyExecutions(message.meta_data)),
  ];

  if (message.role === 'user') {
    return (
      <div className={`msg msg--user msg--${message.status || 'sent'}`} data-rail-key={railKey}>
        <div className="bubble bubble--user">{message.content}</div>
        <div className="msg__footnote">
          {message.status === 'queued' && (
            <span className="msg__state">
              <Clock size={11} aria-hidden /> {t('Queued')}
            </span>
          )}
          {message.status === 'held' && (
            <>
              <span className="msg__state msg__state--held">
                <Clock size={11} aria-hidden /> {heldText.held}
              </span>
              <button type="button" className="msg__retry"
                onClick={() => onRelease?.(message, { asAnswer: false })}>
                {heldText.asRequest}
              </button>
              {canAnswer && (
                <button type="button" className="msg__retry"
                  onClick={() => onRelease?.(message, { asAnswer: true })}>
                  {heldText.asAnswer}
                </button>
              )}
              <button type="button" className="msg__retry"
                onClick={() => onDiscard?.(message)}>
                {heldText.discard}
              </button>
            </>
          )}
          {message.status === 'sending' && (
            <span className="msg__state">{t('Sending…')}</span>
          )}
          {message.status === 'failed' && (
            <>
              <span className="msg__state msg__state--error">
                <AlertCircle size={11} aria-hidden /> {t('Not sent')}
              </span>
              <button
                type="button"
                className="msg__retry"
                onClick={() => onRetry?.(message)}
              >
                <RotateCw size={11} aria-hidden /> {t('Retry')}
              </button>
            </>
          )}
        </div>
      </div>
    );
  }

  // Fold each run of plain tool calls (and the reasoning between them) into
  // one ToolActivity. What the user must act on — a question, a tuning panel,
  // the interaction the latest reply waits on — stays in the flow.
  const segments = [];
  blocks.forEach((block, idx) => {
    let item = null;
    if (block.type === 'thought') {
      item = { kind: 'thought', block };
    } else if (block.type === 'tool') {
      // A marker whose record has not arrived yet. Rare now that early
      // results are buffered (see chatStore.pendingToolExecutions), but
      // the marker must still render as *something* placed correctly.
      const execution = executions[block.index] || { tool_name: t('Tool call'), status: 'running' };
      if (isRetriedAskUserFailure(execution, executions, block.index)) return;
      if (isActive(execution)) {
        segments.push({ type: 'active', execution, idx });
        return;
      }
      if (isInteractive(execution)) {
        segments.push({ type: 'interactive', execution, idx });
        return;
      }
      item = { kind: 'tool', execution };
    }
    const last = segments.at(-1);
    if (item) {
      if (last?.type === 'activity') last.items.push(item);
      else segments.push({ type: 'activity', items: [item], idx });
    } else {
      segments.push({ type: 'block', block, idx });
    }
  });
  const lastSegment = segments.at(-1);

  const renderBlock = (block, idx) => {
    switch (block.type) {
      case 'steps':
        return <StepsBlock key={idx} block={block} />;
      case 'error':
        return <ErrorBlock key={idx} block={block} />;
      case 'collapsible':
        return (
          <Disclosure key={idx} label={block.title} tone="section" defaultOpen={block.open}>
            <Markdown>{block.content}</Markdown>
          </Disclosure>
        );
      default:
        return (
          <div key={idx} className="bubble bubble--assistant">
            <Markdown>{block.content}</Markdown>
          </div>
        );
    }
  };

  return (
    <div className="msg msg--assistant" data-rail-key={railKey}>
      {segments.map((segment) => {
        switch (segment.type) {
          case 'activity':
            // Reasoning alone, with no tool call, reads as before.
            if (!segment.items.some((item) => item.kind === 'tool')) {
              return segment.items.map((item, n) => (
                <ThoughtBlock key={`${segment.idx}-${n}`} block={item.block} />
              ));
            }
            return (
              <ToolActivity
                key={segment.idx}
                items={segment.items}
                live={streaming && segment === lastSegment}
              />
            );
          case 'active':
            // The UI the latest reply is waiting on stays in the flow, marked
            // so the panel can bring it into view (ADR 0061).
            return (
              <div key={segment.idx} className="msg__active-interaction" data-active-interaction>
                <ToolCall execution={segment.execution} />
              </div>
            );
          case 'interactive':
            return <ToolCall key={segment.idx} execution={segment.execution} />;
          default:
            return renderBlock(segment.block, segment.idx);
        }
      })}

      {orphanExecutions.length > 0 && (
        <ToolActivity
          items={orphanExecutions.map((execution) => ({ kind: 'tool', execution }))}
        />
      )}

      {activeOrphan && (
        <div className="msg__active-interaction" data-active-interaction>
          <ToolCall execution={activeOrphan} />
        </div>
      )}

      {viewVersion && <ViewRestore version={viewVersion} />}
    </div>
  );
};

export default ChatMessage;
