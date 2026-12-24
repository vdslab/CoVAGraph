import { useState } from 'react';
import clsx from 'clsx';
import { getInputRequest } from '../../services/api';
import { useChatStore } from '../../stores/chatStore';
import { useLiveInteraction } from '../../hooks/useLiveInteraction';
import { STRINGS, answerContent, formatAnswer } from './inputRequestStrings';
import LayoutPreview from './LayoutPreview';
import OptionDetail from './OptionDetail';
import { useStrings } from '../../i18n';

/** A persisted question. Server state, never initial UI values, proves submission. */
export default function InputRequest({ request }) {
  const chatId = useChatStore((state) => state.chatId);
  const isLoading = useChatStore((state) => state.isLoading);
  const sendMessage = useChatStore((state) => state.sendMessage);
  const [current, setCurrent] = useState(request);
  const text = useStrings(STRINGS);
  const { verified, error, setError } = useLiveInteraction(
    () => getInputRequest(request.chat_id, request.id), setCurrent, `${request.chat_id}:${request.id}`,
  );
  const [sending, setSending] = useState(false);
  const [values, setValues] = useState(() => Object.fromEntries(
    request.fields.map((field) => [field.id,
      field.kind === 'multiselect' ? [] : field.kind === 'slider' ? field.minimum : '',
    ]),
  ));

  const disabled = !verified || current.status !== 'pending' || isLoading || sending
    || String(chatId) !== String(request.chat_id);
  const update = (id, value) => setValues((old) => ({ ...old, [id]: value }));
  const submit = async (event) => {
    event.preventDefault();
    if (disabled) return;
    setSending(true);
    setError('');
    const content = answerContent(current, values);
    const accepted = await sendMessage(content, {
      input_request_id: current.id, input_values: values,
    });
    if (accepted) setCurrent((old) => ({ ...old, status: 'answered', answer: values }));
    else setError(text.submitFailed);
    setSending(false);
  };

  return (
    <form className="input-request" onSubmit={submit}
      data-interaction-open={current.status === 'pending' ? 'true' : 'false'}>
      <p className="input-request__question">{current.question}</p>
      {current.status === 'pending' ? <>
        <fieldset disabled={disabled} className="input-request__fieldset">
          {current.fields.map((field) => {
            const id = `input-${request.id}-${field.id}`;
            const value = values[field.id];
            const allowOther = field.allow_other !== false;
            const isOther = value && typeof value === 'object' && !Array.isArray(value);
            let otherKey = '__other__';
            while (field.options?.includes(otherKey)) otherKey += '_';
            const otherInput = (typed, onChange) => (
              <div className="input-request__other-field">
                <label htmlFor={`${id}-other`}>{text.otherDetails(field.label)}</label>
                <textarea
                  id={`${id}-other`}
                  required
                  maxLength={4000}
                  value={typed}
                  placeholder={text.otherPlaceholder}
                  onChange={(event) => onChange(event.target.value)}
                />
              </div>
            );

            if (field.kind === 'multiselect') {
              const otherChecked = Array.isArray(value) && value.some((item) => typeof item === 'object');
              return (
                <fieldset key={field.id} className="input-request__choices" role="group" aria-label={field.label}>
                  <legend className="input-request__legend">{field.label}</legend>
                  <div className="input-request__card-list">
                    {field.options.map((option, index) => {
                      const detail = field.option_details?.[index];
                      const detailId = detail ? `${id}-detail-${index}` : undefined;
                      const isChecked = Array.isArray(values[field.id]) && values[field.id].includes(option);
                      return (
                        <label key={option} className={clsx('input-request__choice-card', isChecked && 'is-selected')}>
                          <input
                            type="checkbox"
                            aria-label={detail && option}
                            aria-describedby={detailId}
                            checked={isChecked}
                            onChange={(event) => update(field.id, event.target.checked
                              ? [...values[field.id], option] : values[field.id].filter((v) => v !== option))}
                          />
                          <span className="input-request__indicator input-request__indicator--checkbox" aria-hidden="true" />
                          <span className="input-request__choice-text">
                            {option}
                            <OptionDetail detail={detail} id={detailId} />
                          </span>
                        </label>
                      );
                    })}
                    {allowOther && (
                      <div className="input-request__other-wrapper">
                        <label className={clsx('input-request__choice-card', otherChecked && 'is-selected')}>
                          <input
                            type="checkbox"
                            checked={otherChecked}
                            onChange={(event) => update(field.id, event.target.checked
                              ? [...value, { other: '' }] : value.filter((item) => typeof item !== 'object'))}
                          />
                          <span className="input-request__indicator input-request__indicator--checkbox" aria-hidden="true" />
                          <span className="input-request__choice-text">{text.other}</span>
                        </label>
                        {otherChecked && otherInput(
                          value.find((item) => typeof item === 'object').other,
                          (text) => update(field.id, value.map((item) => typeof item === 'object' ? { other: text } : item)),
                        )}
                      </div>
                    )}
                  </div>
                </fieldset>
              );
            }

            if (field.kind === 'select') {
              const previews = field.preview_layouts ?? null;
              return (
                <fieldset key={field.id} className="input-request__choices" role="radiogroup" aria-label={field.label}>
                  <legend className="input-request__legend">{field.label}</legend>
                  <div className={clsx('input-request__card-list', previews && 'input-request__card-list--previews')}>
                    {field.options.map((option, index) => {
                      const detail = field.option_details?.[index];
                      const detailId = detail ? `${id}-detail-${index}` : undefined;
                      const isSelected = value === option;
                      const layout = previews?.[option];
                      return (
                        <label key={option} className={clsx('input-request__choice-card', isSelected && 'is-selected', layout && 'has-preview')}>
                          {layout && (
                            <LayoutPreview chatId={current.chat_id} networkId={current.network_id}
                              layout={layout} label={option} />
                          )}
                          <input
                            type="radio"
                            name={id}
                            value={option}
                            aria-label={detail && option}
                            aria-describedby={detailId}
                            checked={isSelected}
                            required={!value}
                            onChange={() => update(field.id, option)}
                          />
                          <span className="input-request__indicator input-request__indicator--radio" aria-hidden="true" />
                          <span className="input-request__choice-text">
                            {option}
                            <OptionDetail detail={detail} id={detailId} />
                          </span>
                        </label>
                      );
                    })}
                    {allowOther && (
                      <div className="input-request__other-wrapper">
                        <label className={clsx('input-request__choice-card', isOther && 'is-selected')}>
                          <input
                            type="radio"
                            name={id}
                            value={otherKey}
                            checked={isOther}
                            required={!value}
                            onChange={() => update(field.id, { other: '' })}
                          />
                          <span className="input-request__indicator input-request__indicator--radio" aria-hidden="true" />
                          <span className="input-request__choice-text">{text.other}</span>
                        </label>
                        {isOther && otherInput(value.other, (text) => update(field.id, { other: text }))}
                      </div>
                    )}
                  </div>
                </fieldset>
              );
            }

            return (
              <div className="input-request__field" key={field.id}>
                <label htmlFor={id}>{field.label}</label>
                <div className="input-request__input-wrapper">
                  <input
                    id={id}
                    required
                    type={field.kind === 'slider' ? 'range' : field.kind === 'number' ? 'number' : 'text'}
                    min={field.minimum ?? undefined}
                    max={field.maximum ?? undefined}
                    step={field.step ?? (field.kind === 'text' ? undefined : 'any')}
                    value={values[field.id]}
                    onChange={(event) => update(field.id,
                      field.kind === 'text' || event.target.value === '' ? event.target.value : Number(event.target.value))}
                  />
                  {field.kind === 'slider' && <output htmlFor={id} className="input-request__slider-value">{values[field.id]}</output>}
                </div>
              </div>
            );
          })}
          <div className="input-request__actions">
            <button type="submit" className="input-request__submit-btn">
              {sending ? text.sending : text.submit}
            </button>
          </div>
        </fieldset>
        <p className="input-request__hint">{text.hint}</p>
      </> : (
        <p className="input-request__answered">
          <span className="input-request__answered-badge">
            {current.status === 'answered' ? text.answered : text.expired}
          </span>
          {current.answer && (
            <span className="input-request__answered-text">
              {' '}{Object.values(current.answer).map((value) => formatAnswer(value, text)).join(' / ')}
            </span>
          )}
        </p>
      )}
      {error && <p role="alert" className="input-request__error">{error}</p>}
    </form>
  );
}
