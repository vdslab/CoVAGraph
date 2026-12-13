import { describe, it, expect } from 'vitest';
import { canCaptureGraph, captureGraph, extensionOf, registerGraphExporter } from '../utils/graphImage';

describe('graphImage', () => {
  it('captures nothing while no canvas is registered', async () => {
    expect(canCaptureGraph()).toBe(false);
    expect(await captureGraph()).toBeNull();
  });

  it('unregisters only its own exporter', () => {
    const first = registerGraphExporter(() => null);
    const second = registerGraphExporter(() => null);
    first();
    expect(canCaptureGraph()).toBe(true);
    second();
    expect(canCaptureGraph()).toBe(false);
  });

  it('names the file after the type the browser produced', () => {
    expect(extensionOf(new Blob([], { type: 'image/webp' }))).toBe('webp');
    expect(extensionOf(new Blob([], { type: 'image/png' }))).toBe('png');
  });
});
