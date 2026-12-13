import { useState } from 'react';
import { History } from 'lucide-react';
import { viewVersionImageUrl } from '../../services/api';
import { useViewVersionStore } from '../../stores/viewVersionStore';
import ViewThumbnail from './ViewThumbnail';

const TEXT = {
  ja: { restore: 'この表示に戻す', restoring: '戻しています…', version: (n) => `表示 v${n}` },
  en: { restore: 'Show this view again', restoring: 'Restoring…', version: (n) => `View v${n}` },
};

/**
 * Under a reply that changed the display: go back to how it looked then
 * (ADR 0028). Hovering shows a thumbnail of that display first.
 */
export default function ViewRestore({ version, japanese }) {
  const text = TEXT[japanese ? 'ja' : 'en'];
  const [open, setOpen] = useState(false);
  const { chatId, thumbnails, thumbnail, restore, restoring } = useViewVersionStore();
  const show = () => {
    setOpen(true);
    if (!version.has_image) thumbnail(version.number);
  };
  const busy = restoring === version.number;

  return (
    <div className="view-restore" onMouseEnter={show} onMouseLeave={() => setOpen(false)}>
      <button type="button" className="view-restore__button" disabled={restoring !== null}
        onFocus={show} onBlur={() => setOpen(false)} onClick={() => restore(version.number)}>
        <History size={11} aria-hidden />
        {busy ? text.restoring : text.restore}
        <span className="view-restore__number">v{version.number}</span>
      </button>
      {open && (
        <div className="view-restore__popup" role="tooltip">
          <ViewThumbnail thumbnail={thumbnails[version.number]?.thumbnail}
            image={version.has_image ? viewVersionImageUrl(chatId, version.number) : null}
            label={text.version(version.number)} japanese={japanese} />
          <div className="view-restore__caption">
            {text.version(version.number)}
            {version.layout && ` · ${version.layout}`}
          </div>
        </div>
      )}
    </div>
  );
}
