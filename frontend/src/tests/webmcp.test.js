import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as api from '../services/api';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { useViewVersionStore } from '../stores/viewVersionStore';
import { modelContext, registerTools, webMcpRequested } from '../webmcp/modelContext';
import { createTools, SENT_VIA } from '../webmcp/tools';

vi.mock('../services/api');

const state = () => useChatStore.getState();

/** A stand-in for `document.modelContext` that runs what was registered. */
const fakeContext = () => {
  const tools = new Map();
  return {
    tools,
    registerTool: vi.fn(async (tool, { signal }) => {
      if (tools.has(tool.name)) throw new DOMException('duplicate', 'InvalidStateError');
      tools.set(tool.name, tool);
      signal.addEventListener('abort', () => tools.delete(tool.name));
    }),
    call: async (name, input) => {
      const result = await tools.get(name).execute(input);
      const text = result.content[0].text;
      return { ...result, data: text.startsWith('Error') ? text : JSON.parse(text) };
    },
  };
};

const QUESTION = {
  id: 'q1',
  chat_id: 1,
  question: 'どれで分けますか',
  fields: [{ id: 'by', label: '基準', kind: 'select', options: ['所属', '学年'] }],
};

const replyAsking = (request) => ({
  id: 10,
  role: 'model',
  content: '選んでください',
  tool_executions: [{ tool_name: 'ask_user', status: 'completed', result: { input_request: request } }],
});

describe('the WebMCP adapter', () => {
  it('is off unless the build asks for it and the browser has the API', () => {
    expect(webMcpRequested({ VITE_WEBMCP: 'true' })).toBe(true);
    expect(webMcpRequested({})).toBe(false);
    expect(modelContext({})).toBeNull();
    expect(modelContext({ modelContext: { registerTool() {} } })).not.toBeNull();
  });

  it('stops quietly when unmounted while registering', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const controller = new AbortController();
    const context = fakeContext();
    context.registerTool.mockImplementationOnce(async () => {
      controller.abort();
      throw new DOMException('aborted', 'AbortError');
    });
    const names = await registerTools(
      [{ name: 'a', run: () => 1 }, { name: 'b', run: () => 2 }], controller.signal, context,
    );
    expect(names).toEqual([]);
    expect(context.registerTool).toHaveBeenCalledTimes(1);
    expect(warn).not.toHaveBeenCalled();
    warn.mockRestore();
  });

  it('registers nothing without the API', async () => {
    expect(await registerTools([{ name: 'x', run: () => 1 }], new AbortController().signal, null))
      .toEqual([]);
  });

  it('turns results and errors into text, and unregisters on abort', async () => {
    const context = fakeContext();
    const controller = new AbortController();
    const names = await registerTools([
      { name: 'ok', run: () => ({ a: 1 }) },
      { name: 'bad', run: () => { throw new Error('nope'); } },
    ], controller.signal, context);

    expect(names).toEqual(['ok', 'bad']);
    expect((await context.call('ok', {})).data).toEqual({ a: 1 });
    const failed = await context.call('bad', {});
    expect(failed.isError).toBe(true);
    expect(failed.data).toBe('Error: nope');

    controller.abort();
    expect(context.tools.size).toBe(0);
    // A remount registers the same names again (React StrictMode does this).
    expect(await registerTools([{ name: 'ok', run: () => 1 }], new AbortController().signal, context))
      .toEqual(['ok']);
  });
});

describe('the WebMCP tools', () => {
  let context;
  const navigate = vi.fn();

  beforeEach(async () => {
    vi.clearAllMocks();
    useChatStore.setState({
      chatId: 1, chatName: 'c', messages: [], isLoading: false,
      progressSteps: [], runningTool: null, streamingMessageId: null,
    });
    useNetworkStore.getState().reset();
    useViewVersionStore.setState({ chatId: 1, versions: [], error: '' });
    api.processMessage.mockResolvedValue({ status: 202 });
    context = fakeContext();
    await registerTools(createTools({ navigate }), new AbortController().signal, context);
  });

  /** What the stream would do: store the reply and end the turn. */
  const replyWith = (content) => setTimeout(() => state().finalizeStreamingMessage(99, content, []), 0);

  it('sends through the store, labelled, and returns the reply', async () => {
    replyWith('色分けしました');
    const { data } = await context.call('send_message', { text: '色分けして' });

    expect(api.processMessage).toHaveBeenCalledWith(1, '色分けして', { sent_via: SENT_VIA });
    expect(data.finished).toBe(true);
    expect(data.reply.content).toBe('色分けしました');
  });

  it('returns what the reply says, without its reasoning or tool markers', async () => {
    replyWith(':::thought\n考え中\n:::\n\n::tool-execution{index="0"}\n\n色分けしました');
    const { data } = await context.call('send_message', { text: '色分けして' });
    expect(data.reply.content).toBe('色分けしました');
  });

  it('refuses to send while a turn runs', async () => {
    useChatStore.setState({ isLoading: true });
    const { isError, data } = await context.call('send_message', { text: 'x', wait: false });
    expect(isError).toBe(true);
    expect(data).toMatch(/wait_for_turn/);
    expect(api.processMessage).not.toHaveBeenCalled();
  });

  it('answers a question with the same message the card sends', async () => {
    useChatStore.setState({ messages: [replyAsking(QUESTION)] });
    const { data: state0 } = await context.call('get_app_state', {});
    expect(state0.waiting_for).toMatchObject({ kind: 'question', id: 'q1' });

    replyWith('所属で分けました');
    await context.call('answer_question', { values: { by: '所属' } });

    expect(api.processMessage).toHaveBeenCalledWith(1, 'どれで分けますか\n基準: 所属', {
      input_request_id: 'q1', input_values: { by: '所属' }, sent_via: SENT_VIA,
    });
  });

  it('says which field an answer leaves out', async () => {
    useChatStore.setState({ messages: [replyAsking(QUESTION)] });
    const { isError, data } = await context.call('answer_question', { values: {} });
    expect(isError).toBe(true);
    expect(data).toContain('by');
  });

  it('applies adjustable fields through the panel path, labelled', async () => {
    const tuning = { id: 't1', chat_id: 1, question: 'q', fields: [], values: { 'a.r': 1 } };
    useChatStore.setState({
      messages: [{
        id: 11,
        role: 'model',
        content: '',
        tool_executions: [{
          tool_name: 'offer_parameter_tuning', status: 'completed',
          result: { parameter_tuning: tuning },
        }],
      }],
    });
    api.getParameterTuning.mockResolvedValue({ data: tuning });
    api.applyParameterTuning.mockResolvedValue({
      data: { tuning: { ...tuning, values: { 'a.r': 2 } }, visualization: { nodes: [{ id: 'n' }] } },
    });
    api.listViewVersions.mockResolvedValue({ data: [] });

    const { data } = await context.call('apply_adjustable_fields', { values: { 'a.r': 2 } });

    expect(api.applyParameterTuning).toHaveBeenCalledWith(1, 't1', { 'a.r': 2 }, SENT_VIA);
    expect(data.values).toEqual({ 'a.r': 2 });
    expect(useNetworkStore.getState().nodes).toHaveLength(1);
  });

  it('opens a chat by navigating, as the chat list does', async () => {
    setTimeout(() => useChatStore.setState({ chatId: 7, chatName: 'other' }), 0);
    const { data } = await context.call('open_chat', { chat_id: 7 });
    expect(navigate).toHaveBeenCalledWith('/chat/7');
    expect(data.chat.id).toBe(7);
  });
});
