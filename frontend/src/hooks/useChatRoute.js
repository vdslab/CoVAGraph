import { useEffect, useRef } from 'react';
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

/** The numeric chat id in a `/chat/:id` route, or null (`new`, garbage). */
export const parseChatId = (routeId) => {
  const id = Number.parseInt(routeId, 10);
  return Number.isNaN(id) ? null : id;
};

/**
 * Keep the store on the chat the route names.
 *
 * `/chat/new` creates a chat and replaces itself with its URL; `/chat/:id`
 * loads that chat's network and history and the sample catalog. Signed-out
 * visitors are sent to the login page and come back here afterwards.
 */
export const useChatRoute = (routeId, isAuthenticated) => {
  const navigate = useNavigate();
  const { search } = useLocation();
  const chatId = parseChatId(routeId);
  const creationAttempted = useRef(false);

  useEffect(() => {
    if (!isAuthenticated) {
      navigate('/login', { state: { from: `/chat/${routeId}${search}` } });
    }
  }, [isAuthenticated, navigate, routeId, search]);

  useEffect(() => {
    if (routeId !== 'new' || !isAuthenticated || creationAttempted.current) return;
    creationAttempted.current = true;
    useChatStore.getState()
      .createChat('New Chat', { presentationMode: requestedPresentation(search) })
      .then((chat) => navigate(`/chat/${chat.id}`, { replace: true }))
      .catch((error) => {
        console.error('Failed to create new chat:', error);
        navigate('/');
        creationAttempted.current = false;
      });
  }, [routeId, isAuthenticated, navigate, search]);

  useEffect(() => {
    if (chatId === null || !isAuthenticated) return;
    const store = useChatStore.getState();
    store.setChatId(chatId);

    const load = async () => {
      try {
        useNetworkStore.getState().reset();
        await store.fetchChat(chatId);
        await store.fetchMessages(chatId);
      } catch (error) {
        console.error('Failed to load chat data:', error);
        if (error.response?.status === 404) navigate('/');
      }
    };
    load();

    store.fetchSampleNetworks().catch((error) => {
      console.error('Failed to load sample network catalog:', error);
    });
  }, [chatId, isAuthenticated, navigate]);

  return chatId;
};
