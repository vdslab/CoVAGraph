import { answersByNumber, looksJapanese } from '../../utils/chatInteraction';

/** The only words this adds to what the agent wrote (ADR 0069): short and neutral. */
const STRINGS = {
  en: {
    byNumber: 'Reply with a number or in your own words.',
    byText: 'Reply in the chat.',
    range: (min, max) => ` (range ${min}–${max})`,
  },
  ja: {
    byNumber: '番号か文章で答えてください。',
    byText: 'チャットで答えてください。',
    range: (min, max) => `（範囲 ${min}–${max}）`,
  },
};

const stringsFor = (request) => (
  looksJapanese([
    request.question,
    ...(request.fields ?? []).flatMap((field) => [field.label, ...(field.options ?? [])]),
  ].join(' ')) ? STRINGS.ja : STRINGS.en
);

/**
 * An ask_user question written out as text, for a chat in the text
 * presentation mode (ADR 0069).
 *
 * The question, labels and options are the ones the choice card shows, in the
 * same order; the backend maps a typed option number to that option. No
 * controls, no layout previews: the answer is typed in the chat.
 */
export default function InputRequestText({ request }) {
  const text = stringsFor(request);
  const numbered = answersByNumber(request);
  return (
    // Open like the card, so the panel brings a new question into view the same way.
    <div className="text-presentation" data-presentation="text"
      data-interaction-open={request.status === 'pending' ? 'true' : 'false'}>
      <p className="text-presentation__question">{request.question}</p>
      {(request.fields ?? []).map((field) => {
        const options = field.options ?? [];
        const hasOptions = ['select', 'multiselect'].includes(field.kind) && options.length > 0;
        const range = field.minimum != null && field.maximum != null
          ? text.range(field.minimum, field.maximum) : '';
        return (
          <div key={field.id} className="text-presentation__field">
            <p className="text-presentation__label">{field.label}{hasOptions ? '' : range}</p>
            {hasOptions && (numbered ? (
              <ol className="text-presentation__options">
                {options.map((option) => <li key={option}>{option}</li>)}
              </ol>
            ) : (
              <ul className="text-presentation__options">
                {options.map((option) => <li key={option}>{option}</li>)}
              </ul>
            ))}
          </div>
        );
      })}
      <p className="text-presentation__hint">{numbered ? text.byNumber : text.byText}</p>
    </div>
  );
}
