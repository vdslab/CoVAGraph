import { useState } from 'react';

const WIDTH = 160;
const HEIGHT = 112;
const PAD = 6;
// Drawn positions are on [-1000, 1000], like the main canvas (ADR 0028).
const sx = (x) => PAD + ((x + 1000) / 2000) * (WIDTH - 2 * PAD);
const sy = (y) => PAD + ((y + 1000) / 2000) * (HEIGHT - 2 * PAD);

const shownNote = (shown, total, japanese) => (
  japanese ? `${total} ノード中 ${shown} を表示` : `${shown} of ${total} nodes shown`
);

/**
 * How a recorded display looked. A picture of the canvas when the version
 * has one (ADR 0064); otherwise its largest nodes drawn from the recorded
 * thumbnail, saying how many of all it shows. For looking only.
 */
export default function ViewThumbnail({ thumbnail, image = null, label, japanese = false }) {
  const [broken, setBroken] = useState(null);
  if (image && broken !== image) {
    return (
      <img className="view-thumbnail view-thumbnail--image" src={image} alt={label}
        onError={() => setBroken(image)} />
    );
  }
  if (!thumbnail) {
    return <div className="view-thumbnail view-thumbnail--loading" style={{ width: WIDTH, height: HEIGHT }} />;
  }
  const { nodes, edges, total_nodes: total } = thumbnail;
  const radius = nodes.length > 120 ? 1.4 : 2.4;
  return (
    <>
      <svg className="view-thumbnail" width={WIDTH} height={HEIGHT} viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img" aria-label={label}>
        <g className="view-thumbnail__edges">
          {edges.map(([a, b], i) => (
            <line key={i} x1={sx(nodes[a][0])} y1={sy(nodes[a][1])} x2={sx(nodes[b][0])} y2={sy(nodes[b][1])} />
          ))}
        </g>
        <g>
          {nodes.map(([x, y, color, dimmed], i) => (
            <circle key={i} cx={sx(x)} cy={sy(y)} r={radius} fill={color} opacity={dimmed ? 0.25 : 1} />
          ))}
        </g>
      </svg>
      {total > nodes.length && (
        <div className="view-thumbnail__note">{shownNote(nodes.length, total, japanese)}</div>
      )}
    </>
  );
}
