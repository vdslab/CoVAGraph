import { applyParameterTuning } from '../services/api';
import { useNetworkStore } from './networkStore';
import { useViewVersionStore } from './viewVersionStore';

/**
 * Apply new values to adjustable fields, as the panel's Apply does (ADR 0016),
 * and draw the result. The panel and the WebMCP tools both call this, so the
 * two cannot drift apart (ADR 0076). Returns the server's answer; throws on a
 * rejected apply.
 */
export const applyTuning = async (tuning, changed, { sentVia = null } = {}) => {
  const { data } = await applyParameterTuning(tuning.chat_id, tuning.id, changed, sentVia);
  if (data.visualization) useNetworkStore.getState().setNetworkData(data.visualization);
  // An apply records a version (ADR 0028); it gets its picture now.
  const versionStore = useViewVersionStore.getState();
  versionStore.load(versionStore.chatId);
  return data;
};
