import {
  colorGradient, describeRule, filterCounts, highEnd, isolatedNodes, lowEnd, scaleNote, sizeRange,
} from './graphLegend';
import { t } from '../i18n';

const WIDTH = 800;
const PADDING = 20;
const LINE = 22;
const BODY_FONT = '14px system-ui, sans-serif';
const HEADING_FONT = '600 15px system-ui, sans-serif';

function wrapText(context, text, width) {
  const lines = [];
  let line = '';
  for (const word of String(text).split(/\s+/u)) {
    const next = line ? line + ' ' + word : word;
    if (context.measureText(next).width <= width) {
      line = next;
      continue;
    }
    if (line) lines.push(line);
    line = '';
    for (const character of word) {
      if (context.measureText(line + character).width > width) {
        lines.push(line);
        line = '';
      }
      line += character;
    }
  }
  return [...lines, line];
}

/** Lay out the current legend in logical pixels, then draw it below the graph. */
export function prepareGraphLegend(context, legend, width) {
  const { node_color: color, node_size: size, filter, layout } = legend ?? {};
  if (!color && !size && !filter && !layout) return null;

  const commands = [];
  let y = PADDING;
  const text = (value, { x = PADDING, top = y, width = WIDTH - 2 * PADDING, heading = false } = {}) => {
    const font = heading ? HEADING_FONT : BODY_FONT;
    context.font = font;
    const lines = wrapText(context, value, width);
    commands.push((target) => {
      target.font = font;
      target.fillStyle = '#17212b';
      lines.forEach((line, index) => target.fillText(line, x, top + index * LINE));
    });
    return lines.length * LINE;
  };
  const row = (value, options) => { y += text(value, options); };
  const heading = (value) => {
    if (y > PADDING) y += 10;
    row(value, { heading: true });
  };

  if (color?.type?.toLowerCase() === 'categorical') {
    heading(t('Color: {name}', { name: color.attribute }));
    if (color.palette) row(t('Palette: {name}', { name: color.palette }));
    const entries = Object.entries(color.mapping ?? {});
    const column = (WIDTH - 2 * PADDING) / 3;
    for (let start = 0; start < entries.length; start += 3) {
      const top = y;
      const heights = entries.slice(start, start + 3).map(([label, swatch], index) => {
        const x = PADDING + index * column;
        commands.push((target) => {
          target.fillStyle = swatch;
          target.fillRect(x, top + 2, 14, 14);
          target.strokeStyle = '#0003';
          target.strokeRect(x, top + 2, 14, 14);
        });
        return text(label, { x: x + 22, top, width: column - 32 });
      });
      y += Math.max(...heights);
    }
  }

  if (color?.type?.toLowerCase() === 'linear') {
    heading(`${t('Color: {name}', { name: color.attribute })}${scaleNote(color)}`);
    const top = y;
    commands.push((target) => {
      const gradient = target.createLinearGradient(PADDING, 0, PADDING + 240, 0);
      const stops = colorGradient(color);
      stops.forEach((stop, index) => gradient.addColorStop(index / Math.max(stops.length - 1, 1), stop));
      target.fillStyle = gradient;
      target.fillRect(PADDING, top, 240, 12);
    });
    y += 18;
    row(`${lowEnd(color, color.min)} – ${highEnd(color, color.max)}`);
  }

  if (size) {
    heading(`${t('Size: {name}', { name: size.attribute })}${scaleNote(size)}`);
    const range = sizeRange(size);
    if (range) row(range);
  }

  if (filter) {
    heading(t(filter.mode === 'hide' ? 'Filter (hidden)' : 'Filter (dimmed)'));
    for (const rule of [filter.node, filter.edge].filter(Boolean)) row(describeRule(rule));
    row(filterCounts(filter));
    const isolated = isolatedNodes(filter);
    if (isolated) row(isolated);
  }

  if (layout) {
    heading(t('Layout'));
    row(layout);
  }
  if (!commands.length) return null;

  const scale = width / WIDTH;
  return {
    height: Math.ceil((y + PADDING) * scale),
    draw(target, top) {
      target.save();
      target.translate(0, top);
      target.scale(scale, scale);
      target.strokeStyle = '#c8cfd6';
      target.beginPath();
      target.moveTo(PADDING, 1);
      target.lineTo(WIDTH - PADDING, 1);
      target.stroke();
      target.textBaseline = 'top';
      for (const command of commands) command(target);
      target.restore();
    },
  };
}
