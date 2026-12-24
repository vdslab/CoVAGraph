import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ChatMessage from '../components/chat/ChatMessage';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { setLanguage } from '../i18n';

vi.mock('../stores/chatStore');
vi.mock('../hooks/useToolDescriptions', () => ({ default: () => ({}) }));
vi.mock('../stores/networkStore');
vi.mock('react-markdown', () => ({ default: ({ children }) => <div>{children}</div> }));
vi.mock('remark-gfm', () => ({ default: () => {} }));
vi.mock('remark-breaks', () => ({ default: () => {} }));

describe('ChatMessage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useChatStore.mockReturnValue({ chatId: 1, isLoading: false, messages: [], sendMessage: vi.fn() });
    useNetworkStore.mockImplementation((selector) => selector({ networkId: 1 }));
  });

  it('suppresses failed ask_user when a later ask_user succeeded in the same message', () => {
    const message = {
      role: 'model',
      content: '::tool-execution{index="0"}\n\nExplanation\n\n::tool-execution{index="1"}',
      tool_executions: [
        {
          tool_name: 'ask_user',
          status: 'failed',
          error: '1 validation error for InputForm',
        },
        {
          tool_name: 'ask_user',
          status: 'completed',
          result: {
            input_request: {
              id: 'req-1',
              chat_id: 1,
              status: 'pending',
              question: 'Select a view',
              fields: [
                {
                  id: 'goal',
                  label: 'Goal',
                  kind: 'select',
                  options: ['Opt 1', 'Opt 2'],
                },
              ],
            },
          },
        },
      ],
    };

    render(<ChatMessage message={message} />);

    // The validation error from the failed ask_user must be suppressed
    expect(screen.queryByText(/1 validation error for InputForm/i)).not.toBeInTheDocument();
    // The successful InputRequest should be present
    expect(screen.getByText('Select a view')).toBeInTheDocument();
  });

  it('renders failed tool errors when not a retried ask_user', () => {
    const message = {
      role: 'model',
      content: '::tool-execution{index="0"}',
      tool_executions: [
        {
          tool_name: 'analysis_pagerank',
          status: 'failed',
          error: 'Graph is disconnected',
        },
      ],
    };

    render(<ChatMessage message={message} />);
    // Folded away with the rest of the run, but the failure shows on the fold.
    expect(screen.getByText('1 failed')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Used 1 tool/ }));
    expect(screen.getByText('Graph is disconnected')).toBeInTheDocument();
  });

  it('folds consecutive tool calls into one line and keeps the answer outside', () => {
    setLanguage('ja');
    const message = {
      role: 'model',
      content: [
        '::tool-execution{index="0"}',
        '::tool-execution{index="1"}',
        '::tool-execution{index="2"}',
        '次数中心性でノードの大きさを変えました。',
      ].join('\n\n'),
      tool_executions: [
        { tool_name: 'tool_search', status: 'completed', started_at: '2026-01-01T00:00:00.000Z', completed_at: '2026-01-01T00:00:00.080Z' },
        { tool_name: 'analysis_degree_centrality', status: 'completed', started_at: '2026-01-01T00:00:00.000Z', completed_at: '2026-01-01T00:00:00.120Z' },
        { tool_name: 'visualization_set_node_size', status: 'completed' },
      ],
    };

    render(<ChatMessage message={message} />);
    const fold = screen.getByRole('button', { name: /3個のツールを使用/ });
    expect(fold).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByText('200ms')).toBeInTheDocument();
    expect(screen.queryByText(/analysis_/)).not.toBeInTheDocument();
    expect(screen.getByText('次数中心性でノードの大きさを変えました。')).toBeInTheDocument();

    fireEvent.click(fold);
    expect(screen.getByText(/analysis_/)).toBeInTheDocument();
    expect(screen.getByTitle('visualization_set_node_size')).toBeInTheDocument();
  });

  it('keeps a live run open and names the call in flight', () => {
    const message = {
      role: 'model',
      content: '::tool-execution{index="0"}\n\n::tool-execution{index="1"}',
      tool_executions: [
        { tool_name: 'tool_search', status: 'completed' },
        { tool_name: 'layout_forceatlas2', status: 'running' },
      ],
    };

    render(<ChatMessage message={message} streaming />);
    const fold = screen.getByRole('button', { name: /Running layout_forceatlas2/ });
    expect(fold).toHaveAttribute('aria-expanded', 'true');
  });

  it('splits runs around a question the user must answer', () => {
    const message = {
      role: 'model',
      content: '::tool-execution{index="0"}\n\n::tool-execution{index="1"}\n\n::tool-execution{index="2"}',
      tool_executions: [
        { tool_name: 'tool_search', status: 'completed' },
        {
          tool_name: 'ask_user',
          status: 'completed',
          result: { input_request: { id: 'r', chat_id: 1, status: 'pending', question: 'Which view?', fields: [] } },
        },
        { tool_name: 'analysis_pagerank', status: 'completed' },
      ],
    };

    render(<ChatMessage message={message} />);
    expect(screen.getAllByRole('button', { name: /Used 1 tool/ })).toHaveLength(2);
    expect(screen.getByText('Which view?')).toBeInTheDocument();
  });

  it('shows a failed turn as an error card with the raw error folded away', () => {
    render(<ChatMessage message={{
      role: 'model',
      content: ':::error{title="ClientError 404 NOT_FOUND"}\nModel was not found.\n\n```text\nraw repr\n```\n:::',
    }} />);

    expect(screen.getByRole('alert')).toHaveTextContent('ClientError 404 NOT_FOUND');
    expect(screen.getByText('Model was not found.')).toBeInTheDocument();
    expect(screen.queryByText('raw repr')).not.toBeInTheDocument();
    expect(screen.getByText('Details')).toBeInTheDocument();
  });
});
