import { Brain } from 'lucide-react';
import Disclosure from './Disclosure';
import ToolCall from './ToolCall';
import { useStrings, useT } from '../../i18n';

const durationMs = (execution) => {
  if (!execution.started_at || !execution.completed_at) return 0;
  const ms = new Date(execution.completed_at) - new Date(execution.started_at);
  return Number.isNaN(ms) || ms < 0 ? 0 : ms;
};

const formatTotal = (ms) => {
  if (!ms) return null;
  return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;
};

const TEXT = {
  en: {
    used: (n) => `Used ${n} ${n === 1 ? 'tool' : 'tools'}`,
    running: (name) => `Running ${name}…`,
    thinking: 'Thinking…',
    failed: (n) => `${n} failed`,
  },
  ja: {
    used: (n) => `${n}個のツールを使用`,
    running: (name) => `${name} を実行中…`,
    thinking: '考えています…',
    failed: (n) => `${n}件失敗`,
  },
};

/**
 * A run of consecutive tool calls (and the reasoning between them), folded
 * into one line: "Used 8 tools · 0.3s".
 *
 * A turn routinely makes several calls before it answers; listing each as its
 * own card pushed the answer out of a narrow panel. While the run is still
 * live it stays open and names the call in flight, then folds itself away,
 * leaving the panel as it looks on reload.
 *
 * items: [{ kind: 'tool', execution } | { kind: 'thought', block }]
 */
const ToolActivity = ({ items, live = false }) => {
  const t = useT();
  const text = useStrings(TEXT);
  const tools = items.filter((item) => item.kind === 'tool').map((item) => item.execution);
  const failed = tools.filter((e) => e.status === 'failed').length;
  const inFlight = tools.find((e) => e.status === 'running');
  const thinking = items.some((item) => item.kind === 'thought' && !item.block.complete);
  const running = live || Boolean(inFlight) || thinking;

  let label;
  if (running && inFlight) label = text.running(inFlight.tool_name);
  else if (running && (thinking || !tools.length)) label = text.thinking;
  else if (running) label = text.running(tools.at(-1).tool_name);
  else label = text.used(tools.length);

  const total = formatTotal(tools.reduce((sum, e) => sum + durationMs(e), 0));

  return (
    <Disclosure
      tone="activity"
      label={<span className={running ? 'activity__label is-live' : 'activity__label'}>{label}</span>}
      meta={
        (total || failed > 0) && (
          <>
            {total && <span className="activity__total">{total}</span>}
            {failed > 0 && <span className="activity__failed">{text.failed(failed)}</span>}
          </>
        )
      }
      forceOpen={running}
    >
      <ol className="activity__list">
        {items.map((item, idx) => (
          <li key={idx} className="activity__item">
            {item.kind === 'tool' ? (
              <ToolCall execution={item.execution} />
            ) : (
              <Disclosure
                icon={<Brain size={13} aria-hidden />}
                label={t('Thinking')}
                tone="thought"
                forceOpen={!item.block.complete}
              >
                <pre className="thought__text">{item.block.content}</pre>
              </Disclosure>
            )}
          </li>
        ))}
      </ol>
    </Disclosure>
  );
};

export default ToolActivity;
