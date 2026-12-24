import { create } from 'zustand';
import {
  getViewVersionThumbnail,
  listViewVersions,
  putViewVersionImage,
  restoreViewVersion,
} from '../services/api';
import { VERSION_IMAGE_WIDTH, captureGraph } from '../utils/graphImage';
import { useNetworkStore } from './networkStore';
import { translateMessage } from '../i18n';

// Lets the canvas finish drawing what the latest reply sent before the picture.
export const CAPTURE_DELAY_MS = 400;

/**
 * The displays this chat showed, numbered (ADR 0028). Shared by the restore
 * button on a reply and the conversation rail (ADR 0057).
 */
export const useViewVersionStore = create((set, get) => ({
  chatId: null,
  versions: [],
  thumbnails: {},
  restoring: null,
  // Counts restores: a tuning panel re-reads its values after one (ADR 0095).
  restoredCount: 0,
  error: '',

  load: async (chatId) => {
    if (!chatId) return;
    if (get().chatId !== chatId) set({ chatId, versions: [], thumbnails: {}, error: '' });
    try {
      const { data } = await listViewVersions(chatId);
      if (get().chatId === chatId) {
        set({ versions: data });
        get().captureLatest();
      }
    } catch {
      // The rail and buttons simply do not appear; the chat still works.
    }
  },

  // The latest version is what the canvas shows: give it a picture once
  // (ADR 0064). Older versions without one keep the drawn thumbnail.
  capturing: null,
  captureLatest: async () => {
    const { chatId, versions, capturing } = get();
    const latest = versions.at(-1);
    if (!latest || latest.has_image) return;
    const key = `${chatId}:${latest.number}`;
    if (capturing === key) return;
    set({ capturing: key });
    try {
      await new Promise((resolve) => { setTimeout(resolve, CAPTURE_DELAY_MS); });
      if (get().chatId !== chatId || get().versions.at(-1)?.number !== latest.number) return;
      const blob = await captureGraph({ format: 'webp', width: VERSION_IMAGE_WIDTH });
      if (!blob) return;
      const { data } = await putViewVersionImage(chatId, latest.number, blob);
      // The server drops a picture that a newer version overtook on the way.
      if (!data.has_image || get().chatId !== chatId) return;
      set({
        versions: get().versions.map((v) => (
          v.number === latest.number ? { ...v, has_image: true } : v
        )),
      });
    } catch {
      // A version without a picture still shows its drawn thumbnail.
    } finally {
      if (get().capturing === key) set({ capturing: null });
    }
  },

  thumbnail: async (number) => {
    const { chatId, thumbnails } = get();
    if (thumbnails[number] !== undefined) return thumbnails[number];
    set({ thumbnails: { ...get().thumbnails, [number]: null } });
    try {
      const { data } = await getViewVersionThumbnail(chatId, number);
      set({ thumbnails: { ...get().thumbnails, [number]: data } });
      return data;
    } catch {
      const rest = { ...get().thumbnails };
      delete rest[number];
      set({ thumbnails: rest });
      return null;
    }
  },

  restore: async (number) => {
    const { chatId } = get();
    set({ restoring: number, error: '' });
    try {
      const { data } = await restoreViewVersion(chatId, number);
      if (data.visualization) useNetworkStore.getState().setNetworkData(data.visualization);
      set({ restoredCount: get().restoredCount + 1 });
      await get().load(chatId);
    } catch (failure) {
      set({ error: translateMessage(failure?.response?.data?.detail ?? 'Restore failed') });
    } finally {
      set({ restoring: null });
    }
  },
}));

/** The latest version each reply produced, by message id. */
export const versionsByMessage = (versions) => {
  const map = new Map();
  for (const version of versions) {
    if (version.message_id != null) map.set(version.message_id, version);
  }
  return map;
};
