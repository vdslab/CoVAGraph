import { act, createEvent, fireEvent, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useFileDrop } from '../hooks/useFileDrop';
import { useNetworkImport } from '../hooks/useNetworkImport';
import { useChatStore } from '../stores/chatStore';

const graphml = new File(['<graphml/>'], 'a.graphml');
const transfer = (files) => ({ dataTransfer: { types: ['Files'], files } });

describe('useFileDrop', () => {
  it('reports the drag and hands over the dropped files', () => {
    const onFiles = vi.fn();
    const { result } = renderHook(() => useFileDrop(true, onFiles));

    fireEvent.dragOver(document.body, transfer([]));
    expect(result.current).toBe(true);
    fireEvent.drop(document.body, transfer([graphml]));
    expect(result.current).toBe(false);
    expect(onFiles).toHaveBeenCalledWith([graphml]);
  });

  it('refuses a drop while disabled without letting the browser open the file', () => {
    const onFiles = vi.fn();
    const { result } = renderHook(() => useFileDrop(false, onFiles));

    const over = createEvent.dragOver(document.body, transfer([]));
    fireEvent(document.body, over);
    expect(over.defaultPrevented).toBe(true);
    expect(result.current).toBe(false);
    const drop = createEvent.drop(document.body, transfer([graphml]));
    fireEvent(document.body, drop);
    expect(drop.defaultPrevented).toBe(true);
    expect(onFiles).not.toHaveBeenCalled();
  });

  it('leaves dragged text alone', () => {
    const { result } = renderHook(() => useFileDrop(true, vi.fn()));
    const over = createEvent.dragOver(document.body, { dataTransfer: { types: ['text/plain'], files: [] } });
    fireEvent(document.body, over);
    expect(over.defaultPrevented).toBe(false);
    expect(result.current).toBe(false);
  });
});

describe('dropping onto the network import', () => {
  const uploadNetwork = vi.fn();
  beforeEach(() => {
    uploadNetwork.mockReset().mockResolvedValue(undefined);
    useChatStore.setState({ uploadNetwork });
  });

  it('uploads one GraphML file', async () => {
    const { result } = renderHook(() => useNetworkImport(7, false));
    await act(async () => result.current.handleFileDrop([graphml]));
    expect(uploadNetwork).toHaveBeenCalledWith(7, graphml);
    expect(result.current.dropError).toBeNull();
  });

  it.each([
    ['several files', [graphml, graphml], 'Drop one file at a time.'],
    ['another type', [new File([''], 'a.csv')], 'Only .graphml or .xml files can be uploaded.'],
  ])('refuses %s with a reason', async (_, files, reason) => {
    const { result } = renderHook(() => useNetworkImport(7, false));
    await act(async () => result.current.handleFileDrop(files));
    expect(uploadNetwork).not.toHaveBeenCalled();
    expect(result.current.dropError).toBe(reason);
  });
});
