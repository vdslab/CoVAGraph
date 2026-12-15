/**
 * Pictures of the main canvas (ADR 0064): the whole drawing, unzoomed, as
 * PNG or WebP. NetworkGraph registers how to copy what it draws; the version
 * store and the toolbar ask for a picture through here.
 */

import { prepareGraphLegend } from './drawGraphLegend';

export const IMAGE_FORMATS = {
  png: { type: 'image/png', extension: 'png', label: 'PNG' },
  webp: { type: 'image/webp', extension: 'webp', label: 'WebP' },
};

// A version's picture is looked at in a popup; a download is kept.
export const VERSION_IMAGE_WIDTH = 1200;
export const DOWNLOAD_IMAGE_WIDTH = 2400;
const WEBP_QUALITY = 0.85;
const BACKGROUND = '#ffffff';

let exporter = null;

/**
 * Set the function that returns the drawing as standalone SVG markup:
 * `(width) => ({ svg, width, height }) | null`. Returns an unregister call.
 */
export function registerGraphExporter(fn) {
  exporter = fn;
  return () => {
    if (exporter === fn) exporter = null;
  };
}

export const canCaptureGraph = () => exporter !== null;

const loadImage = (url) => new Promise((resolve, reject) => {
  const image = new Image();
  image.onload = () => resolve(image);
  image.onerror = () => reject(new Error('The drawing could not be rasterized'));
  image.src = url;
});

const toBlob = (canvas, type, quality) => new Promise((resolve) => {
  canvas.toBlob(resolve, type, quality);
});

/**
 * The whole drawing as an image Blob, or null when nothing is drawn.
 * A browser that cannot encode WebP returns PNG; check `blob.type`.
 */
export async function captureGraph({ format = 'png', width = DOWNLOAD_IMAGE_WIDTH, legend } = {}) {
  const drawing = exporter?.(width);
  if (!drawing) return null;
  const url = URL.createObjectURL(new Blob([drawing.svg], { type: 'image/svg+xml' }));
  try {
    const image = await loadImage(url);
    const canvas = document.createElement('canvas');
    canvas.width = drawing.width;
    const context = canvas.getContext('2d');
    const footer = prepareGraphLegend(context, legend, drawing.width);
    canvas.height = drawing.height + (footer?.height ?? 0);
    context.fillStyle = BACKGROUND;
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, drawing.width, drawing.height);
    footer?.draw(context, drawing.height);
    const { type } = IMAGE_FORMATS[format] ?? IMAGE_FORMATS.png;
    return await toBlob(canvas, type, type === 'image/webp' ? WEBP_QUALITY : undefined);
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Save a Blob under `name` through the browser's download. */
export function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/** The extension a Blob's actual type calls for. */
export const extensionOf = (blob) => (blob?.type === 'image/webp' ? 'webp' : 'png');
