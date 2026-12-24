import { useRef, useState } from 'react';
import { Hourglass, SlidersHorizontal } from 'lucide-react';
import { getApiErrorMessage, getParameterTuning } from '../../services/api';
import { useChatStore } from '../../stores/chatStore';
import { applyTuning } from '../../stores/tuningActions';
import { useViewVersionStore } from '../../stores/viewVersionStore';
import { useLiveInteraction } from '../../hooks/useLiveInteraction';
import { formatValue, sameValues, snap } from '../../utils/parameterTuning';
import { TUNING_STRINGS } from './tuningStrings';
import TuningField from './TuningField';
import { translateMessage, useStrings } from '../../i18n';

const FILTER_TOOL = 'visualization_set_filter';

const TuningHeader = ({ tuning }) => (
  <header className="parameter-tuning__header">
    <SlidersHorizontal size={14} aria-hidden className="parameter-tuning__icon" />
    <h4 className="parameter-tuning__title">{tuning.question}</h4>
    <span className="parameter-tuning__pipeline">
      {(tuning.steps ?? []).map((step) => step.tool).join(' → ')}
    </span>
  </header>
);

const TuningHistory = ({ history, text }) => (
  <details className="parameter-tuning__history">
    <summary>{text.history(history.length)}</summary>
    <ol>
      {history.map((entry) => (
        <li key={entry.at}>
          <span className="parameter-tuning__source">{text[entry.source] ?? entry.source}</span>
          {entry.changes.map((change) => (
            <code key={change.param}>
              {change.param.split('.').pop()} {formatValue(change.before)} → {formatValue(change.after)}
            </code>
          ))}
        </li>
      ))}
    </ol>
  </details>
);

/**
 * A tuning panel attached to a result (ADR 0016, 0056).
 *
 * Words in the chat stay the main way to tune; this panel re-runs the pipeline
 * directly and follows changes the agent made, because both update one server
 * state that is re-fetched whenever the conversation moves.
 */
export default function ParameterTuning({ tuning }) {
  const chatId = useChatStore((state) => state.chatId);
  const isLoading = useChatStore((state) => state.isLoading);
  const toolWaiting = useChatStore((state) => state.toolWaiting);
  const setToolWaiting = useChatStore((state) => state.setToolWaiting);
  const sendMessage = useChatStore((state) => state.sendMessage);
  const restoredCount = useViewVersionStore((state) => state.restoredCount);
  const [current, setCurrent] = useState(tuning);
  // The values being edited; they start at the suggestion, never applied.
  const [draft, setDraft] = useState(() => ({ ...tuning.values, ...tuning.suggested_values }));
  const [busy, setBusy] = useState(null);
  // The applied values the draft last followed.
  const knownValues = useRef(tuning.values);
  const text = useStrings(TUNING_STRINGS);

  const follow = (latest) => {
    setCurrent(latest);
    // Someone else (the agent, another tab) applied new values: follow them.
    if (!sameValues(knownValues.current, latest.values)) setDraft({ ...latest.values });
    knownValues.current = latest.values;
  };
  const { verified, error, setError } = useLiveInteraction(
    () => getParameterTuning(tuning.chat_id, tuning.id), follow, `${tuning.chat_id}:${tuning.id}:${restoredCount}`,
  );

  const fields = current.fields ?? [];
  const values = current.values ?? {};
  const isDirty = (field) => draft[field.id] !== values[field.id];
  const dirtyCount = fields.filter(isDirty).length;
  const disabled = !verified || current.status !== 'active' || isLoading || Boolean(busy)
    || String(chatId) !== String(tuning.chat_id);

  const apply = async (next) => {
    const changed = Object.fromEntries(
      Object.entries(next).filter(([id, value]) => value !== values[id] && value !== ''),
    );
    if (!Object.keys(changed).length) return;
    setBusy('apply');
    setError('');
    try {
      const data = await applyTuning(tuning, changed);
      knownValues.current = data.tuning.values;
      setCurrent(data.tuning);
      setDraft({ ...data.tuning.values });
    } catch (failure) {
      setError(getApiErrorMessage(failure));
    } finally {
      setToolWaiting(false);
      setBusy(null);
    }
  };

  const confirm = async (message = text.confirm) => {
    setBusy('confirm');
    setError('');
    const accepted = await sendMessage(message, { parameter_tuning_id: tuning.id });
    if (accepted) setCurrent((old) => ({ ...old, status: 'confirmed' }));
    setBusy(null);
  };
  // ADR 0055: a filter panel can turn what it shows into a network of its own.
  const filters = (current.steps ?? []).some((step) => step.tool === FILTER_TOOL);

  const update = (field, raw) => setDraft((old) => ({
    ...old, [field.id]: field.kind === 'select' ? raw : snap(raw, field),
  }));

  const errorLine = error && <p role="alert" className="parameter-tuning__error">{error}</p>;

  if (current.status !== 'active') {
    return (
      <section className="parameter-tuning parameter-tuning--closed" aria-label={current.question}
        data-interaction-open="false">
        <TuningHeader tuning={current} />
        <p className="parameter-tuning__closed">
          <span className="parameter-tuning__closed-badge">{text[current.status] ?? text.expired}</span>
          {fields.map((field) => (
            <code key={field.id} className="parameter-tuning__closed-value">
              {field.argument} = {formatValue(values[field.id], field)}
            </code>
          ))}
        </p>
        {errorLine}
      </section>
    );
  }

  const history = current.history ?? [];
  const suggested = current.suggested_values ?? {};
  const canSuggest = fields.some((field) => suggested[field.id] !== draft[field.id]);
  const canReset = !sameValues(values, current.initial_values);

  return (
    <section className="parameter-tuning" aria-label={current.question} data-interaction-open="true">
      <TuningHeader tuning={current} />
      <fieldset className="parameter-tuning__fields" disabled={disabled}>
        {fields.map((field) => (
          <TuningField
            key={field.id}
            id={`tuning-${tuning.id}-${field.id}`}
            field={field}
            value={draft[field.id]}
            current={values[field.id]}
            suggested={suggested[field.id]}
            dirty={isDirty(field)}
            text={text}
            onChange={(raw) => update(field, raw)}
          />
        ))}

        <div className="parameter-tuning__actions">
          <button type="button" className="parameter-tuning__btn"
            disabled={!canSuggest} onClick={() => setDraft((old) => ({ ...old, ...suggested }))}>
            {text.suggest}
          </button>
          <button type="button" className="parameter-tuning__btn"
            disabled={!canReset} onClick={() => apply(current.initial_values)}>
            {text.reset}
          </button>
          <button type="button" className="parameter-tuning__btn parameter-tuning__btn--primary"
            disabled={!dirtyCount} onClick={() => apply(draft)}>
            {busy === 'apply' ? text.applying : text.apply}
          </button>
          <button type="button" className="parameter-tuning__btn parameter-tuning__btn--tonal"
            disabled={dirtyCount > 0} title={dirtyCount ? text.confirmHint : undefined}
            onClick={() => confirm()}>
            {text.confirm}
          </button>
          {filters && (
            <button type="button" className="parameter-tuning__btn parameter-tuning__btn--tonal"
              disabled={dirtyCount > 0} title={dirtyCount ? text.confirmHint : text.extractHint}
              onClick={() => confirm(text.extractRequest)}>
              {text.extract}
            </button>
          )}
        </div>
      </fieldset>

      {busy === 'apply' && toolWaiting && (
        <p role="status" className="parameter-tuning__waiting">
          <Hourglass size={13} aria-hidden />
          {text.waiting}
        </p>
      )}

      {current.last_result?.length > 0 && (
        <p className="parameter-tuning__last-run">
          {text.lastRun}: {current.last_result.map((step) => translateMessage(step.message)).join(' / ')}
        </p>
      )}
      {history.length > 0 && <TuningHistory history={history} text={text} />}
      <p className="parameter-tuning__hint">{text.hint}</p>
      {errorLine}
    </section>
  );
}
