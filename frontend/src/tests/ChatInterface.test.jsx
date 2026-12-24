import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ChatInterface from '../components/ChatInterface';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';

vi.mock('../stores/chatStore');
vi.mock('../hooks/useToolDescriptions', () => ({ default: () => ({}) }));
vi.mock('../stores/networkStore');
vi.mock('react-markdown', () => ({ default: ({ children }) => <div>{children}</div> }));
vi.mock('remark-gfm', () => ({ default: () => {} }));
vi.mock('remark-breaks', () => ({ default: () => {} }));
vi.mock('../components/chat/InputRequest', () => ({
    default: ({ request }) => <div data-interaction-open="true">Choice form {request.id}</div>,
}));
vi.mock('../components/chat/ParameterTuning', () => ({
    default: ({ tuning }) => (
        <div data-interaction-open={tuning.closed ? 'false' : 'true'}>Tuning panel {tuning.id}</div>
    ),
}));

const PLACEHOLDER = 'Ask about this network…';

describe('ChatInterface', () => {
    const mockSendMessage = vi.fn();

    // The panel's children (ModelSelector, UsageBadge) read the store with
    // selectors, so the mock has to honour one rather than return the state
    // object for every call.
    const setStore = (overrides = {}) => {
        const state = {
            messages: [],
            sendMessage: mockSendMessage,
            retryMessage: vi.fn(),
            isLoading: false,
            thinkingMessage: null,
            progressSteps: [],
            runningTool: null,
            uploadNetwork: vi.fn(),
            chatId: 1,
            llmProviders: [],
            fetchLlmProviders: vi.fn().mockResolvedValue([]),
            updateChatSettings: vi.fn(),
            chatUsage: { inputTokens: 0, outputTokens: 0, estimatedCostUsd: 0 },
            currentTurnUsage: { inputTokens: 0, outputTokens: 0, estimatedCostUsd: 0 },
            ...overrides,
        };
        useChatStore.mockImplementation((selector) =>
            typeof selector === 'function' ? selector(state) : state
        );
    };

    beforeEach(() => {
        vi.clearAllMocks();
        setStore();
        useNetworkStore.mockImplementation((selector) => {
            const state = { nodes: [] };
            return typeof selector === 'function' ? selector(state) : state;
        });
    });

    it('takes a message while the network is loading, but not before the chat exists', () => {
        const { rerender } = render(<ChatInterface importing canSend={false} />);
        const box = screen.getByRole('textbox');
        fireEvent.change(box, { target: { value: 'Colour the groups' } });
        fireEvent.keyDown(box, { key: 'Enter' });
        expect(screen.getByTitle('Send')).toBeDisabled();
        expect(mockSendMessage).not.toHaveBeenCalled();
        expect(box).toHaveValue('Colour the groups');

        rerender(<ChatInterface importing />);
        fireEvent.keyDown(box, { key: 'Enter' });
        expect(mockSendMessage).toHaveBeenCalledTimes(1);
    });

    it('renders input area', () => {
        render(<ChatInterface />);
        expect(screen.getByPlaceholderText(PLACEHOLDER)).toBeInTheDocument();
    });

    it('updates input value on change', () => {
        render(<ChatInterface />);
        const input = screen.getByPlaceholderText(PLACEHOLDER);
        fireEvent.change(input, { target: { value: 'Hello' } });
        expect(input.value).toBe('Hello');
    });

    it('sends message on Enter without Shift', async () => {
        render(<ChatInterface />);
        const input = screen.getByPlaceholderText(PLACEHOLDER);

        fireEvent.change(input, { target: { value: 'Hello' } });
        fireEvent.keyDown(input, { key: 'Enter', shiftKey: false, code: 'Enter' });

        expect(mockSendMessage).toHaveBeenCalledWith('Hello', null);
        await waitFor(() => {
            expect(input.value).toBe('');
        });
    });

    it('does NOT send message on Shift+Enter', () => {
        render(<ChatInterface />);
        const input = screen.getByPlaceholderText(PLACEHOLDER);

        fireEvent.change(input, { target: { value: 'Line 1' } });
        fireEvent.keyDown(input, { key: 'Enter', shiftKey: true, code: 'Enter' });

        expect(mockSendMessage).not.toHaveBeenCalled();
    });

    it('accepts a message while a turn is still running', () => {
        // The backend answers 202 and streams the rest, so there is no reason to
        // take the keyboard away until it finishes.
        setStore({ isLoading: true });
        render(<ChatInterface />);

        const input = screen.getByPlaceholderText('Add another message…');
        expect(input).not.toBeDisabled();

        fireEvent.change(input, { target: { value: 'and colour by community' } });
        fireEvent.keyDown(input, { key: 'Enter', code: 'Enter' });

        expect(mockSendMessage).toHaveBeenCalledWith('and colour by community', null);
    });

    it('says how many messages are waiting for the current turn', () => {
        setStore({
            isLoading: true,
            messages: [{ id: 'l1', role: 'user', content: 'later', status: 'queued' }],
        });
        render(<ChatInterface />);

        expect(screen.getByText(/1 message waiting/)).toBeInTheDocument();
    });

    it('shows backend progress as steps, not as thinking', () => {
        setStore({
            isLoading: true,
            progressSteps: [{ label: 'Importing GraphML data', status: 'running' }],
        });
        render(<ChatInterface />);

        expect(screen.getByText('Importing GraphML data')).toBeInTheDocument();
        expect(screen.queryByText('Thinking')).not.toBeInTheDocument();
    });

    it('labels the model reasoning stream as Thinking', () => {
        setStore({ isLoading: true, thinkingMessage: 'I should compute centrality' });
        render(<ChatInterface />);

        expect(screen.getByText('Thinking')).toBeInTheDocument();
    });

    it('folds thought markup attached to a tool execution', () => {
        setStore({
            messages: [{
                id: 1,
                role: 'assistant',
                content: '<tool_execution_marker index="0"/>The result is ready.',
                tool_executions: [{
                    tool_name: 'analysis_degree_centrality',
                    status: 'completed',
                    thought: '<thought>I should compute centrality</thought>',
                }],
            }],
        });
        render(<ChatInterface />);

        fireEvent.click(screen.getByRole('button', { name: /Used 1 tool/ }));
        expect(screen.getByTitle('analysis_degree_centrality')).toBeInTheDocument();
        const toggle = screen.getByRole('button', { name: 'Thinking' });
        expect(toggle).toHaveAttribute('aria-expanded', 'false');
        expect(screen.queryByText('I should compute centrality')).not.toBeInTheDocument();
        expect(screen.queryByText(/<\/?thought>/)).not.toBeInTheDocument();

        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByText('I should compute centrality')).toBeInTheDocument();
    });

    it('applies composer__row--has-attach when network data is loaded', () => {
        useNetworkStore.mockImplementation((selector) => {
            const state = { nodes: [{ id: 'n1' }] };
            return typeof selector === 'function' ? selector(state) : state;
        });
        const { container } = render(<ChatInterface />);
        expect(container.querySelector('.composer__row--has-attach')).toBeInTheDocument();
        expect(screen.getByTitle('Upload GraphML')).toBeInTheDocument();
    });

    it('does not apply composer__row--has-attach when no network data is loaded', () => {
        const { container } = render(<ChatInterface />);
        expect(container.querySelector('.composer__row--has-attach')).not.toBeInTheDocument();
        expect(screen.queryByTitle('Upload GraphML')).not.toBeInTheDocument();
    });

    it('shows a new choice inside the conversation and allows a chat reply', () => {
        setStore({ messages: [{
            id: 10,
            role: 'assistant',
            content: '<tool_execution_marker index="0"/>Choose how to continue.',
            tool_executions: [{
                tool_name: 'ask_user', status: 'completed',
                result: { input_request: { id: 'question-1' } },
            }],
        }] });
        const { container } = render(<ChatInterface />);

        // No tabs: the form and the explanation are on screen together (ADR 0061).
        expect(screen.queryByRole('tab')).not.toBeInTheDocument();
        expect(screen.getByText('Choose how to continue.')).toBeInTheDocument();
        expect(screen.getByText('Choice form question-1')).toBeInTheDocument();
        expect(container.querySelector('[data-active-interaction]'))
            .toHaveTextContent('Choice form question-1');

        // Typing with the question on screen answers it, by its id (ADR 0039).
        const input = screen.getByPlaceholderText('Answer the question…');
        fireEvent.change(input, { target: { value: 'something else' } });
        fireEvent.keyDown(input, { key: 'Enter', shiftKey: false, code: 'Enter' });
        expect(mockSendMessage).toHaveBeenCalledWith(
            'something else', { input_request_id: 'question-1' },
        );
    });

    it('shows a new tuning panel inside the conversation', () => {
        setStore({ messages: [{
            id: 11,
            role: 'assistant',
            content: '<tool_execution_marker index="0"/>Adjust the layout.',
            tool_executions: [{
                tool_name: 'offer_parameter_tuning', status: 'completed',
                result: { parameter_tuning: { id: 'tuning-1' } },
            }],
        }] });
        const { container } = render(<ChatInterface />);

        expect(screen.queryByRole('tab')).not.toBeInTheDocument();
        expect(screen.getByText('Adjust the layout.')).toBeInTheDocument();
        expect(container.querySelector('[data-active-interaction]'))
            .toHaveTextContent('Tuning panel tuning-1');
    });

    it('keeps an unplaced active panel out of the folded actions list', () => {
        setStore({ messages: [{
            id: 12,
            role: 'assistant',
            content: 'Adjust the layout.',
            tool_executions: [{
                tool_name: 'offer_parameter_tuning', status: 'completed',
                result: { parameter_tuning: { id: 'tuning-2' } },
            }],
        }] });
        render(<ChatInterface />);

        expect(screen.getByText('Tuning panel tuning-2')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /Actions/ })).not.toBeInTheDocument();
    });

    it('marks only the latest reply\'s UI as active', () => {
        setStore({ messages: [
            {
                id: 20, role: 'assistant',
                content: '<tool_execution_marker index="0"/>First.',
                tool_executions: [{
                    tool_name: 'ask_user', status: 'completed',
                    result: { input_request: { id: 'old-question' } },
                }],
            },
            { id: 21, role: 'user', content: 'a' },
            {
                id: 22, role: 'assistant',
                content: '<tool_execution_marker index="0"/>Second.',
                tool_executions: [{
                    tool_name: 'ask_user', status: 'completed',
                    result: { input_request: { id: 'new-question' } },
                }],
            },
        ] });
        const { container } = render(<ChatInterface />);

        expect(screen.getByText('Choice form old-question')).toBeInTheDocument();
        const active = container.querySelectorAll('[data-active-interaction]');
        expect(active).toHaveLength(1);
        expect(active[0]).toHaveTextContent('Choice form new-question');
    });

    it('does not remount a reply when its streamed id becomes the stored one', () => {
        const reply = {
            id: 1700000000000, renderKey: '1700000000000', role: 'assistant',
            content: '<thought>why</thought>Answer.', tool_executions: [],
        };
        setStore({ messages: [reply] });
        const { rerender } = render(<ChatInterface />);
        fireEvent.click(screen.getByRole('button', { name: 'Thinking' }));
        expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute('aria-expanded', 'true');

        setStore({ messages: [{ ...reply, id: 55 }] });
        rerender(<ChatInterface />);
        // Still open: the message kept its component state.
        expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute('aria-expanded', 'true');
    });

    it('does not treat a closed panel as waiting for the user', () => {
        setStore({ messages: [{
            id: 13,
            role: 'assistant',
            content: '<tool_execution_marker index="0"/>Adjusted.',
            tool_executions: [{
                tool_name: 'offer_parameter_tuning', status: 'completed',
                result: { parameter_tuning: { id: 'tuning-3', closed: true } },
            }],
        }] });
        const { container } = render(<ChatInterface />);

        expect(screen.getByText('Tuning panel tuning-3')).toBeInTheDocument();
        expect(container.querySelector('[data-active-interaction] [data-interaction-open="true"]'))
            .not.toBeInTheDocument();
    });
});
