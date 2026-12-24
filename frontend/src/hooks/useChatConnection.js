import { useMemo } from 'react';
import { useNetworkRealtime } from './useNetworkRealtime';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';

export const useChatConnection = (id, isAuthenticated) => {
    // Define Event Handlers (Memoized to prevent hook re-renders)
    const eventHandlers = useMemo(() => ({
        render_update: (data) => {
            useNetworkStore.getState().setNetworkData(data);

            // Fix for lost network ID context: Sync ID if backend provides it
            if (data.network_id) {
                useNetworkStore.getState().setNetworkId(data.network_id);
            }
            // Deliberately does NOT end the turn. A visualization tool renders
            // mid-turn and the agent keeps working afterwards; treating this as
            // terminal made the status indicator flicker off and back on.
        },
        // Backend pipeline steps ("Importing GraphML data"). These are our own
        // labels — thinking_stream below is the model's reasoning, and mixing
        // the two is what made non-thinking show up under "Thinking".
        progress: (data) => {
            useChatStore.getState().setProgress({
                label: data.label,
                status: data.status || 'running',
            });
        },
        thinking_stream: (data) => {
            const content = data.content || data;
            if (content) {
                useChatStore.getState().appendThinkingMessage(content);
            }
            // Never reopens the turn (spec 2.3.1): only beginTurn sets
            // isLoading, so an event that arrives after endTurn cannot leave
            // the spinner on.
        },
        // Every calculation slot is taken: the tool waits for its turn (ADR 0091).
        tool_wait: (data) => {
            useChatStore.getState().setToolWaiting(Boolean(data.waiting));
        },
        tool_execution: (data) => {
            if (data.status === 'started') {
                useChatStore.getState().setRunningTool({ name: data.tool, status: 'running' });
                // Clear the live thought preview so the next generation's thinking_stream
                // chunks don't run on directly after this iteration's leftover text.
                useChatStore.getState().setThinkingMessage(null);
            } else if (data.status === 'completed') {
                useChatStore.getState().setRunningTool(null);

                // Placeholder for the inline marker already in the transcript.
                // The full record (arguments, timings) arrives with
                // message_complete and replaces this.
                useChatStore.getState().addToolExecutionToStreamingMessage({
                    tool_name: data.tool,
                    status: 'completed',
                });
            } else if (data.status === 'failed') {
                // A tool-domain failure is part of the agent's recoverable
                // protocol, not a browser/application error. It remains visible
                // inline while the model can correct the call.
                console.warn(`Tool ${data.tool} failed:`, data.error);
                useChatStore.getState().setRunningTool(null);

                useChatStore.getState().addToolExecutionToStreamingMessage({
                    tool_name: data.tool,
                    status: 'failed',
                    error: data.error
                });
            } else if (data.status === 'deferred') {
                useChatStore.getState().setRunningTool(null);
                useChatStore.getState().addToolExecutionToStreamingMessage({
                    tool_name: data.tool,
                    status: 'deferred',
                });
            }
        },
        message: (data) => {
            useChatStore.getState().addMessage(data);
        },
        message_chunk: (data) => {
            useChatStore.getState().appendMessageChunk(data.content);
        },
        message_complete: (data) => {
            useChatStore.getState().finalizeStreamingMessage(data.id, data.content, data.tool_executions);
            // The backend stores the turn's usage before this event: reload it.
            useChatStore.getState().refreshUsage();
        },
        // usage_update: { input_tokens, output_tokens, cached_input_tokens, cache_write_tokens,
        // reasoning_tokens, estimated_cost_usd, provider, model }
        // Fired once per ReAct-loop iteration, each carrying the running total for the
        // turn so far. refreshUsage() replaces it with the stored total once the turn ends.
        usage_update: (data) => {
            useChatStore.getState().setCurrentTurnUsage(data);
        },
        // The backend named the chat for us (from the uploaded filename, or from
        // the first exchange). Never fires for a chat the user renamed by hand.
        chat_renamed: (data) => {
            if (data && data.name) {
                useChatStore.getState().setChatName(data.name);
            }
            // A generated title spent tokens that are now stored.
            useChatStore.getState().refreshUsage();
        },
        // Informational only; nothing in the UI shows it.
        system_message: () => {},
        // Not named `error`: EventSource also routes a server event of that
        // name to onerror, which would show a lost connection that never clears.
        agent_error: (data) => {
            console.error("Backend reported error:", data);
            useChatStore.getState().endTurn();
            // Tokens spent before the failure are stored too.
            useChatStore.getState().refreshUsage();
        }
    }), []);

    // Use the Custom Hook
    const numericId = parseInt(id);
    const shouldConnect = id && id !== 'new' && isAuthenticated && !isNaN(numericId);
    const sseUrl = shouldConnect ? `/api/chat/${numericId}/stream` : null;

    const { isConnected, error: sseError } = useNetworkRealtime(sseUrl, {
        eventHandlers,
        onResync: () => {
            useChatStore.getState().resyncMessages().catch((e) => {
                console.warn('Failed to resync messages:', e);
            });
        },
    });

    return { isConnected, sseError };
};
