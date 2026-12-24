import { useCallback, useEffect, useLayoutEffect, useState } from 'react';
import clsx from 'clsx';
import { SlidersHorizontal } from 'lucide-react';
import { MARK_KINDS, MIN_MARKS } from '../../utils/railMarks';
import { viewVersionImageUrl } from '../../services/api';
import { useViewVersionStore } from '../../stores/viewVersionStore';
import ViewThumbnail from './ViewThumbnail';
import { useStrings } from '../../i18n';

const TEXT = {
  ja: {
    request: 'あなたの依頼', question: '質問と回答', view: '表示の変化',
    answer: '回答', unanswered: '未回答', version: (n) => `表示 v${n}`, filter: '目印の種類',
    rail: '会話の目印',
  },
  en: {
    request: 'Your requests', question: 'Questions', view: 'Display changes',
    answer: 'Answer', unanswered: 'Not answered', version: (n) => `View v${n}`, filter: 'Mark types',
    rail: 'Conversation marks',
  },
};

const clip = (text, length = 90) => {
  const flat = (text ?? '').replace(/\s+/g, ' ').trim();
  return flat.length > length ? `${flat.slice(0, length)}…` : flat;
};

const elementOf = (scroller, key) => scroller?.querySelector(`[data-rail-key="${CSS.escape(key)}"]`);

/**
 * A thin rail beside the conversation (ADR 0057). Marks sit where their
 * message is; hovering shows what it was, clicking scrolls there. Restoring
 * a display is left to the button under the reply, never the rail.
 */
export default function ConversationRail({ marks, scrollRef }) {
  const text = useStrings(TEXT);
  const [positions, setPositions] = useState({});
  const [hidden, setHidden] = useState(() => new Set());
  const [hovered, setHovered] = useState(null);
  const [filterOpen, setFilterOpen] = useState(false);
  const { chatId, thumbnails, thumbnail } = useViewVersionStore();

  const measure = useCallback(() => {
    const scroller = scrollRef.current;
    if (!scroller || !scroller.scrollHeight) return;
    const next = {};
    for (const mark of marks) {
      const el = elementOf(scroller, mark.key);
      if (el) next[`${mark.kind}:${mark.key}`] = el.offsetTop / scroller.scrollHeight;
    }
    setPositions(next);
  }, [marks, scrollRef]);

  useLayoutEffect(measure, [measure]);
  useEffect(() => {
    const scroller = scrollRef.current;
    if (!scroller || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(measure);
    for (const child of scroller.children) observer.observe(child);
    return () => observer.disconnect();
  }, [measure, scrollRef, marks]);

  if (marks.length < MIN_MARKS) return null;

  const jump = (mark) => {
    const scroller = scrollRef.current;
    const el = elementOf(scroller, mark.key);
    if (el) scroller.scrollTo({ top: Math.max(0, el.offsetTop - 12), behavior: 'smooth' });
  };
  const hover = (mark) => {
    setHovered(mark);
    if (mark?.kind === 'view' && !mark.version.has_image) thumbnail(mark.version.number);
  };
  const toggle = (kind) => setHidden((current) => {
    const next = new Set(current);
    if (next.has(kind)) next.delete(kind); else next.add(kind);
    return next;
  });

  const shown = marks.filter((mark) => !hidden.has(mark.kind));

  return (
    <nav className="conversation-rail" aria-label={text.rail}>
      <button type="button" className={clsx('conversation-rail__filter', hidden.size && 'is-active')}
        title={text.filter} aria-expanded={filterOpen} onClick={() => setFilterOpen((open) => !open)}>
        <SlidersHorizontal size={10} aria-hidden />
      </button>
      {filterOpen && (
        <div className="conversation-rail__menu" role="group" aria-label={text.filter}>
          {MARK_KINDS.map((kind) => (
            <label key={kind} className="conversation-rail__option">
              <input type="checkbox" checked={!hidden.has(kind)} onChange={() => toggle(kind)} />
              <span className={`conversation-rail__mark conversation-rail__mark--${kind} is-static`} aria-hidden />
              {text[kind]}
            </label>
          ))}
        </div>
      )}
      <div className="conversation-rail__track">
        {shown.map((mark) => {
          const top = positions[`${mark.kind}:${mark.key}`];
          if (top === undefined) return null;
          const label = mark.kind === 'view' ? text.version(mark.version.number) : clip(mark.text, 40);
          return (
            <button key={`${mark.kind}:${mark.key}`} type="button"
              className={`conversation-rail__mark conversation-rail__mark--${mark.kind}`}
              style={{ top: `${top * 100}%` }} aria-label={`${text[mark.kind]}: ${label}`}
              onMouseEnter={() => hover(mark)} onMouseLeave={() => setHovered(null)}
              onFocus={() => hover(mark)} onBlur={() => setHovered(null)}
              onClick={() => jump(mark)} />
          );
        })}
      </div>
      {hovered && positions[`${hovered.kind}:${hovered.key}`] !== undefined && (
        <div className="conversation-rail__popup" role="tooltip"
          style={{ top: `${positions[`${hovered.kind}:${hovered.key}`] * 100}%` }}>
          <div className="conversation-rail__popup-kind">{text[hovered.kind]}</div>
          {hovered.kind === 'view' ? (
            <>
              <ViewThumbnail thumbnail={thumbnails[hovered.version.number]?.thumbnail}
                image={hovered.version.has_image ? viewVersionImageUrl(chatId, hovered.version.number) : null}
                label={text.version(hovered.version.number)} />
              <div className="conversation-rail__popup-meta">
                {text.version(hovered.version.number)}
                {hovered.version.layout && ` · ${hovered.version.layout}`}
              </div>
            </>
          ) : (
            <>
              <div className="conversation-rail__popup-text">{clip(hovered.text)}</div>
              {hovered.kind === 'question' && (
                <div className="conversation-rail__popup-answer">
                  {text.answer}: {hovered.answer ? clip(hovered.answer, 60) : text.unanswered}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </nav>
  );
}
