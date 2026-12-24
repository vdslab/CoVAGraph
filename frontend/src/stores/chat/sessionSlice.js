import {
  createChat,
  exportNetwork,
  getChat,
  getChatMessages,
  getChats,
  loadSampleNetwork,
  updateChat,
  uploadGraphML,
} from '../../services/api';
import { isUnsent } from '../../utils/chatInteraction';
import { carryRenderKeys } from '../../utils/messageKeys';
import { downloadBlob, filenameFromDisposition } from '../../utils/download';
import { useNetworkStore } from '../networkStore';

/**
 * The open chat: its identity, settings, stored history and network.
 *
 * Every fetch that resolves after the user switched chats is dropped: the
 * `get().chatId !== id` guards below are what keeps a slow response from one
 * chat from painting over another.
 */
export const createSessionSlice = (set, get) => {
  // Upload and sample load share one import pipeline: the POST is answered 202
  // and SSE completes the turn, so only a rejected request ends it here.
  const startImport = async (request, failureLabel) => {
    const chatId = get().chatId;
    get().beginTurn();
    set({ isImportTurn: true });
    try {
      await request();
    } catch (error) {
      console.error(failureLabel, error);
      // A turn in the chat opened since then is not this one to end.
      if (get().chatId === chatId) get().endTurn();
      throw error;
    }
  };

  return {
    chatId: null,
    chatName: null,
    // Per-chat LLM provider/model pin (null means "use the default").
    chatProvider: null,
    // 'ui' or 'text': how questions and tuning panels are shown (ADR 0069).
    chatPresentation: 'ui',
    chatModel: null,

    /**
     * Open another chat. The turn running in the previous one, its streaming
     * state and its transcript stay behind: its stream is closed, so no
     * terminal event will end the turn here, and a message queued there was
     * written for that chat and must not be sent to this one.
     */
    setChatId: (id) => {
      if (get().chatId === id) return;
      get().abandonTurn();
      set({
        chatId: id, chatName: null, chatProvider: null, chatModel: null,
        chatPresentation: 'ui', messages: [],
      });
    },
    // Name assigned by the backend (chat_renamed SSE event).
    setChatName: (name) => set({ chatName: name }),

    fetchChats: async () => {
      const res = await getChats();
      return res.data;
    },

    /** Load a chat's details and put its network on the canvas. */
    fetchChat: async (chatId) => {
      const res = await getChat(chatId);
      if (get().chatId !== chatId) return;

      const network = useNetworkStore.getState();
      if (res.data.network) network.setNetworkData(res.data.network);
      else network.reset();
      if (res.data.network_id) network.setNetworkId(res.data.network_id);

      set({
        chatName: res.data.name ?? null,
        chatProvider: res.data.provider ?? null,
        chatModel: res.data.model ?? null,
        chatPresentation: res.data.presentation_mode ?? 'ui',
      });
      return res.data;
    },

    // `presentationMode` is set only by the experimenter's URL (ADR 0069).
    createChat: async (name, { presentationMode } = {}) => {
      const res = await createChat(name, undefined, undefined, presentationMode);
      get().setChatId(res.data.id);
      set({
        chatName: res.data.name ?? null,
        chatPresentation: res.data.presentation_mode ?? 'ui',
      });
      useNetworkStore.getState().setNetworkId(res.data.network_id);
      return res.data;
    },

    // The backend marks any name sent from here as user-chosen, so auto-naming
    // (upload filename / generated title) stops touching this chat.
    renameChat: async (chatId, name) => {
      const res = await updateChat(chatId, { name });
      if (get().chatId === chatId) set({ chatName: res.data.name ?? null });
      return res.data;
    },

    // Pin (or clear, with null) this chat's provider/model.
    updateChatSettings: async (chatId, { provider, model }) => {
      const res = await updateChat(chatId, { provider, model });
      set({ chatProvider: res.data.provider ?? null, chatModel: res.data.model ?? null });
      return res.data;
    },

    fetchMessages: async (chatId = null) => {
      const id = chatId || get().chatId;
      if (!id) return;

      const res = await getChatMessages(id);
      if (get().chatId !== id) return;

      // A message queued while the chat was loading is not stored yet.
      set((state) => ({
        messages: [
          ...carryRenderKeys(state.messages, res.data),
          ...state.messages.filter((m) => m.status === 'queued'),
        ],
      }));
      // Usage is loaded on its own so a failure there never hides the messages.
      get().fetchChatUsage(id).catch((error) => {
        console.warn('Failed to load chat usage:', error);
      });
      return res.data;
    },

    /**
     * Catch up with what the backend stored while the stream was down.
     *
     * Events sent while the connection was lost (a sleeping laptop, a network
     * switch, a stream that died unnoticed in a background tab) are gone, so
     * the stored messages are the only record of them. A turn whose reply is
     * already stored has ended even though its terminal event never arrived;
     * one still running is left alone, since its remaining events and the full
     * reply in message_complete will still come over the new connection.
     */
    resyncMessages: async () => {
      const id = get().chatId;
      if (!id) return;
      const turnSeq = get().turnSeq;

      const res = await getChatMessages(id);
      if (get().chatId !== id) return;
      // A turn ended or began while the request was out (a terminal event,
      // then a queued message dispatched): this snapshot predates it.
      if (get().turnSeq !== turnSeq) return;

      const stored = res.data || [];
      // A message still being posted is not stored yet, so the stored list
      // cannot say whether its turn has finished.
      const posting = get().messages.some((m) => m.status === 'sending');
      const turnFinished = !posting && stored.length > 0 && stored.at(-1).role !== 'user';
      if (get().isLoading && !turnFinished) return;

      // Messages the backend has not seen yet stay on screen.
      const local = get().messages.filter((m) => isUnsent(m) || m.status === 'sending');
      set({ messages: [...carryRenderKeys(get().messages, stored), ...local] });
      if (get().isLoading) get().endTurn();
      get().refreshUsage();
    },

    uploadNetwork: (chatId, file) => startImport(
      () => uploadGraphML(chatId, file), 'Failed to upload network:',
    ),

    loadSampleNetwork: (chatId, sampleId) => startImport(
      () => loadSampleNetwork(chatId, sampleId), 'Failed to load sample network:',
    ),

    exportNetworkAsGraphML: async (chatId = null) => {
      const id = chatId || get().chatId;
      if (!id) return;

      const response = await exportNetwork(id);
      // Prefer the server's filename: it names the network actually exported,
      // which is a subgraph when one is selected.
      const filename = filenameFromDisposition(
        response.headers?.['content-disposition'], `network_${id}.graphml`,
      );
      downloadBlob(new Blob([response.data], { type: 'application/graphml+xml' }), filename);
    },
  };
};
