import { useEffect, useRef, memo, useState } from 'react';
import * as d3 from 'd3';
import {
  DEFAULT_LABEL_PX,
  SCALE_EXTENT,
  labelCandidates,
  labelText,
  placeLabels,
  viewportTransform,
} from '../utils/graphView';
import { registerGraphExporter } from '../utils/graphImage';
import { t } from '../i18n';

// Edges are drawn translucent so dense regions read as density; a highlighted
// edge is the exception the user is meant to see.
const EDGE_OPACITY = 0.3;
const HIGHLIGHT_EDGE_OPACITY = 0.9;
const DEFAULT_NODE_SIZE = 5;
// Fallback extent when coordinates are missing; the backend normalizes real
// layouts to [-1000, 1000].
const FALLBACK_EXTENT = [-500, 500];
const VIEW_PADDING = 0.1;
const VIEWPORT_ANIMATION_MS = 600;

// `size` is an area, not a radius: pi * r^2 = size * 10.
// The backend measures overlap with the same formula
// (layout_quality.radius_from_size); keep the two in sync.
const nodeRadius = (d) => Math.sqrt((d.size || DEFAULT_NODE_SIZE) * 10 / Math.PI);

// `undefined` means fully opaque; an explicit value (dimming) wins.
const opacityOf = (d) => (d.opacity !== undefined ? d.opacity : 1);

// d3 replaces a link's endpoint ids with node objects once it has seen them.
const endpointId = (end) => (typeof end === 'object' ? end.id : end);

const linkKey = (d, i) => d.id ?? d.edge_id ?? JSON.stringify([endpointId(d.source), endpointId(d.target), i]);

const byHighlight = (a, b) => Number(Boolean(a.highlighted)) - Number(Boolean(b.highlighted));

/** The viewBox that frames every node with padding on each side. */
const contentBox = (nodes) => {
  const [xMin = FALLBACK_EXTENT[0], xMax = FALLBACK_EXTENT[1]] = d3.extent(nodes, (d) => d.x);
  const [yMin = FALLBACK_EXTENT[0], yMax = FALLBACK_EXTENT[1]] = d3.extent(nodes, (d) => d.y);
  const contentWidth = xMax - xMin || 1000;
  const contentHeight = yMax - yMin || 1000;
  const padding = Math.max(contentWidth, contentHeight) * VIEW_PADDING;
  return {
    x: xMin - padding,
    y: yMin - padding,
    width: contentWidth + 2 * padding,
    height: contentHeight + 2 * padding,
  };
};

const NetworkGraph = memo(({
  nodes,
  links,
  showLabels = false,
  labelStyle = null,
  viewport = null,
  onNodeClick,
  onBackgroundClick,
}) => {
  const svgRef = useRef(null);
  const containerRef = useRef(null);
  const [dimensions, setDimensions] = useState({ width: 0, height: 0 });

  // Keep refs for callbacks to avoid re-triggering the effect
  const onNodeClickRef = useRef(onNodeClick);
  const onBackgroundClickRef = useRef(onBackgroundClick);

  // Persist the user's pan/zoom across rebuilds (render_update events,
  // label toggle, resize) so the view doesn't snap back to default.
  const zoomTransformRef = useRef(d3.zoomIdentity);
  // A viewport instruction applies once; later renders keep the user's view.
  const appliedViewportRef = useRef(null);
  // Where an in-flight viewport animation is heading. A rebuild (the agent's
  // next render often arrives within the animation) must land there rather
  // than freeze the camera halfway.
  const viewportTargetRef = useRef(null);

  useEffect(() => {
    onNodeClickRef.current = onNodeClick;
    onBackgroundClickRef.current = onBackgroundClick;
  }, [onNodeClick, onBackgroundClick]);

  // Handle resizing
  useEffect(() => {
    if (!containerRef.current) return;

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setDimensions({
          width: entry.contentRect.width,
          height: entry.contentRect.height
        });
      }
    });

    resizeObserver.observe(containerRef.current);

    return () => {
      resizeObserver.disconnect();
    };
  }, []);

  useEffect(() => {
    const svg = d3.select(svgRef.current);
    
    // Explicit clean up of listeners before clearing content
    svg.on("click", null);
    svg.on(".zoom", null);
    
    if (!nodes.length) {
      svg.selectAll("g.graph-content").remove();
      return;
    }

    // The observer's size, or the element's own before the first observation.
    const width = dimensions.width || svgRef.current?.clientWidth || 0;
    const height = dimensions.height || svgRef.current?.clientHeight || 0;

    if (width === 0 || height === 0) return; // Wait for dimensions

    svg.on("click", (event) => onBackgroundClickRef.current?.(event));

    const nodeMap = new Map(nodes.map((n) => [n.id, n]));
    const coord = (end, axis) => nodeMap.get(endpointId(end))?.[axis] ?? 0;

    const box = contentBox(nodes);
    svg.attr("viewBox", `${box.x} ${box.y} ${box.width} ${box.height}`)
       .attr("preserveAspectRatio", "xMidYMid meet");

    // Group for zoomable content
    const g = svg.selectAll("g.graph-content").data([null]).join("g")
      .attr("class", "graph-content");
    // viewBox units per screen pixel ("meet" scales by the tighter axis).
    const unitsPerPx = Math.max(box.width / width, box.height / height);

    // Highlighted elements are drawn last so they sit on top.
    const orderedLinks = [...links].sort(byHighlight);
    const orderedNodes = [...nodes].sort(byHighlight);

    // Links
    g.selectAll("g.graph-links").data([null]).join("g")
      .attr("class", "graph-links")
      .selectAll("line")
      .data(orderedLinks, linkKey)
      .join("line")
      .attr("x1", (d) => coord(d.source, 'x'))
      .attr("y1", (d) => coord(d.source, 'y'))
      .attr("x2", (d) => coord(d.target, 'x'))
      .attr("y2", (d) => coord(d.target, 'y'))
      .attr("stroke", d => d.color || "#999")
      .attr("stroke-opacity", d => (
        d.highlighted
          ? HIGHLIGHT_EDGE_OPACITY
          // base_opacity: the user's edge opacity (ADR 0029); opacity: dimming.
          : (d.base_opacity ?? EDGE_OPACITY) * opacityOf(d)
      ))
      .attr("stroke-width", d => (d.highlighted ? Math.max(d.width || 1, 2) : d.width || 1));

    // Nodes
    const nodeGroup = g.selectAll("g.graph-nodes").data([null]).join("g")
      .attr("class", "graph-nodes")
      .selectAll("g")
      .data(orderedNodes, d => d.id)
      .join(enter => {
        const group = enter.append("g");
        group.append("circle");
        group.append("title");
        return group;
      })
      .order()
      .attr("transform", d => `translate(${d.x},${d.y})`)
      .attr("role", "button")
      .attr("tabindex", 0)
      .attr("aria-label", d => t('Node {name}', { name: d.label ?? d.id }))
      .on("keydown", (event, d) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onNodeClickRef.current?.(d);
        }
      })
      .style("cursor", "pointer") // Indicate clickable
      .on("click", (event, d) => {
        event.stopPropagation(); // not a background click
        onNodeClickRef.current?.(d);
      });

    nodeGroup.select("circle")
      .attr("r", nodeRadius)
      .attr("fill", d => d.color || "#69b3a2")
      .attr("opacity", opacityOf)
      .attr("stroke", d => (d.highlighted ? "#1f1f1f" : null))
      .attr("stroke-width", d => (d.highlighted ? 1.5 : null))
      .attr("vector-effect", "non-scaling-stroke");

    nodeGroup.select("title")
      .text(d => d.label);

    // Labels: a separate top layer so no node covers a label. Their size is
    // fixed in screen pixels, and overlapping ones are thinned per zoom level.
    const fontPx = labelStyle?.font_size || DEFAULT_LABEL_PX;
    const maxLength = labelStyle?.max_length;
    const candidates = labelCandidates(nodes, { showLabels });
    const labels = g.selectAll("g.graph-labels").data([null]).join("g")
      .attr("class", "graph-labels")
      .style("pointer-events", "none")
      .selectAll("text")
      .data(candidates, d => d.id)
      .join("text")
      .text(d => labelText(d.label, maxLength))
      .attr("text-anchor", "middle")
      .attr("fill", "#222")
      .attr("stroke", "#fff")
      .attr("stroke-linejoin", "round")
      .attr("paint-order", "stroke")
      .attr("opacity", d => (d.opacity !== undefined ? Math.max(d.opacity, 0.35) : 1)); // labels stay legible when dimmed

    let frame = null;
    const layoutLabels = (transform) => {
      const k = transform.k;
      const unit = unitsPerPx / k; // user units per screen pixel at this zoom
      const visible = placeLabels(
        candidates,
        d => [(k * d.x + transform.x) / unitsPerPx, (k * (d.y - nodeRadius(d)) + transform.y) / unitsPerPx],
        { fontPx, maxLength },
      );
      labels
        .attr("x", d => d.x)
        .attr("y", d => d.y - nodeRadius(d) - 3 * unit)
        .attr("font-size", fontPx * unit)
        .attr("stroke-width", 3 * unit)
        .attr("display", d => (visible.has(d.id) ? null : "none"));
    };

    // Zoom and pan
    const zoom = d3.zoom()
      .scaleExtent(SCALE_EXTENT)
      .on("zoom", (event) => {
        zoomTransformRef.current = event.transform;
        g.attr("transform", event.transform);
        if (frame) cancelAnimationFrame(frame);
        frame = requestAnimationFrame(() => layoutLabels(event.transform));
      });

    // A picture is the whole drawing, unzoomed, `outWidth` pixels wide
    // (ADR 0064): the same elements, with labels thinned for that size.
    const unregisterExporter = registerGraphExporter((outWidth) => {
      const source = svgRef.current;
      if (!source) return null;
      const outHeight = Math.max(1, Math.round((outWidth * box.height) / box.width));
      const unit = box.width / outWidth; // user units per output pixel
      const copy = source.cloneNode(true);
      copy.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
      copy.setAttribute('width', String(outWidth));
      copy.setAttribute('height', String(outHeight));
      copy.removeAttribute('style');
      copy.querySelector('g.graph-content')?.removeAttribute('transform');
      const visible = placeLabels(
        candidates,
        (d) => [d.x / unit, (d.y - nodeRadius(d)) / unit],
        { fontPx, maxLength },
      );
      const originals = source.querySelectorAll('g.graph-labels text');
      const copies = copy.querySelectorAll('g.graph-labels text');
      originals.forEach((original, i) => {
        const d = d3.select(original).datum();
        const text = copies[i];
        if (!d || !text) return;
        text.setAttribute('y', String(d.y - nodeRadius(d) - 3 * unit));
        text.setAttribute('font-size', String(fontPx * unit));
        text.setAttribute('stroke-width', String(3 * unit));
        text.setAttribute('font-family', getComputedStyle(source).fontFamily || 'sans-serif');
        if (visible.has(d.id)) text.removeAttribute('display');
        else text.setAttribute('display', 'none');
      });
      return {
        svg: new XMLSerializer().serializeToString(copy),
        width: outWidth,
        height: outHeight,
      };
    });

    svg.call(zoom);
    // Restore the previous pan/zoom instead of resetting to identity.
    svg.call(zoom.transform, zoomTransformRef.current);
    layoutLabels(zoomTransformRef.current);

    // A new viewport instruction moves the camera once.
    if (viewport?.nonce && viewport.nonce !== appliedViewportRef.current) {
      appliedViewportRef.current = viewport.nonce;
      const target = viewportTransform(viewport, nodes, box);
      if (target) {
        const end = d3.zoomIdentity.translate(target.x, target.y).scale(target.k);
        viewportTargetRef.current = end;
        svg.transition()
          .duration(VIEWPORT_ANIMATION_MS)
          .call(zoom.transform, end)
          .on("end", () => { viewportTargetRef.current = null; });
      }
    }
    
    // Cleanup before this effect runs again, and on unmount
    return () => {
      unregisterExporter();
      if (frame) cancelAnimationFrame(frame);
      svg.interrupt();
      if (viewportTargetRef.current) {
        zoomTransformRef.current = viewportTargetRef.current;
        viewportTargetRef.current = null;
      }
      svg.on("click", null);
      svg.on(".zoom", null);
    };

  }, [nodes, links, showLabels, labelStyle, viewport, dimensions]); // Callbacks are read through refs, so they are not dependencies

  return (
    <div
      ref={containerRef}
      data-testid="network-graph"
      style={{ width: '100%', height: '100%', position: 'relative' }}
    >
      <svg ref={svgRef} role="group" aria-label={t('Network graph')} style={{ width: '100%', height: '100%', display: 'block' }}></svg>
    </div>
  );
});

NetworkGraph.displayName = 'NetworkGraph';

export default NetworkGraph;
