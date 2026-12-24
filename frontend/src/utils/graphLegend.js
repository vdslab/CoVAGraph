import { t } from '../i18n';

export const formatValue = (value) =>
  typeof value === 'number'
    ? Number(value.toPrecision(4)).toLocaleString(undefined, {
        maximumSignificantDigits: 4,
      })
    : value ?? '';

// ADR 0029: a numeric mapping may be log- or rank-scaled, and values beyond an
// explicit range are drawn like its ends.
export const scaleNote = (mapping) => (
  mapping.transform === 'log' ? t(' (log scale)')
    : mapping.transform === 'rank' ? t(' (by rank)') : ''
);
export const lowEnd = (mapping, value) =>
  `${mapping.value_min != null ? '≤ ' : ''}${formatValue(value)}`;
export const highEnd = (mapping, value) =>
  `${mapping.value_max != null ? '≥ ' : ''}${formatValue(value)}`;

// ADR 0054: one filter rule as "degree ≥ 5", "weight 0.2 – 0.8" or "group: a, b".
export const describeRule = (rule) => {
  if (rule.categories?.length) return `${rule.attribute}: ${rule.categories.join(', ')}`;
  if (rule.min != null && rule.max != null) {
    return `${rule.attribute} ${formatValue(rule.min)} – ${formatValue(rule.max)}`;
  }
  if (rule.min != null) return `${rule.attribute} ≥ ${formatValue(rule.min)}`;
  return `${rule.attribute} ≤ ${formatValue(rule.max)}`;
};

export const colorGradient = (mapping) =>
  mapping.gradient?.length ? mapping.gradient : ['#d3d3d3', '#333333'];

export const sizeRange = (mapping) =>
  mapping.data_min !== undefined || mapping.data_max !== undefined
    ? `${mapping.data_min !== undefined ? lowEnd(mapping, mapping.data_min) : '?'} – ${mapping.data_max !== undefined ? highEnd(mapping, mapping.data_max) : '?'}`
    : null;

export const filterCounts = (filter) =>
  t('{nodes} of {allNodes} nodes · {edges} of {allEdges} edges', {
    nodes: filter.nodes_passing,
    allNodes: filter.nodes_total,
    edges: filter.edges_passing,
    allEdges: filter.edges_total,
  });

const ISOLATED = {
  hide: '{count} nodes left without edges (hidden)',
  dim: '{count} nodes left without edges (dimmed)',
};

export const isolatedNodes = (filter) => filter.isolated_nodes > 0
  ? t(ISOLATED[filter.isolated] ?? '{count} nodes left without edges', { count: filter.isolated_nodes })
  : null;
