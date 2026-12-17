/**
 * The CoVAGraph mark: a hub drawn large among its neighbours, the way a
 * centrality-sized node looks on the canvas. `public/logo.svg` is the favicon
 * cut of the same drawing, with heavier strokes for 16px.
 */
const Logo = ({ size = 26 }) => (
  <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden focusable="false">
    <g stroke="var(--md-sys-color-outline-variant)" strokeWidth="1.7" strokeLinecap="round">
      <line x1="14" y1="17" x2="5" y2="8" />
      <line x1="14" y1="17" x2="26" y2="7" />
      <line x1="14" y1="17" x2="27" y2="22" />
      <line x1="14" y1="17" x2="7" y2="27" />
      <line x1="26" y1="7" x2="27" y2="22" />
    </g>
    <g fill="var(--md-sys-color-outline)">
      <circle cx="5" cy="8" r="2.7" />
      <circle cx="26" cy="7" r="2.7" />
      <circle cx="27" cy="22" r="2.7" />
      <circle cx="7" cy="27" r="2.7" />
    </g>
    <circle cx="14" cy="17" r="5.2" fill="var(--md-sys-color-primary)" />
  </svg>
);

export default Logo;
