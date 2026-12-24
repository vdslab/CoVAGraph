import { useId, useState } from 'react';
import { Check, X, Loader2, Brain, SkipForward, ChevronDown } from 'lucide-react';
import { parseMessageContent } from '../../utils/parseMessageContent';
import Disclosure from './Disclosure';
import InputRequest from './InputRequest';
import InputRequestText from './InputRequestText';
import ParameterTuning from './ParameterTuning';
import TuningText from './TuningText';
import { useChatStore } from '../../stores/chatStore';
import useToolDescriptions from '../../hooks/useToolDescriptions';
import { useT } from '../../i18n';

const formatDuration = (startedAt, completedAt) => {
  if (!startedAt || !completedAt) return null;
  const ms = new Date(completedAt) - new Date(startedAt);
  if (Number.isNaN(ms) || ms < 0) return null;
  return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;
};

const formatArgs = (args) => {
  if (args == null) return null;
  if (typeof args === 'string') return args;
  try {
    return JSON.stringify(args, null, 2);
  } catch {
    return String(args);
  }
};

// `analysis_detect_communities` does not fit one line of a narrow panel, and an
// underscore is not a break opportunity, so the browser splits it mid-word.
// Marking each underscore as one keeps the name whole and readable.
const breakable = (name) => (name || '').replace(/_/g, '_​');

// Older OpenAI-compatible responses stored the complete textual protocol in
// ToolExecution.thought, including the literal <thought> wrapper. Newer/native
// providers store only its body. Accept both shapes so existing chats render
// the same as new ones.
const thoughtBody = (thought) => {
  if (!thought) return '';
  const blocks = parseMessageContent(String(thought));
  const taggedThoughts = blocks
    .filter((block) => block.type === 'thought')
    .map((block) => block.content)
    .filter(Boolean);
  return taggedThoughts.length ? taggedThoughts.join('\n\n') : String(thought).trim();
};

const STATUS_ICON = {
  failed: <X size={12} aria-hidden />,
  running: <Loader2 size={12} className="spin" aria-hidden />,
  deferred: <SkipForward size={12} aria-hidden />,
  completed: <Check size={12} aria-hidden />,
};

/**
 * One MCP tool call: what ran, whether it worked, and — on demand — with what.
 *
 * Deliberately a single line until opened. A turn routinely makes four or five
 * calls, and in a panel this narrow an always-expanded argument dump pushes the
 * agent's actual answer off the screen.
 */
const ToolCall = ({ execution }) => {
  const t = useT();
  const [showArgs, setShowArgs] = useState(false);
  const [showSummary, setShowSummary] = useState(false);
  const summaryId = useId();
  const summary = useToolDescriptions()[execution.tool_name];
  // ADR 0069: the same question or panel, written out as text instead of controls.
  const asText = useChatStore((state) => state.chatPresentation) === 'text';

  const status = execution.status || 'completed';
  const duration = formatDuration(execution.started_at, execution.completed_at);
  const args = formatArgs(execution.arguments);
  const thought = thoughtBody(execution.thought);

  if (execution.tool_name === 'ask_user' && execution.result?.input_request) {
    return asText
      ? <InputRequestText request={execution.result.input_request} />
      : <InputRequest request={execution.result.input_request} />;
  }
  if (execution.tool_name === 'offer_parameter_tuning' && execution.result?.parameter_tuning) {
    return asText
      ? <TuningText tuning={execution.result.parameter_tuning} />
      : <ParameterTuning tuning={execution.result.parameter_tuning} />;
  }
  const changes = execution.tool_name === 'apply_parameter_tuning' ? execution.result?.changes : null;

  return (
    <div className={`toolcall toolcall--${status}`}>
      <div className="toolcall__head">
        <span className={`toolcall__status toolcall__status--${status}`}>
          {STATUS_ICON[status] || STATUS_ICON.completed}
        </span>
        {summary ? (
          <span
            className="toolcall__name toolcall__name--described"
            // Keyboard users reach the summary the same way as a hover.
            tabIndex={0}
            aria-describedby={showSummary ? summaryId : undefined}
            onMouseEnter={() => setShowSummary(true)}
            onMouseLeave={() => setShowSummary(false)}
            onFocus={() => setShowSummary(true)}
            onBlur={() => setShowSummary(false)}
          >
            {breakable(execution.tool_name)}
          </span>
        ) : (
          <span className="toolcall__name" title={execution.tool_name}>
            {breakable(execution.tool_name)}
          </span>
        )}
        {duration && <span className="toolcall__duration">{duration}</span>}
        {args && (
          <button
            type="button"
            className={`toolcall__toggle ${showArgs ? 'is-open' : ''}`}
            onClick={() => setShowArgs((open) => !open)}
            aria-expanded={showArgs}
            aria-label={t(showArgs ? 'Hide arguments' : 'Show arguments')}
            title={t('Arguments')}
          >
            <ChevronDown size={13} aria-hidden />
          </button>
        )}
        {summary && showSummary && (
          <div id={summaryId} className="toolcall__summary" role="tooltip">
            {summary}
          </div>
        )}
      </div>

      {thought && (
        <div className="toolcall__thought">
          <Disclosure
            icon={<Brain size={13} aria-hidden />}
            label={t('Thinking')}
            tone="thought"
          >
            <pre className="thought__text">{thought}</pre>
          </Disclosure>
        </div>
      )}

      {execution.error && <p className="toolcall__error">{execution.error}</p>}
      {changes?.length > 0 && (
        <ul className="toolcall__changes">
          {changes.map((change) => (
            <li key={change.param}>
              <code>{change.param.split('.').pop()}</code>{' '}
              {JSON.stringify(change.before ?? 'auto')} → {JSON.stringify(change.after ?? 'auto')}
            </li>
          ))}
        </ul>
      )}
      {status === 'deferred' && execution.result?.reason && (
        <p className="toolcall__note">{execution.result.reason}</p>
      )}

      {args && showArgs && <pre className="toolcall__args">{args}</pre>}
    </div>
  );
};

export default ToolCall;
