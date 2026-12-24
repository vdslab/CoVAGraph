/** Chrome the model does not write, in the account's language (ADR 0085). The
 *  question, labels and options are the model's, in the conversation's language. */
export const STRINGS = {
  en: {
    other: 'Other (free text)',
    otherDetails: (label) => `${label}: Other details`,
    otherPlaceholder: 'Enter what you would like to do',
    otherPrefix: 'Other: ',
    sending: 'Sending…',
    submit: 'Continue',
    hint: 'You can also reply in the chat.',
    answered: 'Answered',
    expired: 'This question is no longer available for the current analysis.',
    submitFailed: 'Could not submit. Check your input and try again.',
  },
  ja: {
    other: 'その他（自由記述）',
    otherDetails: (label) => `${label}: その他の内容`,
    otherPlaceholder: 'ご希望の内容を入力してください',
    otherPrefix: 'その他: ',
    sending: '送信中…',
    submit: '決定',
    hint: 'チャットで直接返信することもできます。',
    answered: '回答済み',
    expired: 'この質問は現在の分析では利用できません。',
    submitFailed: '送信できませんでした。入力内容を確認してもう一度お試しください。',
  },
};

export const formatAnswer = (value, text = STRINGS.en) => Array.isArray(value)
  ? value.map((item) => formatAnswer(item, text)).join(', ')
  : value && typeof value === 'object' ? `${text.otherPrefix}${value.other}` : String(value ?? '');

/**
 * The message an answer is sent as: the question, then one line per field.
 * The choice card and the WebMCP tool both send exactly this (ADR 0076).
 */
export const answerContent = (request, values) => [
  request.question,
  ...request.fields.map((field) => `${field.label}: ${formatAnswer(values[field.id])}`),
].join('\n');
