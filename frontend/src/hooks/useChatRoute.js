import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';

/**
 * The presentation mode an experimenter asked for with `/chat/new?presentation=text`
 * (ADR 0069), or undefined to leave it to the server default.
 */
export const requestedPresentation = (search) => {
  const value = new URLSearchParams(search).get('presentation');
  return value === 'text' || value === 'ui' ? value : undefined;
};

/**
 * The bundled sample id requested via `/chat/new?sample=<id>`,
 * or undefined when none was given.
 */
export const requestedSample = (search) => {
  const value = new URLSearchParams(search).get('sample')?.trim();
  return value || undefined;
};

/** The numeric chat id in a `/chat/:id` route, or null (`new`, garbage). */
export const parseChatId = (routeId) => {
  const id = Number.parseInt(routeId, 10);
  return Number.isNaN(id) ? null : id;
};

/**
 * Keep the store on the chat the route names.
 *
 * `/chat/new` creates a chat and replaces itself with its URL; `/chat/:id`
 * loads that chat's network and history and the sample catalog.
 */
export const useChatRoute = (routeId, isAuthenticated) => {
  const navigate = useNavigate();
  const { search } = useLocation();
  const chatId = parseChatId(routeId);
  const [readyChatId, setReadyChatId] = useState(null);
  const creationAttempted = useRef(false);

  useEffect(() => {
    if (routeId !== 'new') {
      creationAttempted.current = false;
      return;
    }
    if (!isAuthenticated || creationAttempted.current) return;
    creationAttempted.current = true;
    const sampleId = requestedSample(search);
    useChatStore.getState()
      .createChat('New Chat', { presentationMode: requestedPresentation(search) })
      .then((chat) => navigate(`/chat/${chat.id}`, {
        replace: true,
        state: sampleId ? { initialSample: sampleId } : undefined,
      }))
      .catch((error) => {
        console.error('Failed to create new chat:', error);
        navigate('/');
        creationAttempted.current = false;
      });
  }, [routeId, isAuthenticated, navigate, search]);

  useEffect(() => {
    if (chatId === null || !isAuthenticated) return;
    let active = true;
    const store = useChatStore.getState();
    setReadyChatId(null);
    store.setChatId(chatId);

    const load = async () => {
      try {
        useNetworkStore.getState().reset();
        await store.fetchChat(chatId);
        await store.fetchMessages(chatId);
        if (active) setReadyChatId(chatId);
      } catch (error) {
        console.error('Failed to load chat data:', error);
        if (error.response?.status === 404) navigate('/');
      }
    };
    load();

    store.fetchSampleNetworks().catch((error) => {
      console.error('Failed to load sample network catalog:', error);
    });

    return () => {
      active = false;
    };
  }, [chatId, isAuthenticated, navigate]);

  return { chatId, isChatReady: chatId !== null && readyChatId === chatId };
};
