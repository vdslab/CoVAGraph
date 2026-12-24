/**
 * Turn lifecycle.
 *
 * A turn is one POST that the backend answers 202 to, followed by SSE events
 * until a terminal one (message / message_complete / error). Everything that
 * is only true *during* a turn is set and cleared here, in one place, so a
 * mid-turn event like render_update can never half-end the turn.
 *
 * Only a terminal event, or a resync that finds the reply already stored,
 * may call endTurn() (ADR 0037).
 */
const IDLE_TURN = {
  thinkingMessage: null,
  progressSteps: [],
  runningTool: null,
  toolWaiting: false,
  pendingToolExecutions: [],
  interruptedMessageId: null,
  isImportTurn: false,
};

// The turn's streamed reply stops streaming with it. One left flagged after an
// agent_error was picked up by the next turn's first chunk and appended to.
const stopStreaming = (messages) => (messages.some((m) => m.isStreaming)
  ? messages.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m))
  : messages);

const closedTurn = (state) => {
  const cutOff = state.messages.find(
    (m) => m.id === state.streamingMessageId && m.isStreaming,
  );
  return {
    ...IDLE_TURN,
    isLoading: false,
    streamingMessageId: null,
    // A reply cut off by agent_error: the stored error reply that follows in
    // message_complete replaces it (streamingSlice), but no chunk extends it.
    interruptedMessageId: cutOff ? cutOff.id : null,
    messages: stopStreaming(state.messages),
    turnSeq: state.turnSeq + 1,
  };
};

export const createTurnSlice = (set, get) => ({
  isLoading: false,
  thinkingMessage: null,
  runningTool: null,
  // The tool (or a tuning panel's re-run) is queued behind other calculations.
  toolWaiting: false,
  // Backend pipeline steps for the turn in progress. Kept apart from
  // thinkingMessage on purpose: these are our labels, not model reasoning.
  progressSteps: [],
  // The turn in progress loads a network rather than answering a message.
  isImportTurn: false,
  // Bumped whenever a turn begins, ends or is abandoned, so async work that
  // awaited across one (a resync) can tell the turn it saw is gone.
  turnSeq: 0,

  beginTurn: () => set((state) => ({
    ...IDLE_TURN, isLoading: true, turnSeq: state.turnSeq + 1,
  })),

  endTurn: () => {
    const wasImport = get().isImportTurn;
    set(closedTurn);
    if (wasImport) get().failQueuedWithoutNetwork();
    // A message the user wrote while this turn was running goes out now.
    get().dispatchQueued();
  },

  // Drop the turn without finishing it: the chat it belonged to is no longer
  // open, so nothing it queued may go out and none of its events will arrive.
  abandonTurn: () => set(closedTurn),

  // A new running step implicitly finishes the previous one, so the backend
  // only has to name what it is starting. Mid-turn setters never touch
  // isLoading: a late event after endTurn must not reopen the turn.
  setProgress: ({ label, status }) => set((state) => {
    const steps = state.progressSteps.map((step) => ({ ...step, status: 'done' }));
    const existing = steps.findIndex((step) => step.label === label);
    if (existing !== -1) {
      steps[existing].status = status;
      return { progressSteps: steps };
    }
    return { progressSteps: [...steps, { label, status }] };
  }),

  setThinkingMessage: (message) => set({ thinkingMessage: message }),
  appendThinkingMessage: (chunk) => set((state) => ({
    thinkingMessage: (state.thinkingMessage || '') + chunk,
  })),
  // A tool that starts or ends is not waiting, even if the event saying so was lost.
  setRunningTool: (tool) => set({ runningTool: tool, toolWaiting: false }),
  setToolWaiting: (toolWaiting) => set({ toolWaiting }),
});
