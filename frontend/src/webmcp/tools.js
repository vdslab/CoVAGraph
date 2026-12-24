// What a development agent can do on the page through WebMCP (ADR 0076).
//
// Every action calls the function the screen itself calls: the chat store for
// sending, the choice card's message for answers, `applyTuning` for adjustable
// fields, the view version store for restoring. Analysis is never a tool here:
// it is asked for in the chat, where the agent's own tools do it.

import { getParameterTuning } from '../services/api';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { applyTuning } from '../stores/tuningActions';
import { useViewVersionStore } from '../stores/viewVersionStore';
import { isUnsent, latestInteraction } from '../utils/chatInteraction';
import { answerContent } from '../components/chat/inputRequestStrings';
import { parseMessageContent } from '../utils/parseMessageContent';
import { TUNING_STRINGS } from '../components/chat/tuningStrings';
import { getLanguage } from '../i18n';

export const SENT_VIA = 'webmcp';
export const DEFAULT_TURN_TIMEOUT_S = 300;
const NAVIGATION_TIMEOUT_MS = 15000;
// The drawing can arrive just after the turn that made it ends.
const DRAWING_TIMEOUT_MS = 5000;
const READ_ONLY = { readOnlyHint: true };

const chat = () => useChatStore.getState();

/** Resolve once `done(state)` holds for the chat store, or false after `ms`. */
export const waitForChat = (done, ms) => new Promise((resolve) => {
  if (done(chat())) {
    resolve(true);
    return;
  }
  let unsubscribe = () => {};
  const timer = setTimeout(() => {
    unsubscribe();
    resolve(false);
  }, ms);
  unsubscribe = useChatStore.subscribe((state) => {
    if (!done(state)) return;
    clearTimeout(timer);
    unsubscribe();
    resolve(true);
  });
});

/** Resolve once the canvas has nodes, or after DRAWING_TIMEOUT_MS. */
const waitForDrawing = () => new Promise((resolve) => {
  if (useNetworkStore.getState().nodes.length) {
    resolve();
    return;
  }
  const timer = setTimeout(() => {
    unsubscribe();
    resolve();
  }, DRAWING_TIMEOUT_MS);
  const unsubscribe = useNetworkStore.subscribe((network) => {
    if (!network.nodes.length) return;
    clearTimeout(timer);
    unsubscribe();
    resolve();
  });
});

const seconds = (input) => 1000 * (Number(input?.timeout_seconds) || DEFAULT_TURN_TIMEOUT_S);
const waitForTurn = (input) => waitForChat((state) => !state.isLoading, seconds(input));

const requireChat = () => {
  const { chatId } = chat();
  if (!chatId) throw new Error('No chat is open. Call open_chat or create_chat first.');
  return chatId;
};

const requireIdle = () => {
  if (chat().isLoading) {
    throw new Error('A turn is still running. Call wait_for_turn, then try again.');
  }
};

const isReply = (message) => ['assistant', 'model'].includes(message?.role);

/** What the reply says, without the reasoning and tool markers the panel folds away. */
const visibleText = (content) => parseMessageContent(content)
  .filter((block) => block.type === 'text')
  .map((block) => block.content)
  .join('\n\n');

const describeMessage = (message) => ({
  id: message.id,
  role: isReply(message) ? 'assistant' : message.role,
  content: isReply(message) ? visibleText(message.content) : message.content,
  status: message.status,
  sent_at: message.created_at,
  tools: (message.tool_executions ?? []).map((execution) => ({
    name: execution.tool_name,
    status: execution.status,
    error: execution.error ?? undefined,
  })),
});

const describeInteraction = (interaction) => {
  if (!interaction) return null;
  const { kind, data } = interaction;
  return kind === 'choice'
    ? {
      kind: 'question',
      id: data.id,
      question: data.question,
      fields: data.fields,
      answer_with: 'answer_question',
    }
    : {
      kind: 'adjustable_fields',
      id: data.id,
      question: data.question,
      fields: data.fields,
      values: data.values,
      change_with: 'apply_adjustable_fields, then confirm_adjustable_fields',
    };
};

/** The open chat, its turn, its drawing and what it is waiting for. */
export const readState = () => {
  const state = chat();
  const network = useNetworkStore.getState();
  const versions = useViewVersionStore.getState().versions;
  return {
    path: globalThis.location?.pathname,
    user: useAuthStore.getState().user?.username ?? null,
    chat: state.chatId && {
      id: state.chatId,
      name: state.chatName,
      presentation_mode: state.chatPresentation,
      provider: state.chatProvider,
      model: state.chatModel,
    },
    turn: {
      running: state.isLoading,
      progress: state.progressSteps.map((step) => step.label),
      running_tool: state.runningTool?.name ?? null,
    },
    network: {
      id: network.networkId,
      nodes: network.nodes.length,
      edges: network.links.length,
      legend: network.legend,
    },
    messages: state.messages.length,
    unsent: state.messages.filter(isUnsent).map((m) => ({ content: m.content, status: m.status })),
    waiting_for: describeInteraction(latestInteraction(state.messages)),
    view_versions: versions.map((v) => ({ number: v.number, source: v.source })),
  };
};

/** The reply that ended the last turn, and what it now asks. */
const outcome = (finished, before) => {
  const { messages } = chat();
  const reply = messages.slice(before).findLast(isReply);
  return {
    finished,
    reply: reply ? describeMessage(reply) : null,
    waiting_for: describeInteraction(latestInteraction(messages)),
    ...(finished ? {} : { note: 'Still running: call wait_for_turn.' }),
  };
};

/** Send through the store, as the composer and the cards do, then wait. */
const send = async (content, extra, input) => {
  requireChat();
  requireIdle();
  const before = chat().messages.length;
  const accepted = await chat().sendMessage(content, { ...extra, sent_via: SENT_VIA });
  if (!accepted) throw new Error('The message was not accepted. See read_messages.');
  if (input?.wait === false) return { sent: true };
  return outcome(await waitForTurn(input), before);
};

const openInteraction = (kind) => {
  const interaction = latestInteraction(chat().messages);
  if (interaction?.kind !== kind) {
    const what = kind === 'choice' ? 'question' : 'set of adjustable fields';
    throw new Error(`The chat is not waiting on a ${what}. See get_app_state.`);
  }
  return interaction.data;
};

const timeoutSchema = {
  wait: { type: 'boolean', description: 'Wait for the reply. Defaults to true.' },
  timeout_seconds: {
    type: 'number',
    description: `How long to wait for the reply. Defaults to ${DEFAULT_TURN_TIMEOUT_S}.`,
  },
};

/** The tools, given the router's navigate. */
export const createTools = ({ navigate }) => [
  {
    name: 'get_app_state',
    description: 'Read what the page shows now: the open chat, whether a turn is running, '
      + 'the drawn network, unsent messages, and the question or adjustable fields the '
      + 'chat is waiting on. Call first, and whenever unsure.',
    inputSchema: { type: 'object', properties: {} },
    annotations: READ_ONLY,
    run: () => readState(),
  },
  {
    name: 'list_chats',
    description: "List the signed-in user's chats, newest first.",
    inputSchema: { type: 'object', properties: {} },
    annotations: READ_ONLY,
    run: async () => (await chat().fetchChats()).map((c) => ({
      id: c.id, name: c.name, presentation_mode: c.presentation_mode, updated_at: c.updated_at,
    })),
  },
  {
    name: 'read_messages',
    description: 'Read the latest messages of the open chat, with the tools each reply ran.',
    inputSchema: {
      type: 'object',
      properties: {
        count: { type: 'integer', minimum: 1, description: 'How many, from the end. Defaults to 6.' },
      },
    },
    annotations: READ_ONLY,
    run: ({ count = 6 }) => {
      requireChat();
      return chat().messages.slice(-count).map(describeMessage);
    },
  },
  {
    name: 'open_chat',
    description: 'Open an existing chat, as clicking it in the chat list does.',
    inputSchema: {
      type: 'object',
      properties: { chat_id: { type: 'integer', description: 'From list_chats.' } },
      required: ['chat_id'],
    },
    run: async ({ chat_id: chatId }) => {
      navigate(`/chat/${chatId}`);
      const opened = await waitForChat(
        (s) => s.chatId === chatId && s.chatName !== null, NAVIGATION_TIMEOUT_MS,
      );
      if (!opened) throw new Error(`Chat ${chatId} did not open.`);
      return readState();
    },
  },
  {
    name: 'create_chat',
    description: 'Start a new, empty chat and open it. Load a network into it next.',
    inputSchema: {
      type: 'object',
      properties: {
        presentation_mode: {
          type: 'string',
          enum: ['ui', 'text'],
          description: 'ui shows questions as cards and adjustable fields as a panel; '
            + 'text writes both as numbered text. Omit for the server default.',
        },
      },
    },
    run: async ({ presentation_mode: mode }) => {
      const previous = chat().chatId;
      navigate(mode ? `/chat/new?presentation=${mode}` : '/chat/new');
      const created = await waitForChat(
        (s) => s.chatId && s.chatId !== previous && s.chatName !== null, NAVIGATION_TIMEOUT_MS,
      );
      if (!created) throw new Error('The chat was not created.');
      return readState();
    },
  },
  {
    name: 'list_sample_networks',
    description: 'List the sample networks that load_sample_network can load.',
    inputSchema: { type: 'object', properties: {} },
    annotations: READ_ONLY,
    run: async () => {
      await chat().fetchSampleNetworks();
      return chat().sampleNetworks.map((s) => ({ id: s.id, name: s.name, group: s.group }));
    },
  },
  {
    name: 'load_sample_network',
    description: 'Load a sample network into the open chat, which must have none yet, '
      + 'and wait until it is drawn.',
    inputSchema: {
      type: 'object',
      properties: {
        sample_id: { type: 'string', description: 'From list_sample_networks.' },
        ...timeoutSchema,
      },
      required: ['sample_id'],
    },
    run: async (input) => {
      const chatId = requireChat();
      requireIdle();
      if (useNetworkStore.getState().nodes.length) {
        throw new Error('This chat already has a network. Use create_chat for another.');
      }
      await chat().loadSampleNetwork(chatId, input.sample_id);
      const finished = await waitForTurn(input);
      await waitForDrawing();
      return { finished, ...readState() };
    },
  },
  {
    name: 'set_chat_model',
    description: 'Choose the LLM the open chat uses, as the model menu does. '
      + 'Send null for both to use the default.',
    inputSchema: {
      type: 'object',
      properties: {
        provider: { type: ['string', 'null'], description: 'A provider id, e.g. google.' },
        model: { type: ['string', 'null'], description: 'A model id that provider offers.' },
      },
      required: ['provider', 'model'],
    },
    run: async ({ provider, model }) => {
      const chatId = requireChat();
      if (provider !== null || model !== null) {
        const offered = await chat().fetchLlmProviders();
        const known = offered.find((p) => p.id === provider)?.models.some((m) => m.id === model);
        if (!known) {
          const choices = offered.map((p) => `${p.id}: ${p.models.map((m) => m.id).join(', ')}`);
          throw new Error(`Unknown model ${provider}/${model}. Offered: ${choices.join('; ')}`);
        }
      }
      await chat().updateChatSettings(chatId, { provider, model });
      return readState().chat;
    },
  },
  {
    name: 'send_message',
    description: 'Send a message in the open chat, as typing it and pressing send does, '
      + 'and wait for the reply. Sending while the chat waits on a question starts a new '
      + 'request instead of answering it; use answer_question to answer.',
    inputSchema: {
      type: 'object',
      properties: { text: { type: 'string', description: 'What the user says.' }, ...timeoutSchema },
      required: ['text'],
    },
    run: (input) => send(input.text, {}, input),
  },
  {
    name: 'answer_question',
    description: 'Answer the question the chat is waiting on, as its card does, and wait '
      + 'for the reply. Give values for every field, or free_text to answer in words.',
    inputSchema: {
      type: 'object',
      properties: {
        values: {
          type: 'object',
          description: 'Field id to value: an option for select, a list of options for '
            + 'multiselect, a number for slider, text for text. {"other": "..."} answers '
            + 'a select with free text. Field ids and options are in get_app_state.',
        },
        free_text: { type: 'string', description: 'An answer in words instead of values.' },
        ...timeoutSchema,
      },
    },
    run: (input) => {
      const question = openInteraction('choice');
      if (input.free_text) return send(input.free_text, { input_request_id: question.id }, input);
      if (!input.values) throw new Error('Give values or free_text.');
      const missing = question.fields.filter((f) => !(f.id in input.values)).map((f) => f.id);
      if (missing.length) throw new Error(`No value for: ${missing.join(', ')}`);
      return send(
        answerContent(question, input.values),
        { input_request_id: question.id, input_values: input.values },
        input,
      );
    },
  },
  {
    name: 'apply_adjustable_fields',
    description: 'Change adjustable fields the chat offered and redraw, as the panel\'s '
      + 'Apply does. No turn runs; the agent hears of it on the next message.',
    inputSchema: {
      type: 'object',
      properties: {
        values: {
          type: 'object',
          description: 'Field id ("tool.argument") to its new value. Ids, ranges and '
            + 'current values are in get_app_state.',
        },
      },
      required: ['values'],
    },
    run: async ({ values }) => {
      requireIdle();
      const offered = openInteraction('tuning');
      const { data: current } = await getParameterTuning(offered.chat_id, offered.id);
      const changed = Object.fromEntries(
        Object.entries(values).filter(([id, value]) => value !== current.values?.[id]),
      );
      if (!Object.keys(changed).length) return { changed: {}, values: current.values };
      const data = await applyTuning(current, changed, { sentVia: SENT_VIA });
      return { changed, values: data.tuning.values, ...readState().network };
    },
  },
  {
    name: 'confirm_adjustable_fields',
    description: 'Keep the current values of the adjustable fields and let the chat go on, '
      + 'as the panel\'s confirm button does, then wait for the reply.',
    inputSchema: { type: 'object', properties: { ...timeoutSchema } },
    run: (input) => {
      const offered = openInteraction('tuning');
      return send(TUNING_STRINGS[getLanguage()].confirm, { parameter_tuning_id: offered.id }, input);
    },
  },
  {
    name: 'restore_view',
    description: 'Show an earlier display of the chat again, as "Show this view again" does. '
      + 'Numbers are in get_app_state.view_versions.',
    inputSchema: {
      type: 'object',
      properties: { number: { type: 'integer', minimum: 1 } },
      required: ['number'],
    },
    run: async ({ number }) => {
      requireChat();
      requireIdle();
      const store = useViewVersionStore.getState();
      await store.restore(number);
      const { error } = useViewVersionStore.getState();
      if (error) throw new Error(error);
      return readState();
    },
  },
  {
    name: 'wait_for_turn',
    description: 'Wait until the running turn ends, then return its reply.',
    inputSchema: { type: 'object', properties: { timeout_seconds: timeoutSchema.timeout_seconds } },
    annotations: READ_ONLY,
    run: async (input) => outcome(await waitForTurn(input), 0),
  },
];
