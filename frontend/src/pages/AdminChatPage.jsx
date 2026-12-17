import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Download } from 'lucide-react';
import { exportAdminChat, getAdminChat } from '../services/api';
import { downloadBlob } from '../utils/download';
import { summarizeEvent, traceHighlights } from '../utils/adminTrace';
import { formatCost, formatTokenCount } from '../utils/usageFormat';
import './AdminPage.css';

const when = (iso) => (iso ? new Date(iso).toLocaleString() : '—');
const seconds = (ms) => (ms == null ? '—' : `${(ms / 1000).toFixed(1)} s`);
const json = (value) => JSON.stringify(value, null, 2);

const Json = ({ label, value }) => (
  <details className="admin-json">
    <summary>{label}</summary>
    <pre>{json(value)}</pre>
  </details>
);

const Tools = ({ tools }) => (
  <table className="admin-table admin-table--compact">
    <thead>
      <tr>
        <th scope="col">Tool</th>
        <th scope="col">Status</th>
        <th scope="col" className="num">Time</th>
        <th scope="col">Arguments and result</th>
      </tr>
    </thead>
    <tbody>
      {tools.map((tool, index) => (
        <tr key={index} data-status={tool.status}>
          <td><code>{tool.name}</code></td>
          <td>{tool.status}{tool.error ? `: ${tool.error}` : ''}</td>
          <td className="num">{seconds(tool.duration_ms)}</td>
          <td>
            <Json label="arguments" value={tool.arguments} />
            <Json label="result (as the model saw it)" value={tool.result} />
          </td>
        </tr>
      ))}
    </tbody>
  </table>
);

const Trace = ({ trace }) => {
  if (!trace) return <p className="admin-muted">No trace: this turn predates the record.</p>;
  const highlights = traceHighlights(trace.events);
  return (
    <details className="admin-trace">
      <summary>
        Trace · {trace.status} · {highlights.rounds ?? '?'} rounds
        {' · '}skills suggested: {highlights.skillsSuggested.join(', ') || '—'}
        {' · '}loaded: {highlights.skillsLoaded.join(', ') || '—'}
        {highlights.refused > 0 && ` · ${highlights.refused} refused`}
      </summary>
      <ol className="admin-events">
        {trace.events.map((event) => (
          <li key={event.seq} data-event={event.event}>
            <details>
              <summary>
                <span className="admin-events__time">{seconds(event.elapsed_ms)}</span>
                <span className="admin-events__kind">{event.event}</span>
                <span>{summarizeEvent(event)}</span>
              </summary>
              <pre>{json(event)}</pre>
            </details>
          </li>
        ))}
      </ol>
    </details>
  );
};

const Turn = ({ turn }) => (
  <section className="admin-card admin-turn" aria-label={`Turn ${turn.index}`}>
    <header className="admin-turn__head">
      <strong>Turn {turn.index}</strong>
      <span>{when(turn.sent_at)}</span>
      <span>
        {seconds(turn.elapsed_ms)}
        {turn.reply_time_is_lower_bound ? ' or more' : ''}
      </span>
      {turn.answer_channel && <span>answer: {turn.answer_channel}</span>}
      {turn.usage && (
        <span>
          {turn.usage.model} · {formatTokenCount(turn.usage.input_tokens)} in
          {' / '}{formatTokenCount(turn.usage.output_tokens)} out
          {' · '}{formatCost(turn.usage.estimated_cost_usd)}
        </span>
      )}
    </header>
    <div className="admin-message admin-message--user">{turn.user_message}</div>
    {turn.tools.length > 0 && <Tools tools={turn.tools} />}
    <div className="admin-message admin-message--reply">
      {turn.reply ?? <span className="admin-muted">No reply was stored.</span>}
    </div>
    <Trace trace={turn.trace} />
  </section>
);

/** One chat's record, turn by turn (ADR 0075). Read only. */
const AdminChatPage = () => {
  const { id } = useParams();
  const [detail, setDetail] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setDetail(null);
    setFailed(false);
    getAdminChat(id)
      .then(({ data }) => setDetail(data))
      .catch(() => setFailed(true));
  }, [id]);

  const download = () => exportAdminChat(id)
    .then(({ data }) => downloadBlob(data, `chat-${id}.json`))
    .catch((error) => console.error('Chat export failed:', error));

  if (failed) return <div className="admin-page"><p role="alert">The chat could not be loaded.</p></div>;
  if (!detail) return <div className="admin-page"><p role="status">Loading…</p></div>;

  const { chat, record } = detail;
  return (
    <div className="admin-page">
      <Link to="/admin" className="admin-back">← All chats</Link>
      <div className="admin-page__head">
        <h2>{chat.name} <span className="admin-muted">#{chat.id}</span></h2>
        <button type="button" className="btn btn-outline" onClick={download}>
          <Download size={14} aria-hidden /> JSON
        </button>
      </div>
      <dl className="admin-facts">
        <dt>User</dt><dd>{chat.username}</dd>
        <dt>Mode</dt><dd>{record.presentation_mode}</dd>
        <dt>Network</dt><dd>{record.network?.root_name ?? '—'}</dd>
        <dt>Created</dt><dd>{when(record.created_at)}</dd>
        <dt>Turns</dt><dd>{record.turns.length}</dd>
      </dl>

      {record.turns.map((turn) => <Turn key={turn.message_id} turn={turn} />)}

      {record.turns_without_reply.length > 0 && (
        <section className="admin-card">
          <h3>Turns without a reply</h3>
          {record.turns_without_reply.map((trace) => <Trace key={trace.turn_id} trace={trace} />)}
        </section>
      )}

      <section className="admin-card">
        <h3>Questions, adjustable fields and system prompts</h3>
        <Json label={`questions (${record.questions.length})`} value={record.questions} />
        <Json label={`adjustable fields (${record.tunings.length})`} value={record.tunings} />
        <Json label={`changes (${record.tuning_changes.length})`} value={record.tuning_changes} />
        {Object.entries(record.system_prompts).map(([key, text]) => (
          <details key={key} className="admin-json">
            <summary>system prompt {key.slice(0, 12)}</summary>
            <pre>{text}</pre>
          </details>
        ))}
      </section>
    </div>
  );
};

export default AdminChatPage;
