import { formatValue } from '../../utils/parameterTuning';
import { TUNING_STRINGS } from './tuningStrings';
import { useStrings } from '../../i18n';

/**
 * A tuning panel written out as text, for a chat in the text presentation
 * mode (ADR 0069): the same fields, values, ranges and suggestions as the
 * panel, as of when it was offered. There is no Apply: a value typed in the
 * chat reaches the pipeline through the agent (apply_parameter_tuning).
 */
export default function TuningText({ tuning }) {
  const text = useStrings(TUNING_STRINGS);
  const values = tuning.values ?? {};
  const suggested = tuning.suggested_values ?? {};
  return (
    <div className="text-presentation" data-presentation="text" data-interaction-open="false">
      {tuning.question && <p className="text-presentation__question">{tuning.question}</p>}
      <ul className="text-presentation__options">
        {(tuning.fields ?? []).map((field) => {
          const current = values[field.id];
          const suggestion = suggested[field.id];
          const hasSuggestion = suggestion !== undefined && suggestion !== current;
          const ends = [field.low_label && `${field.minimum ?? ''} ${field.low_label}`.trim(),
            field.high_label && `${field.maximum ?? ''} ${field.high_label}`.trim()].filter(Boolean);
          return (
            <li key={field.id} className="text-presentation__field">
              <p className="text-presentation__label">
                {field.label ? <>{field.label}（<code>{field.argument}</code>）</> : <code>{field.argument}</code>}
                {': '}{text.current} <code>{formatValue(current, field)}</code>
                {field.kind !== 'select' && field.minimum != null && field.maximum != null && (
                  <>{' · '}{text.range} {formatValue(field.minimum, field)}–{formatValue(field.maximum, field)}
                    {field.step ? ` · ${text.step} ${field.step}` : ''}</>
                )}
                {field.kind === 'select' && field.options?.length > 0 && (
                  <>{' · '}{field.options.join(' / ')}</>
                )}
              </p>
              {field.description && <p className="text-presentation__detail">{field.description}</p>}
              {ends.length > 0 && <p className="text-presentation__detail">{ends.join(' ↔ ')}</p>}
              {hasSuggestion && (
                <p className="text-presentation__detail">
                  {text.suggested} <code>{formatValue(suggestion, field)}</code>
                  {field.rationale ? `: ${field.rationale}` : ''}
                </p>
              )}
              {!hasSuggestion && field.rationale && (
                <p className="text-presentation__detail">{field.rationale}</p>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-presentation__hint">{text.typeHint}</p>
    </div>
  );
}
