// Google Forms encodes the braces when it makes a pre-filled link.
const PLACEHOLDER = /\{chat_id\}|%7Bchat_id%7D/gi;

/**
 * Whether this is a study deployment: VITE_STUDY_FORM_URL is set (ADR 0072).
 *
 * It shows the chat ID in the header, and hides the buttons that would let a
 * participant adjust or restore the view without words, in both presentation
 * modes.
 */
export const isStudy = () => Boolean(import.meta.env.VITE_STUDY_FORM_URL?.trim());

/**
 * The answer form with this chat's ID filled in, or null when the template
 * cannot carry it. Nothing but the ID is added to the URL.
 */
export const studyFormUrl = (chatId) => {
  const template = import.meta.env.VITE_STUDY_FORM_URL?.trim();
  if (!template || chatId == null || !/^https?:\/\//i.test(template)) return null;
  const url = template.replace(PLACEHOLDER, encodeURIComponent(chatId));
  return url === template ? null : url;
};
