import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import * as api from '../services/api';

vi.mock('../services/api');

const state = () => useChatStore.getState();
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe('chatStore sending', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getApiErrorMessage.mockImplementation((error) => error.message);
    useChatStore.setState({
      chatId: 1,
      messages: [],
      isLoading: false,
      thinkingMessage: null,
      progressSteps: [],
      runningTool: null,
      streamingMessageId: null,
    });
    api.processMessage.mockResolvedValue({ status: 202 });
  });

  it('shows the message before the request resolves', async () => {
    let release;
    api.processMessage.mockReturnValue(new Promise((r) => { release = r; }));

    state().sendMessage('hello');

    expect(state().messages).toHaveLength(1);
    expect(state().messages[0]).toMatchObject({ role: 'user', content: 'hello' });
    expect(state().isLoading).toBe(true);

    release({});
    await flush();
    expect(state().messages[0].status).toBe('sent');
  });

  it('queues a message sent while a turn is running instead of refusing it', async () => {
    await state().sendMessage('first');
    expect(state().isLoading).toBe(true);

    await state().sendMessage('second');

    expect(api.processMessage).toHaveBeenCalledTimes(1);
    expect(state().messages.map((m) => m.status)).toEqual(['sent', 'queued']);
  });

  it('sends the queued message when the turn ends', async () => {
    await state().sendMessage('first');
    await state().sendMessage('second');

    state().endTurn();
    await flush();

    expect(api.processMessage).toHaveBeenCalledTimes(2);
    expect(api.processMessage).toHaveBeenLastCalledWith(1, 'second');
    expect(state().messages[1].status).toBe('sent');
  });

  describe('when the turn ends with a question (ADR 0039)', () => {
    const question = {
      id: 7,
      role: 'assistant',
      content: '::tool-execution{index="0"}',
      tool_executions: [{
        tool_name: 'ask_user',
        result: { input_request: { id: 'q1', question: 'どれにしますか？', fields: [] } },
      }],
    };

    const endWithQuestion = async () => {
      await state().sendMessage('first');
      await state().sendMessage('written during the turn');
      useChatStore.setState((s) => ({ messages: [...s.messages, question] }));
      state().endTurn();
      await flush();
    };

    it('holds a message queued before the question arrived', async () => {
      await endWithQuestion();

      expect(api.processMessage).toHaveBeenCalledTimes(1);
      expect(state().messages[1].status).toBe('held');
    });

    it('sends a held message as a new request, after the question', async () => {
      await endWithQuestion();
      const held = state().messages[1];

      state().releaseHeld(held.localId);
      await flush();

      expect(api.processMessage).toHaveBeenLastCalledWith(1, 'written during the turn');
      expect(state().messages.at(-1)).toMatchObject({ localId: held.localId, status: 'sent' });
    });

    it('sends a held message as an answer when asked to', async () => {
      await endWithQuestion();

      state().releaseHeld(state().messages[1].localId, { asAnswer: true });
      await flush();

      expect(api.processMessage).toHaveBeenLastCalledWith(
        1, 'written during the turn', { input_request_id: 'q1' },
      );
    });

    it('discards a held message', async () => {
      await endWithQuestion();

      state().discardHeld(state().messages[1].localId);

      expect(state().messages.map((m) => m.content)).not.toContain('written during the turn');
    });
  });

  it('sends a free-text answer as a plain message once the question has closed', async () => {
    api.processMessage
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValueOnce({ status: 202 });

    await state().sendMessage('late answer', { input_request_id: 'q1' });
    await flush();

    expect(api.processMessage).toHaveBeenLastCalledWith(1, 'late answer');
    expect(state().messages[0].status).toBe('sent');
  });

  it('sends only one queued message per turn', async () => {
    await state().sendMessage('first');
    await state().sendMessage('second');
    await state().sendMessage('third');

    state().endTurn();
    await flush();

    expect(api.processMessage).toHaveBeenCalledTimes(2);
    expect(state().messages[2].status).toBe('queued');
  });

  it('marks a failed send and leaves the turn closed', async () => {
    api.processMessage.mockRejectedValue(new Error('offline'));

    await state().sendMessage('hello');

    expect(state().messages[0].status).toBe('failed');
    expect(state().isLoading).toBe(false);
  });

  it('resends a failed message on retry', async () => {
    api.processMessage.mockRejectedValueOnce(new Error('offline'));
    await state().sendMessage('hello');

    await state().retryMessage(state().messages[0]);

    expect(api.processMessage).toHaveBeenCalledTimes(2);
    expect(state().messages[0].status).toBe('sent');
  });

  it('clears every per-turn indicator when the turn ends', async () => {
    useChatStore.setState({
      isLoading: true,
      thinkingMessage: 'reasoning',
      progressSteps: [{ label: 'Importing', status: 'running' }],
      runningTool: { name: 'layout_spring' },
    });

    state().endTurn();

    expect(state()).toMatchObject({
      isLoading: false,
      thinkingMessage: null,
      progressSteps: [],
      runningTool: null,
    });
  });
});

describe('chatStore progress', () => {
  beforeEach(() => {
    useChatStore.setState({ progressSteps: [], isLoading: false });
  });

  it('finishes the previous step when a new one starts', () => {
    state().setProgress({ label: 'Importing', status: 'running' });
    state().setProgress({ label: 'Laying out', status: 'running' });

    expect(state().progressSteps).toEqual([
      { label: 'Importing', status: 'done' },
      { label: 'Laying out', status: 'running' },
    ]);
  });

  it('marks a step done in place rather than repeating it', () => {
    state().setProgress({ label: 'Importing', status: 'running' });
    state().setProgress({ label: 'Importing', status: 'done' });

    expect(state().progressSteps).toEqual([{ label: 'Importing', status: 'done' }]);
  });
});

describe('chatStore tool executions', () => {
  beforeEach(() => {
    useChatStore.setState({
      messages: [],
      streamingMessageId: null,
      pendingToolExecutions: [],
      thinkingMessage: null,
    });
  });

  it('keeps a tool result that finishes before the message exists', () => {
    // The agent often calls a tool without writing any text first, so the
    // assistant message it belongs to has not been created yet.
    state().addToolExecutionToStreamingMessage({ tool_name: 'layout_spring' });
    state().appendMessageChunk('\n\n<tool_execution_marker index="0"/>\n\n');

    const message = state().messages[0];
    expect(message.tool_executions).toEqual([{ tool_name: 'layout_spring' }]);
    expect(state().pendingToolExecutions).toEqual([]);
  });

  it('keeps a streamed reply\'s render key when it gets its stored id', () => {
    // A new key would remount the whole reply at the end of the turn and
    // move the scroll position (ADR 0061).
    state().appendMessageChunk('Working on it.');
    const key = state().messages[0].renderKey;
    state().finalizeStreamingMessage(321, 'Done.');

    expect(state().messages[0].id).toBe(321);
    expect(state().messages[0].renderKey).toBe(key);
  });

  it('appends to the message once one exists', () => {
    state().appendMessageChunk('Working on it.');
    state().addToolExecutionToStreamingMessage({ tool_name: 'layout_spring' });

    expect(state().messages[0].tool_executions).toHaveLength(1);
    expect(state().pendingToolExecutions).toEqual([]);
  });
});

describe('chatStore sample networks', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getApiErrorMessage.mockImplementation((error) => error.message);
    useChatStore.setState({
      sampleNetworks: [],
      sampleNetworksStatus: 'idle',
      sampleNetworksError: null,
      isLoading: false,
    });
  });

  it('loads the sample catalog from the backend', async () => {
    const samples = [{ id: 'karate-club', name: "Zachary's Karate Club" }];
    api.getSampleNetworks.mockResolvedValue({ data: samples });

    await state().fetchSampleNetworks();

    expect(api.getSampleNetworks).toHaveBeenCalledOnce();
    expect(state()).toMatchObject({
      sampleNetworks: samples,
      sampleNetworksStatus: 'success',
      sampleNetworksError: null,
    });
  });

  it('keeps the turn open after a sample request is accepted', async () => {
    api.loadSampleNetwork.mockResolvedValue({ status: 202 });

    await state().loadSampleNetwork(1, 'karate-club');

    expect(api.loadSampleNetwork).toHaveBeenCalledWith(1, 'karate-club');
    expect(state().isLoading).toBe(true);
  });

  it('closes the turn if a sample request fails', async () => {
    api.loadSampleNetwork.mockRejectedValue(new Error('offline'));

    await expect(state().loadSampleNetwork(1, 'karate-club')).rejects.toThrow('offline');

    expect(state().isLoading).toBe(false);
  });
});

describe('chatStore sending while the network loads', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useNetworkStore.getState().reset();
    useChatStore.setState({ chatId: 1, messages: [], isLoading: false, importing: false });
    api.processMessage.mockResolvedValue({ status: 202 });
    api.loadSampleNetwork.mockResolvedValue({ status: 202 });
  });

  it('keeps a queued message when the stored messages arrive', async () => {
    state().setImporting(true);
    await state().sendMessage('early');
    api.getChatMessages.mockResolvedValue({ data: [] });
    api.getChatUsage?.mockResolvedValue({ data: {} });
    await state().fetchMessages(1);
    expect(state().messages).toMatchObject([{ content: 'early', status: 'queued' }]);
    expect(api.processMessage).not.toHaveBeenCalled();
  });

  it('hands the message back when the import brings no network', async () => {
    state().setImporting(true);
    await state().loadSampleNetwork(1, 'karate-club');
    await state().sendMessage('early');
    state().addMessage({ id: 5, role: 'assistant', content: 'Import failed' });
    state().setImporting(false);
    await flush();
    expect(state().messages.find((m) => m.content === 'early').status).toBe('failed');
    expect(api.processMessage).not.toHaveBeenCalled();
  });
});

describe('chatStore finalizing a turn', () => {
  beforeEach(() => {
    useChatStore.setState({
      messages: [{ id: 1, role: 'user', content: 'hi' }],
      isLoading: true,
      streamingMessageId: null,
    });
  });

  it('shows a reply that arrives without any streamed chunk', () => {
    state().endTurn(); // agent_error ends the turn before message_complete
    state().finalizeStreamingMessage(42, 'I encountered an error: boom', []);

    expect(state().messages.at(-1)).toMatchObject({ id: 42, content: 'I encountered an error: boom' });
    expect(state().isLoading).toBe(false);
  });

  it('does not add the reply twice', () => {
    state().finalizeStreamingMessage(42, 'answer', []);
    state().finalizeStreamingMessage(42, 'answer', []);

    expect(state().messages.filter((m) => m.id === 42)).toHaveLength(1);
  });

  it('replaces the streamed message instead of changing it in place', () => {
    state().appendMessageChunk('partial');
    const streamed = state().messages.at(-1);

    state().finalizeStreamingMessage(42, 'full answer', []);

    expect(streamed).toMatchObject({ content: 'partial', isStreaming: true });
    expect(state().messages.at(-1)).toMatchObject({ id: 42, content: 'full answer', isStreaming: false });
  });

  it('does not stream the next turn into a reply cut off by an error', () => {
    state().appendMessageChunk('partial');
    state().endTurn(); // agent_error
    const failed = state().messages.at(-1);
    expect(failed.isStreaming).toBe(false);

    state().beginTurn();
    state().appendMessageChunk('new reply');

    expect(state().messages.at(-2)).toMatchObject({ id: failed.id, content: 'partial' });
    expect(state().messages.at(-1)).toMatchObject({ content: 'new reply', isStreaming: true });
  });

  it('replaces a reply cut off by an error with the stored error reply', () => {
    state().appendMessageChunk('partial');
    state().endTurn(); // agent_error, then message_complete follows
    state().finalizeStreamingMessage(42, 'I encountered an error: boom', []);

    expect(state().messages).toHaveLength(2);
    expect(state().messages.at(-1)).toMatchObject({
      id: 42, content: 'I encountered an error: boom', isStreaming: false,
    });
  });
});

describe('chatStore resync', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getChatUsage.mockResolvedValue({ data: {} });
    useChatStore.setState({
      chatId: 1,
      isLoading: true,
      streamingMessageId: null,
      messages: [
        { id: 'local-1', localId: 'local-1', role: 'user', content: 'q', status: 'sent' },
        { id: 'local-2', localId: 'local-2', role: 'user', content: 'next', status: 'queued' },
      ],
    });
  });

  it('ends a turn whose reply was stored while the stream was down', async () => {
    api.getChatMessages.mockResolvedValue({ data: [
      { id: 10, role: 'user', content: 'q' },
      { id: 11, role: 'model', content: 'answer' },
    ] });
    api.processMessage.mockResolvedValue({ status: 202 });

    await state().resyncMessages();

    expect(state().messages.map((m) => m.content)).toEqual(['q', 'answer', 'next']);
    // endTurn dispatched the queued message.
    expect(api.processMessage).toHaveBeenCalledWith(1, 'next');
  });

  it('leaves a turn that is still running alone', async () => {
    api.getChatMessages.mockResolvedValue({ data: [{ id: 10, role: 'user', content: 'q' }] });

    await state().resyncMessages();

    expect(state().isLoading).toBe(true);
    expect(state().messages.map((m) => m.id)).toEqual(['local-1', 'local-2']);
  });

  it('drops a snapshot taken before the turn ended and the next one began', async () => {
    let respond;
    api.getChatMessages.mockReturnValue(new Promise((r) => { respond = r; }));
    api.processMessage.mockResolvedValue({ status: 202 });

    const resync = state().resyncMessages();
    // The terminal event arrives while the request is out; the queued
    // message goes out and opens the next turn.
    state().finalizeStreamingMessage(11, 'answer');
    await flush();
    expect(api.processMessage).toHaveBeenCalledWith(1, 'next');
    const live = state().messages;

    respond({ data: [
      { id: 10, role: 'user', content: 'q' },
      { id: 11, role: 'model', content: 'answer' },
    ] });
    await resync;

    expect(state().isLoading).toBe(true);
    expect(state().messages).toBe(live);
    expect(live.find((m) => m.content === 'next').status).toBe('sent');
  });

  it('does not end a turn whose message is still being posted', async () => {
    useChatStore.setState({
      messages: [
        { id: 10, role: 'user', content: 'q' },
        { id: 11, role: 'model', content: 'answer' },
        { id: 'local-3', localId: 'local-3', role: 'user', content: 'new', status: 'sending' },
      ],
    });
    api.getChatMessages.mockResolvedValue({ data: [
      { id: 10, role: 'user', content: 'q' },
      { id: 11, role: 'model', content: 'answer' },
    ] });

    await state().resyncMessages();

    expect(state().isLoading).toBe(true);
    expect(state().messages.map((m) => m.content)).toEqual(['q', 'answer', 'new']);
  });
});

describe('chatStore switching chats mid-turn', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.processMessage.mockResolvedValue({ status: 202 });
    useChatStore.setState({
      chatId: 1,
      isLoading: true,
      thinkingMessage: 'thinking',
      runningTool: { name: 'layout_spring', status: 'running' },
      progressSteps: [{ label: 'step', status: 'running' }],
      streamingMessageId: 5,
      pendingToolExecutions: [{ tool_name: 'x', status: 'completed' }],
      messages: [
        { id: 'local-1', localId: 'local-1', role: 'user', content: 'q', status: 'sent' },
        { id: 5, role: 'assistant', content: 'half', isStreaming: true },
        { id: 'local-2', localId: 'local-2', role: 'user', content: 'next', status: 'queued' },
      ],
    });
  });

  it('leaves the old turn and its queue behind', async () => {
    state().setChatId(2);
    await flush();

    expect(state()).toMatchObject({
      chatId: 2,
      isLoading: false,
      thinkingMessage: null,
      runningTool: null,
      progressSteps: [],
      streamingMessageId: null,
      pendingToolExecutions: [],
      messages: [],
    });
    // The old chat's queued message is not sent to the new chat.
    expect(api.processMessage).not.toHaveBeenCalled();
  });

  it('keeps the turn when the same chat is set again', () => {
    state().setChatId(1);

    expect(state().isLoading).toBe(true);
    expect(state().messages).toHaveLength(3);
  });

  it('does not let a send from the old chat close the new chat\'s turn', async () => {
    useChatStore.setState({ isLoading: false, messages: [] });
    let fail;
    api.processMessage.mockReturnValue(new Promise((_, reject) => { fail = reject; }));
    vi.spyOn(console, 'error').mockImplementation(() => {});

    state().sendMessage('in chat 1');
    state().setChatId(2);
    state().beginTurn();
    fail(new Error('network'));
    await flush();

    expect(state().isLoading).toBe(true);
  });
});
