import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import ChatInterface from '../components/ChatInterface';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { useViewVersionStore } from '../stores/viewVersionStore';
import { setLanguage } from '../i18n';

vi.mock('../stores/chatStore');
vi.mock('../stores/networkStore');
vi.mock('../hooks/useToolDescriptions', () => ({ default: () => ({}) }));

const renderChat = (chatPresentation) => {
  const state = {
    chatId: 392, chatPresentation, isLoading: false, progressSteps: [], llmProviders: [],
    fetchLlmProviders: vi.fn().mockResolvedValue([]), sendMessage: vi.fn(),
    chatUsage: { inputTokens: 0, outputTokens: 0, estimatedCostUsd: 0 },
    currentTurnUsage: { inputTokens: 0, outputTokens: 0, estimatedCostUsd: 0 },
    messages: [
      { id: 1, role: 'user', content: 'グループに分けて' },
      {
        id: 2, role: 'model', content: 'グループに分けました。',
        tool_executions: [{
          id: 1, tool_name: 'analysis_louvain_communities', status: 'completed', result: {},
        }],
      },
    ],
  };
  useChatStore.mockImplementation((selector) => (selector ? selector(state) : state));
  useNetworkStore.mockImplementation((selector) => selector({ nodes: [{ id: 'a' }] }));
  useViewVersionStore.setState({
    chatId: 392,
    load: vi.fn(),
    versions: [{ number: 1, message_id: 2 }, { number: 2, message_id: null }],
  });
  return render(<ChatInterface />);
};

beforeEach(() => vi.clearAllMocks());

// These cases read the Japanese screens.
beforeEach(() => setLanguage('ja'));

it('offers quick actions and the earlier view in UI mode', () => {
  renderChat('ui');
  expect(screen.getByRole('group', { name: '次の操作の候補' })).toBeInTheDocument();
  expect(screen.getByText('この表示に戻す')).toBeInTheDocument();
});

it('hides quick actions and keeps the earlier view in text mode', () => {
  renderChat('text');
  expect(screen.queryByRole('group', { name: '次の操作の候補' })).not.toBeInTheDocument();
  expect(screen.getByText('この表示に戻す')).toBeInTheDocument();
});
