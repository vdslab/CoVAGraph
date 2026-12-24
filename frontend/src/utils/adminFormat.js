import { getLocale } from '../i18n';

/** A moment as the administrator's screens show it, in their language. */
export const when = (iso) => (iso ? new Date(iso).toLocaleString(getLocale()) : '—');

/** A Date as the value of a `datetime-local` input, in local time. */
export const toLocalInput = (date) => {
  if (!date) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
    + `T${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

/** Midnight at the start of the day `daysAgo` days before today. */
export const startOfDay = (daysAgo = 0) => {
  const date = new Date();
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() - daysAgo);
};
