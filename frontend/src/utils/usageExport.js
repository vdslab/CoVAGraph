import { exportChatUsage, exportUserUsage } from '../services/api';
import { downloadBlob } from './graphImage';

/**
 * The hidden download of detailed usage (ADR 0065): Option/Alt-click on a
 * usage element. Returns true when the click was taken for the download.
 */
export function downloadUsageOnAltClick(event, chatId = null) {
  if (!event.altKey) return false;
  event.preventDefault();
  event.stopPropagation();
  const request = chatId ? exportChatUsage(chatId) : exportUserUsage();
  const name = chatId ? `usage-chat${chatId}.json` : 'usage-all.json';
  request
    .then(({ data }) => downloadBlob(data, name))
    .catch((error) => console.error('Usage export failed:', error));
  return true;
}
