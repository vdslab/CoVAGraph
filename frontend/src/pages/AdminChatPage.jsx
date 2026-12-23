import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Download, X } from 'lucide-react';
import {
  adminViewVersionImageUrl,
  exportAdminChat,
  getAdminChat,
  getAdminViewVersionThumbnail,
} from '../services/api';
import { downloadBlob } from '../utils/download';
import { summarizeEvent, traceHighlights } from '../utils/adminTrace';
import { formatCost, formatTokenCount } from '../utils/usageFormat';
import ViewThumbnail from '../components/chat/ViewThumbnail';
import './AdminPage.css';

const when = (iso) => (iso ? new Date(iso).toLocaleString() : '—');
const seconds = (ms) => (ms == null ? '—' : `${(ms / 1000).toFixed(1)} s`);
const json = (value) => JSON.stringify(value, null, 2);

const formatVersion = (version) => {
  if (!version) return '—';
  const { tag, commit, describe } = version;
  if (tag && commit) return `${tag} (${commit})`;
  return tag || commit || describe || '—';
};

const versionLabel = (version) => {
  const parts = [`#${version.number}`, version.source];
  if (version.layout) parts.push(version.layout);
  return parts.join(' · ');
};

const groupVersionsByTurn = (versions, turns) => {
  const byTurn = new Map(turns.map((turn) => [turn.index, []]));
  const replyToTurn = new Map(
    turns
      .filter((turn) => turn.reply_message_id != null)
      .map((turn) => [turn.reply_message_id, turn.index])
  );

  for (const version of versions) {
    if (version.message_id != null && replyToTurn.has(version.message_id)) {
      byTurn.get(replyToTurn.get(version.message_id)).push(version);
      continue;
    }
    if (!version.created_at || turns.length === 0) continue;
    const created = Date.parse(version.created_at);
    let matched = null;
    for (let i = 0; i < turns.length; i += 1) {
      const start = Date.parse(turns[i].sent_at);
      const nextStart = i + 1 < turns.length ? Date.parse(turns[i + 1].sent_at) : Infinity;
      if (!Number.isNaN(start) && created >= start && created < nextStart) {
        matched = turns[i].index;
        break;
      }
    }
    if (matched != null) byTurn.get(matched).push(version);
  }
  return byTurn;
};

const Json = ({ label, value }) => (
  <details className="admin-json">
    <summary>{label}</summary>
    <pre>{json(value)}</pre>
  </details>
);

const AdminViewPreview = ({ chatId, version, onOpen }) => {
  const [thumbnail, setThumbnail] = useState(null);
  const label = `View ${versionLabel(version)}`;

  useEffect(() => {
    if (version.has_image) return undefined;
    let active = true;
    getAdminViewVersionThumbnail(chatId, version.number)
      .then(({ data }) => {
        if (active) setThumbnail(data.thumbnail);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [chatId, version.has_image, version.number]);

  return (
    <button
      type="button"
      className="admin-view-card"
      onClick={() => onOpen(version, thumbnail)}
      aria-label={`Open ${label}`}
    >
      <div className="admin-view-card__media">
        <ViewThumbnail
          thumbnail={thumbnail}
          image={version.has_image ? adminViewVersionImageUrl(chatId, version.number) : null}
          label={label}
        />
      </div>
      <div className="admin-view-card__meta">
        <strong>#{version.number} · {version.source}</strong>
        <span>{version.layout ?? '—'}</span>
        {version.styles?.length > 0 && <span>{version.styles.join(', ')}</span>}
        <span className="admin-muted">{when(version.created_at)}</span>
      </div>
    </button>
  );
};

const ViewLightbox = ({ chatId, item, onClose }) => {
  if (!item) return null;
  const { version, thumbnail } = item;
  const imageUrl = version.has_image ? adminViewVersionImageUrl(chatId, version.number) : null;
  const label = `View ${versionLabel(version)}`;

  return (
    <div className="admin-lightbox" role="dialog" aria-modal="true" aria-label={label} onClick={onClose}>
      <div className="admin-lightbox__panel" onClick={(event) => event.stopPropagation()}>
        <div className="admin-lightbox__head">
          <div>
            <strong>{label}</strong>
            <span className="admin-muted"> · {when(version.created_at)}</span>
          </div>
          <div className="admin-lightbox__actions">
            {imageUrl && (
              <a
                className="btn btn-outline"
                href={imageUrl}
                download={`chat-${chatId}-view-${version.number}.png`}
              >
                <Download size={14} aria-hidden /> Image
              </a>
            )}
            <button type="button" className="btn btn-outline" onClick={onClose} aria-label="Close preview">
              <X size={14} aria-hidden /> Close
            </button>
          </div>
        </div>
        <div className="admin-lightbox__body">
          {imageUrl ? (
            <img src={imageUrl} alt={label} className="admin-lightbox__image" />
          ) : (
            <ViewThumbnail thumbnail={thumbnail} label={label} />
          )}
        </div>
        <p className="admin-muted admin-lightbox__foot">
          Network: {version.network_name ?? `#${version.network_id}`}
          {version.styles?.length > 0 && ` · Styles: ${version.styles.join(', ')}`}
          {version.made_by && ` · Made by: ${version.made_by}`}
        </p>
      </div>
    </div>
  );
};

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

const Turn = ({ chatId, turn, views, onOpenView }) => (
  <section className="admin-card admin-turn" aria-label={`Turn ${turn.index}`}>
    <header className="admin-turn__head">
      <strong>Turn {turn.index}</strong>
      <span>{when(turn.sent_at)}</span>
      <span>
        {seconds(turn.elapsed_ms)}
        {turn.reply_time_is_lower_bound ? ' or more' : ''}
      </span>
      {turn.answer_channel && <span>answer: {turn.answer_channel}</span>}
      {turn.app_version && <span>version: {formatVersion(turn.app_version)}</span>}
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
    {views.length > 0 && (
      <div className="admin-views-row" aria-label={`Visualizations for Turn ${turn.index}`}>
        {views.map((version) => (
          <AdminViewPreview
            key={version.number}
            chatId={chatId}
            version={version}
            onOpen={(v, thumb) => onOpenView({ version: v, thumbnail: thumb })}
          />
        ))}
      </div>
    )}
    <Trace trace={turn.trace} />
  </section>
);

/** One chat's record, turn by turn (ADR 0075). Read only. */
const AdminChatPage = () => {
  const { id } = useParams();
  const [detail, setDetail] = useState(null);
  const [failed, setFailed] = useState(false);
  const [preview, setPreview] = useState(null);

  useEffect(() => {
    setDetail(null);
    setFailed(false);
    setPreview(null);
    getAdminChat(id)
      .then(({ data }) => setDetail(data))
      .catch(() => setFailed(true));
  }, [id]);

  const versions = useMemo(() => detail?.record?.view_versions ?? [], [detail]);
  const versionsByTurn = useMemo(
    () => groupVersionsByTurn(versions, detail?.record?.turns ?? []),
    [versions, detail]
  );

  const download = () => exportAdminChat(id)
    .then(({ data }) => downloadBlob(data, `chat-${id}.json`))
    .catch((error) => console.error('Chat export failed:', error));

  if (failed) return <div className="admin-page"><p role="alert">The chat could not be loaded.</p></div>;
  if (!detail) return <div className="admin-page"><p role="status">Loading…</p></div>;

  const { chat, record } = detail;
  const appVersions = record.app_versions ?? [];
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
        <dt>Version</dt>
        <dd>{appVersions.length > 0 ? appVersions.map(formatVersion).join(', ') : '—'}</dd>
        <dt>Network</dt><dd>{record.network?.root_name ?? '—'}</dd>
        <dt>Created</dt><dd>{when(record.created_at)}</dd>
        <dt>Turns</dt><dd>{record.turns.length}</dd>
      </dl>

      {versions.length > 0 && (
        <section className="admin-card" aria-label="Visualizations">
          <h3>Visualizations ({versions.length})</h3>
          <div className="admin-views-grid">
            {versions.map((version) => (
              <AdminViewPreview
                key={version.number}
                chatId={chat.id}
                version={version}
                onOpen={(v, thumb) => setPreview({ version: v, thumbnail: thumb })}
              />
            ))}
          </div>
        </section>
      )}

      {record.turns.map((turn) => (
        <Turn
          key={turn.message_id}
          chatId={chat.id}
          turn={turn}
          views={versionsByTurn.get(turn.index) ?? []}
          onOpenView={setPreview}
        />
      ))}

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

      <ViewLightbox chatId={chat.id} item={preview} onClose={() => setPreview(null)} />
    </div>
  );
};

export default AdminChatPage;
