import { useRef, useState, useEffect, useCallback, useMemo } from 'react';
import { useShallow } from 'zustand/react/shallow';
import { ArrowDown, ArrowUp } from 'lucide-react';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { useNetworkImport } from '../hooks/useNetworkImport';
import UsageBadge from './UsageBadge';
import StudyRecord from './StudyRecord';
import { isStudy } from '../utils/studyForm';
import ModelSelector from './ModelSelector';
import ChatMessage from './chat/ChatMessage';
import TurnStatus from './chat/TurnStatus';
import Composer from './chat/Composer';
import QuickActions from './chat/QuickActions';
import { quickActionsFor } from '../utils/quickActions';
import { useViewVersionStore, versionsByMessage } from '../stores/viewVersionStore';
import ConversationRail from './chat/ConversationRail';
import { MIN_MARKS, railMarks } from '../utils/railMarks';
import { interactionKey, isUnsent, latestInteraction, looksJapanese } from '../utils/chatInteraction';
import { renderKeyOf } from '../utils/messageKeys';
import './chat/chat.css';

// How far from the bottom still counts as "following the conversation".
const AT_BOTTOM_PX = 60;
const SHOW_JUMP_PX = 140;
// How long a newly offered UI is held in view while the list settles.
const HOLD_INTERACTION_MS = 1200;
const USER_SCROLL_EVENTS = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
// The latest reply's UI, while it still waits for the user. An answered
// question or a closed panel is history, neither highlighted nor scrolled to.
const OPEN_INTERACTION = '[data-active-interaction] [data-interaction-open="true"]';

// Where the open UI's top sits 12px below the top of the list, or the bottom
// if the list ends sooner: a tall panel scrolled to the bottom would hide the
// question it starts with.
const interactionTop = (el) => {
  const target = el?.querySelector(OPEN_INTERACTION);
  if (!el || !target) return null;
  const offset = target.getBoundingClientRect().top - el.getBoundingClientRect().top;
  return Math.min(el.scrollTop + offset - 12, el.scrollHeight - el.clientHeight);
};

const ChatInterface = ({ contextNode, onMessageSent, onCancelContext }) => {
  const {
    messages,
    sendMessage,
    retryMessage,
    releaseHeld,
    discardHeld,
    isLoading,
    thinkingMessage,
    progressSteps,
    runningTool,
    chatId,
    streamingMessageId,
  } = useChatStore(useShallow((state) => ({
    messages: state.messages,
    sendMessage: state.sendMessage,
    retryMessage: state.retryMessage,
    releaseHeld: state.releaseHeld,
    discardHeld: state.discardHeld,
    isLoading: state.isLoading,
    thinkingMessage: state.thinkingMessage,
    progressSteps: state.progressSteps,
    runningTool: state.runningTool,
    chatId: state.chatId,
    streamingMessageId: state.streamingMessageId,
  })));
  const nodes = useNetworkStore((state) => state.nodes);
  // ADR 0069: a study chat in the text presentation mode carries a small mark
  // for the experimenter; there is no control to change it.
  const textPresentation = useChatStore((state) => state.chatPresentation) === 'text';
  // Replacing the network from the composer's attach button.
  const { fileInputRef, handleFileUpload } = useNetworkImport(chatId, isLoading);

  const [input, setInput] = useState('');
  const { versions, loadVersions } = useViewVersionStore(useShallow((state) => ({
    versions: state.versions,
    loadVersions: state.load,
  })));
  const storedReplies = messages.filter((m) => m.id && !isUnsent(m)).length;
  // A finished turn may have recorded a version (ADR 0028).
  useEffect(() => {
    if (chatId && !isLoading) loadVersions(chatId);
  }, [chatId, isLoading, storedReplies, loadVersions]);
  const versionOf = useMemo(() => versionsByMessage(versions), [versions]);
  const currentVersion = versions.at(-1)?.number;
  const marks = useMemo(() => railMarks(messages, versionOf), [messages, versionOf]);
  const hasRail = marks.length >= MIN_MARKS;
  const scrollRef = useRef(null);
  // Whether new content should keep the list at its bottom. Only the user's
  // own scrolling changes it: the follow scroll and the hold below report
  // their positions as scroll events too, and must not count as the user
  // leaving the bottom (ADR 0061).
  const followRef = useRef(true);
  // Where the last programmatic instant scroll put the list.
  const expectedTopRef = useRef(null);
  const [showJump, setShowJump] = useState(false);
  // 'above' / 'below' while the active UI is out of sight, otherwise null.
  const [interactionOffscreen, setInteractionOffscreen] = useState(null);
  const seenInteraction = useRef(null);
  // Whether the last render had no messages, i.e. the chat is just opening.
  const wasEmpty = useRef(true);
  const interaction = latestInteraction(messages);
  const currentInteractionKey = interactionKey(interaction);
  const japaneseInteraction = looksJapanese(interaction?.data.question);
  // Typing while a question is on screen answers it (ADR 0039); a message
  // written during the turn was not, and is held instead.
  const answering = interaction?.kind === 'choice' && !isLoading;
  const jumpToInteractionLabel = interaction?.kind === 'choice'
    ? (japaneseInteraction ? '質問へ' : 'To the question')
    : (japaneseInteraction ? '調整パネルへ' : 'To the adjustment');

  // Whether the UI the reply is waiting on is out of sight, above or below.
  const checkInteractionVisible = useCallback(() => {
    const el = scrollRef.current;
    const target = el?.querySelector(OPEN_INTERACTION);
    if (!el || !target) {
      setInteractionOffscreen(null);
      return;
    }
    const view = el.getBoundingClientRect();
    const box = target.getBoundingClientRect();
    if (box.bottom < view.top + 24) setInteractionOffscreen('above');
    else if (box.top > view.bottom - 24) setInteractionOffscreen('below');
    else setInteractionOffscreen(null);
  }, []);

  const maxTop = (el) => el.scrollHeight - el.clientHeight;

  // An instant scroll whose scroll event handleScroll will recognise as ours.
  const scrollInstantly = useCallback((top) => {
    const el = scrollRef.current;
    if (!el) return;
    const clamped = Math.max(0, Math.min(top, maxTop(el)));
    if (Math.abs(el.scrollTop - clamped) <= 1) return;
    expectedTopRef.current = clamped;
    el.scrollTo({ top: clamped, behavior: 'instant' });
  }, []);

  const scrollToBottom = useCallback((behavior = 'instant') => {
    const el = scrollRef.current;
    if (!el) return;
    followRef.current = true;
    if (behavior === 'instant') scrollInstantly(maxTop(el));
    else el.scrollTo({ top: maxTop(el), behavior });
  }, [scrollInstantly]);

  const scrollToInteraction = useCallback((behavior = 'smooth') => {
    const el = scrollRef.current;
    const top = interactionTop(el);
    if (top === null) return;
    followRef.current = top >= maxTop(el) - AT_BOTTOM_PX;
    if (behavior === 'instant') scrollInstantly(top);
    else el.scrollTo({ top, behavior });
  }, [scrollInstantly]);

  // The list keeps changing height for a moment after a UI arrives (folded
  // blocks, formulas, previews loading), which moves the target. Hold it in
  // place briefly, unless the user takes over the scroll.
  const holdRef = useRef(null);
  const holdInteractionInView = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    holdRef.current?.();
    let frame = 0;
    const until = performance.now() + HOLD_INTERACTION_MS;
    const release = () => {
      cancelAnimationFrame(frame);
      USER_SCROLL_EVENTS.forEach((type) => el.removeEventListener(type, release));
      if (holdRef.current === release) holdRef.current = null;
    };
    const step = () => {
      // The panel turned out to be closed (its live state arrived): there
      // is nothing to wait on, so the list goes back to its bottom.
      if (!el.querySelector(OPEN_INTERACTION)) {
        release();
        scrollToBottom();
        return;
      }
      scrollToInteraction('instant');
      if (performance.now() < until) frame = requestAnimationFrame(step);
      else release();
    };
    holdRef.current = release;
    USER_SCROLL_EVENTS.forEach((type) => el.addEventListener(type, release, { passive: true }));
    step();
  }, [scrollToInteraction, scrollToBottom]);
  useEffect(() => () => holdRef.current?.(), []);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distance = maxTop(el) - el.scrollTop;
    const expected = expectedTopRef.current;
    expectedTopRef.current = null;
    // Our own instant scroll landing where it aimed says nothing about the
    // user; anything else (wheel, drag, a smooth jump, the list shrinking
    // under the position) is where the list now really is.
    if (expected === null || Math.abs(el.scrollTop - expected) > 2) {
      followRef.current = distance < AT_BOTTOM_PX;
    }
    setShowJump(distance > SHOW_JUMP_PX);
    checkInteractionVisible();
  };

  // Follow new content only while the user is following — reading back
  // through a long turn should not be interrupted by the agent's output.
  // Their own message is the exception; sending it is a request to see it.
  // Instant, not smooth: a smooth scroll restarted on every streamed chunk
  // lags behind and stutters.
  useEffect(() => {
    const last = messages[messages.length - 1];
    if (last?.role === 'user') holdRef.current?.();
    if (holdRef.current) return;
    if (followRef.current || last?.role === 'user') scrollToBottom();
  }, [messages, thinkingMessage, progressSteps, runningTool, isLoading, scrollToBottom]);

  // Content also grows without a new message: a formula typesets, a preview
  // or a disclosure opens. Keep the bottom in view while following.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      if (holdRef.current) return;
      if (followRef.current) scrollToBottom();
      checkInteractionVisible();
    });
    for (const child of el.children) observer.observe(child);
    return () => observer.disconnect();
  }, [messages, scrollToBottom, checkInteractionVisible]);

  // A newly offered UI is shown where it was offered, in the conversation
  // (ADR 0061). Someone following along is taken to it; someone reading
  // back is offered a button instead. Runs after the follow effect above.
  useEffect(() => {
    // A chat that has just opened has no reading position to keep.
    const opening = wasEmpty.current;
    wasEmpty.current = messages.length === 0;
    if (currentInteractionKey && currentInteractionKey !== seenInteraction.current) {
      seenInteraction.current = currentInteractionKey;
      if (opening || followRef.current) holdInteractionInView();
    } else if (!currentInteractionKey) {
      seenInteraction.current = null;
    }
    checkInteractionVisible();
  }, [currentInteractionKey, messages, holdInteractionInView, checkInteractionVisible]);

  const handleSend = async (event) => {
    event.preventDefault();
    const trimmed = input.trim();
    if (!trimmed) return;

    const content = contextNode
      ? `${trimmed}\n\n[Context: User selected node ID: '${contextNode.id}', Label: '${contextNode.label}']`
      : trimmed;

    // Clear the box first: the message is already on screen by the time the
    // request is in flight, and a composer that empties on Enter is the whole
    // point of not blocking on the turn.
    setInput('');
    onMessageSent?.();
    sendMessage(content, answering ? { input_request_id: interaction.data.id } : null);
  };

  const queuedCount = messages.filter((m) => m.status === 'queued').length;
  // A study compares the choice card and the tuning panel with words alone, so
  // no other button may adjust or restore the view (ADR 0072).
  const study = isStudy();
  const quickActions = isLoading || study ? [] : quickActionsFor(messages);
  const pickQuickAction = (action) => {
    onMessageSent?.();
    sendMessage(action.message);
  };

  return (
    <div className="chat">
      <div className="chat__header">
        <h3 className="chat__title">Chat</h3>
        {textPresentation && (
          <span className="chat__presentation-mark" title="Text presentation (ADR 0069)"
            aria-hidden="true">T</span>
        )}
        <StudyRecord key={chatId} chatId={chatId} />
        <div className="chat__header-actions">
          <ModelSelector />
          <UsageBadge />
        </div>
      </div>

      <input
        type="file"
        ref={fileInputRef}
        style={{ display: 'none' }}
        onChange={handleFileUpload}
        accept=".graphml,.xml"
      />

      <div className="chat__body">
        <div className={hasRail ? 'chat__scroll chat__scroll--with-rail' : 'chat__scroll'}
          ref={scrollRef} onScroll={handleScroll}>
          {messages.length === 0 && !isLoading && (
            <div className="chat__empty">
              {nodes.length > 0
                ? 'Ask about this network — its communities, its central nodes, or how it should be drawn.'
                : 'Upload a GraphML file or choose a sample network to get started.'}
            </div>
          )}

          {messages.map((message) => (
            <ChatMessage key={renderKeyOf(message)} message={message} onRetry={retryMessage}
              railKey={String(message.id ?? message.localId)}
              streaming={isLoading && message.id != null && message.id === streamingMessageId}
              onRelease={(held, options) => releaseHeld(held.localId, options)}
              onDiscard={(held) => discardHeld(held.localId)}
              canAnswer={interaction?.kind === 'choice'}
              activeInteractionKey={currentInteractionKey}
              viewVersion={(() => {
                const version = versionOf.get(message.id);
                return !study && version && version.number !== currentVersion ? version : null;
              })()} />
          ))}

          <TurnStatus
            isLoading={isLoading}
            progressSteps={progressSteps}
            runningTool={runningTool}
            thinkingMessage={thinkingMessage}
          />
        </div>

        <ConversationRail marks={marks} scrollRef={scrollRef} japanese={looksJapanese(messages.find((m) => m.role === 'user')?.content)} />

        {interaction && interactionOffscreen ? (
          <button
            type="button"
            className="chat__jump chat__jump--interaction"
            onClick={() => scrollToInteraction()}
          >
            {interactionOffscreen === 'above'
              ? <ArrowUp size={14} aria-hidden />
              : <ArrowDown size={14} aria-hidden />}
            {jumpToInteractionLabel}
          </button>
        ) : showJump && (
          <button
            type="button"
            className="chat__jump"
            onClick={() => scrollToBottom('smooth')}
            title="Jump to latest"
          >
            <ArrowDown size={14} aria-hidden />
          </button>
        )}
      </div>

      <QuickActions actions={quickActions} faded={Boolean(input.trim())} onPick={pickQuickAction} />
      <Composer
        value={input}
        onChange={setInput}
        onSubmit={handleSend}
        onAttach={nodes.length > 0 ? () => fileInputRef.current?.click() : null}
        contextNode={contextNode}
        onCancelContext={onCancelContext}
        queuedCount={queuedCount}
        busy={isLoading}
        answering={answering}
        japanese={looksJapanese(interaction?.data.question)}
      />
    </div>
  );
};

export default ChatInterface;
