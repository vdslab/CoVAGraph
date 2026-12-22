import { useNetworkStore } from '../stores/networkStore';
import {
  colorGradient, describeRule, filterCounts, formatValue, highEnd, isolatedNodes, lowEnd,
  scaleNote, sizeRange,
} from '../utils/graphLegend';
import './LegendPanel.css';

const swatchStyle = {
  display: 'inline-block',
  width: '12px',
  height: '12px',
  borderRadius: '4px',
  marginRight: '8px',
  border: '1px solid rgba(0,0,0,0.12)',
  verticalAlign: 'middle',
  flexShrink: 0,
};

const rowStyle = {
  display: 'flex',
  alignItems: 'center',
  fontSize: '0.75rem',
  color: 'var(--md-sys-color-on-surface-variant)',
  marginBottom: '4px',
};

const sectionStyle = {
  marginBottom: '10px',
};

const sectionTitleStyle = {
  fontSize: '0.6875rem',
  fontWeight: 700,
  textTransform: 'uppercase',
  letterSpacing: '0.04em',
  color: 'var(--md-sys-color-outline)',
  marginBottom: '6px',
};

const issueLabels = {
  dense_edges: 'Too many edges to show groups',
  node_overlap: 'Some nodes overlap',
  outliers_compress_core: 'Outlying nodes squeeze the center',
  clumped: 'Nodes cluster in a small area',
  uneven_edge_lengths: 'Connected nodes have uneven spacing',
  distorted_aspect: 'The layout is stretched',
  unstructured: 'Positions do not reflect the connections',
};

const percent = (value) => typeof value === 'number'
  ? `${Math.round(value * 100)}%` : '—';

const LegendPanel = () => {
  const legend = useNetworkStore((state) => state.legend);
  const quality = useNetworkStore((state) => state.layoutQuality);

  if (!legend || (!legend.node_color && !legend.node_size && !legend.layout && !legend.filter)) {
    return null;
  }

  const nodeColor = legend.node_color;
  const nodeSize = legend.node_size;
  const layout = legend.layout;
  const filter = legend.filter;

  return (
    <details open
      className="fade-in graph-legend"
      style={{
        position: 'absolute',
        bottom: '16px',
        left: '16px',
        zIndex: 5,
        backgroundColor: 'rgba(255, 255, 255, 0.94)',
        backdropFilter: 'blur(16px)',
        border: '1px solid var(--md-sys-color-outline-subtle)',
        borderRadius: 'var(--md-sys-shape-lg)',
        padding: '0 12px',
        boxShadow: 'var(--md-sys-elevation-2)',
        maxWidth: 'min(240px, calc(100% - 32px))',
        maxHeight: 'min(55vh, calc(100% - 32px))',
        overflowY: 'auto',
        fontFamily: 'inherit',
      }}
    >
      <summary>Legend</summary>
      {nodeColor &&
        nodeColor.type?.toLowerCase() === 'categorical' &&
        nodeColor.mapping && (
          <div style={sectionStyle}>
            <div style={sectionTitleStyle}>Color: {nodeColor.attribute}</div>
            {nodeColor.palette && (
              <div style={{ ...rowStyle, fontSize: '0.6875rem', color: 'var(--md-sys-color-outline)' }}>
                Palette: {nodeColor.palette}
              </div>
            )}
            {Object.entries(nodeColor.mapping).map(([category, color]) => (
              <div key={category} style={rowStyle}>
                <span style={{ ...swatchStyle, backgroundColor: color }} />
                <span style={{ fontWeight: 500, color: 'var(--md-sys-color-on-surface)' }}>
                  {category}
                </span>
              </div>
            ))}
          </div>
        )}

      {nodeColor && nodeColor.type?.toLowerCase() === 'linear' && (
        <div style={sectionStyle}>
          <div style={sectionTitleStyle}>Color: {nodeColor.attribute}{scaleNote(nodeColor)}</div>
          <div
            style={{
              height: '10px',
              borderRadius: 'var(--md-sys-shape-xs)',
              background: `linear-gradient(to right, ${colorGradient(nodeColor).join(', ')})`,
              border: '1px solid rgba(0,0,0,0.12)',
            }}
          />
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              fontSize: '0.6875rem',
              color: 'var(--md-sys-color-on-surface-variant)',
              marginTop: '4px',
              fontFamily: 'var(--font-family-code)',
            }}
          >
            <span>{lowEnd(nodeColor, nodeColor.min)}</span>
            <span>{highEnd(nodeColor, nodeColor.max)}</span>
          </div>
        </div>
      )}

      {nodeSize && (
        <div style={sectionStyle}>
          <div style={sectionTitleStyle}>Size: {nodeSize.attribute}{scaleNote(nodeSize)}</div>
          {sizeRange(nodeSize) && (
            <div style={rowStyle}>
              <span style={{ fontFamily: 'var(--font-family-code)', fontSize: '0.75rem' }}>
                {sizeRange(nodeSize)}
              </span>
            </div>
          )}
        </div>
      )}

      {filter && (
        <div style={sectionStyle} aria-label="Filter">
          <div style={sectionTitleStyle}>Filter ({filter.mode === 'hide' ? 'hidden' : 'dimmed'})</div>
          {[filter.node, filter.edge].filter(Boolean).map((rule) => (
            <div key={rule.attribute} style={rowStyle}>
              <span style={{ fontFamily: 'var(--font-family-code)' }}>{describeRule(rule)}</span>
            </div>
          ))}
          <div style={{ ...rowStyle, marginBottom: 0 }}>
            {filterCounts(filter)}
          </div>
          {isolatedNodes(filter) && (
            <div style={{ ...rowStyle, marginTop: '4px', marginBottom: 0 }}>
              {isolatedNodes(filter)}
            </div>
          )}
        </div>
      )}

      {layout && (
        <div>
          <div style={sectionTitleStyle}>Layout</div>
          <div
            style={{
              ...rowStyle,
              fontWeight: 600,
              color: 'var(--md-sys-color-primary)',
              fontFamily: 'var(--font-family-brand)',
              fontSize: '0.8125rem',
              marginBottom: 0,
            }}
          >
            {layout}
          </div>
          {quality && (
            <>
              <div style={{ ...rowStyle, marginTop: '6px' }}>
                {quality.issues?.length
                  ? issueLabels[quality.issues[0]] || 'Check the layout details'
                  : 'No major readability issues detected'}
              </div>
              <details className="layout-quality" aria-label="Layout readability details">
                <summary>Readability details</summary>
                {quality.issues?.length > 1 && (
                  <ul>
                    {quality.issues.slice(1).map((issue) => (
                      <li key={issue}>{issueLabels[issue] || issue}</li>
                    ))}
                  </ul>
                )}
                <dl>
                  <dt>Nodes overlapping</dt><dd>{percent(quality.node_overlap)}</dd>
                  <dt>Edge crossings</dt>
                  <dd>{formatValue(quality.crossings)}{quality.crossings_sampled ? ' (estimated)' : ''}</dd>
                  {quality.core_extent != null && (
                    <><dt>Central area used</dt><dd>{percent(quality.core_extent)}</dd></>
                  )}
                  {quality.edge_length_cv != null && (
                    <><dt>Edge length variation</dt><dd>{formatValue(quality.edge_length_cv)}</dd></>
                  )}
                  <dt>Shape stretch</dt><dd>{formatValue(quality.aspect)}×</dd>
                </dl>
                <p>Use these measures to compare layouts of this network.</p>
              </details>
            </>
          )}
        </div>
      )}
    </details>
  );
};

export default LegendPanel;
