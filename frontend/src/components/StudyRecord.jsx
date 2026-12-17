import { useEffect, useState } from 'react';
import { Check, Copy, ExternalLink } from 'lucide-react';
import { isStudy, studyFormUrl } from '../utils/studyForm';

const COPIED_MS = 2000;

/**
 * The chat ID and the link to the study's answer form (ADR 0072). Japanese
 * only: it is read by the study's participants. The ID is selectable text, for
 * a page without clipboard access (plain http on another host).
 */
export default function StudyRecord({ chatId }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const timer = setTimeout(() => setCopied(false), COPIED_MS);
    return () => clearTimeout(timer);
  }, [copied]);

  if (!isStudy() || chatId == null) return null;
  const url = studyFormUrl(chatId);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(String(chatId));
      setCopied(true);
    } catch (error) {
      console.warn('Could not copy the chat ID:', error);
    }
  };

  return (
    <div className="study-record">
      <span>チャットID: <strong className="study-record__id">{chatId}</strong></span>
      <button type="button" className="study-record__copy" onClick={copy}
        aria-label={copied ? 'コピーしました' : 'チャットIDをコピー'} title="チャットIDをコピー">
        {copied ? <Check size={13} aria-hidden /> : <Copy size={13} aria-hidden />}
      </button>
      {url && (
        <a className="study-record__link" href={url} target="_blank" rel="noopener noreferrer">
          回答フォームを開く <ExternalLink size={12} aria-hidden />
        </a>
      )}
    </div>
  );
}
