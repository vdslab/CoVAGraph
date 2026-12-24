import { create } from 'zustand';
import ja from './ja';

/**
 * The language of the screens (ADR 0085): the signed-in account's, or the
 * browser's before sign-in. `authStore` keeps it current.
 */
export const LANGUAGES = [
  { id: 'ja', label: '日本語' },
  { id: 'en', label: 'English' },
];

export const browserLanguage = () => (
  navigator.language?.toLowerCase().startsWith('ja') ? 'ja' : 'en'
);

const useLanguageStore = create(() => ({ language: browserLanguage() }));

const applyToDocument = (language) => { document.documentElement.lang = language; };
applyToDocument(useLanguageStore.getState().language);

export const setLanguage = (language) => {
  const next = language ?? browserLanguage();
  if (next === getLanguage()) return;
  useLanguageStore.setState({ language: next });
  applyToDocument(next);
};

export const getLanguage = () => useLanguageStore.getState().language;

const fill = (text, values) => (
  values ? text.replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match) : text
);

// The English sentence is the key; one without a translation stays English.
const translators = {
  en: (english, values) => fill(english, values),
  ja: (english, values) => fill(ja[english] ?? english, values),
};

/** Translate outside a component: utilities, stores, event handlers. */
export const t = (english, values) => translators[getLanguage()](english, values);

/** Translate in a component, which then redraws when the language changes. */
export const useT = () => translators[useLanguageStore((state) => state.language)];

/** The entry of an `{ en, ja }` table for the current language. */
export const useStrings = (table) => table[useLanguageStore((state) => state.language)];

export const getLocale = () => (getLanguage() === 'ja' ? 'ja-JP' : 'en-US');

// Backend messages that carry a value; the rest are plain keys of the dictionary.
const MESSAGE_PATTERNS = [
  [/^File too large\. Maximum size is (?<size>.+)\.$/, 'File too large. Maximum size is {size}.'],
  [/^Unavailable model: (?<model>.+)$/, 'Unavailable model: {model}'],
  // What a tuning panel's last run drew (backend `tuning/pipeline.py`).
  [/^rendered (?<nodes>\d+) nodes, (?<edges>\d+) edges$/, 'rendered {nodes} nodes, {edges} edges'],
  [/^rendered (?<nodes>\d+) nodes, (?<edges>\d+) edges; (?<attribute>.+): (?<count>\d+) categories$/,
    'rendered {nodes} nodes, {edges} edges; {attribute}: {count} categories'],
];

/** A message the backend or axios wrote in English, translated when it is known. */
export const translateMessage = (message) => {
  for (const [pattern, english] of MESSAGE_PATTERNS) {
    const found = pattern.exec(message);
    if (found) return t(english, found.groups);
  }
  return t(message);
};
