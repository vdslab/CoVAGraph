import { useStrings } from '../../i18n';

const STRINGS = {
  en: { calculation: 'Calculation: ', display: 'Display: ' },
  ja: { calculation: '計算：', display: '表示：' },
};

/**
 * What one option would calculate and draw (ADR 0092). The choice card and the
 * text presentation both use this, so the two conditions carry the same words.
 */
export default function OptionDetail({ detail, id }) {
  const text = useStrings(STRINGS);
  if (!detail) return null;
  return (
    <span className="option-detail" id={id}>
      <span className="option-detail__line">{text.calculation}{detail.calculation}</span>
      <span className="option-detail__line">{text.display}{detail.display}</span>
    </span>
  );
}
