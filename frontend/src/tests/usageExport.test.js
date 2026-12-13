import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('../services/api', () => ({
  exportChatUsage: vi.fn(() => Promise.resolve({ data: new Blob(['{}']) })),
  exportUserUsage: vi.fn(() => Promise.resolve({ data: new Blob(['{}']) })),
}));
vi.mock('../utils/graphImage', () => ({ downloadBlob: vi.fn() }));

import { exportChatUsage, exportUserUsage } from '../services/api';
import { downloadBlob } from '../utils/graphImage';
import { downloadUsageOnAltClick } from '../utils/usageExport';

const click = (altKey) => ({ altKey, preventDefault: vi.fn(), stopPropagation: vi.fn() });

describe('hidden usage download (ADR 0065)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('ignores a plain click', () => {
    expect(downloadUsageOnAltClick(click(false), 3)).toBe(false);
    expect(exportChatUsage).not.toHaveBeenCalled();
  });

  it('downloads one chat on Option-click of the badge', async () => {
    const event = click(true);
    expect(downloadUsageOnAltClick(event, 3)).toBe(true);
    expect(event.preventDefault).toHaveBeenCalled();
    await vi.waitFor(() => expect(downloadBlob).toHaveBeenCalledWith(expect.any(Blob), 'usage-chat3.json'));
  });

  it('downloads every chat without a chat id', async () => {
    downloadUsageOnAltClick(click(true));
    expect(exportUserUsage).toHaveBeenCalled();
    await vi.waitFor(() => expect(downloadBlob).toHaveBeenCalledWith(expect.any(Blob), 'usage-all.json'));
  });
});
