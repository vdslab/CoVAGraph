import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';

vi.mock('../services/api', () => ({
  listViewVersions: vi.fn(),
  getViewVersionThumbnail: vi.fn(),
  putViewVersionImage: vi.fn(),
  restoreViewVersion: vi.fn(),
  viewVersionImageUrl: (chatId, n) => `/api/chat/${chatId}/view-versions/${n}/image`,
}));
vi.mock('../utils/graphImage', async (original) => ({
  ...(await original()),
  captureGraph: vi.fn(),
}));

import * as api from '../services/api';
import { captureGraph } from '../utils/graphImage';
import { useViewVersionStore } from '../stores/viewVersionStore';
import ViewThumbnail from '../components/chat/ViewThumbnail';
import { setLanguage } from '../i18n';

const versions = (hasImage) => [
  { number: 1, has_image: true },
  { number: 2, has_image: hasImage },
];

// These cases read the Japanese screens.
beforeEach(() => setLanguage('ja'));

describe('version pictures (ADR 0064)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
    useViewVersionStore.setState({ chatId: null, versions: [], thumbnails: {}, capturing: null });
  });

  it('sends a picture of the canvas for the latest version without one', async () => {
    const blob = new Blob(['x'], { type: 'image/webp' });
    api.listViewVersions.mockResolvedValue({ data: versions(false) });
    api.putViewVersionImage.mockResolvedValue({ data: { has_image: true } });
    captureGraph.mockResolvedValue(blob);

    await useViewVersionStore.getState().load(7);
    await vi.runAllTimersAsync();

    expect(captureGraph).toHaveBeenCalledWith(expect.objectContaining({ format: 'webp' }));
    expect(api.putViewVersionImage).toHaveBeenCalledWith(7, 2, blob);
    expect(useViewVersionStore.getState().versions.at(-1).has_image).toBe(true);
  });

  it('does not claim a picture the server dropped for a newer version', async () => {
    api.listViewVersions.mockResolvedValue({ data: versions(false) });
    api.putViewVersionImage.mockResolvedValue({ data: { has_image: false } });
    captureGraph.mockResolvedValue(new Blob(['x'], { type: 'image/webp' }));

    await useViewVersionStore.getState().load(7);
    await vi.runAllTimersAsync();

    expect(api.putViewVersionImage).toHaveBeenCalledTimes(1);
    expect(useViewVersionStore.getState().versions.at(-1).has_image).toBe(false);
  });

  it('leaves a version that already has a picture alone', async () => {
    api.listViewVersions.mockResolvedValue({ data: versions(true) });
    await useViewVersionStore.getState().load(7);
    await vi.runAllTimersAsync();
    expect(captureGraph).not.toHaveBeenCalled();
  });

  it('sends nothing when nothing is drawn', async () => {
    api.listViewVersions.mockResolvedValue({ data: versions(false) });
    captureGraph.mockResolvedValue(null);
    await useViewVersionStore.getState().load(7);
    await vi.runAllTimersAsync();
    expect(api.putViewVersionImage).not.toHaveBeenCalled();
  });
});

describe('ViewThumbnail', () => {
  const thumbnail = { nodes: [[0, 0, '#111', 0], [10, 10, '#222', 1]], edges: [[0, 1]], total_nodes: 3393 };

  it('shows the picture when the version has one', () => {
    render(<ViewThumbnail thumbnail={null} image="/img" label="View v2" />);
    expect(screen.getByRole('img', { name: 'View v2' }).tagName).toBe('IMG');
  });

  it('says how many of all nodes a drawn thumbnail shows', () => {
    render(<ViewThumbnail thumbnail={thumbnail} label="表示 v1" japanese />);
    expect(screen.getByText('3393 ノード中 2 を表示')).toBeInTheDocument();
  });
});
