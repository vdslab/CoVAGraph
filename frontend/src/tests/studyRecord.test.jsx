import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import ChatInterface from '../components/ChatInterface';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { useViewVersionStore } from '../stores/viewVersionStore';
import { studyFormUrl } from '../utils/studyForm';
import { setLanguage } from '../i18n';

// ADR 0072: what a study deployment adds to the chat, and what it hides.
vi.mock('../stores/chatStore');
vi.mock('../stores/networkStore');
vi.mock('../hooks/useToolDescriptions', () => ({ default: () => ({}) }));

const FORM = 'https://docs.google.com/forms/d/e/XXX/viewform?usp=pp_url&entry.123={chat_id}';

const renderChat = (chatPresentation) => {
  const state = {
    chatId: 392, chatPresentation, isLoading: false, progressSteps: [], llmProviders: [],
    fetchLlmProviders: vi.fn().mockResolvedValue([]), sendMessage: vi.fn(),
    chatUsage: { inputTokens: 0, outputTokens: 0, estimatedCostUsd: 0 },
    currentTurnUsage: { inputTokens: 0, outputTokens: 0, estimatedCostUsd: 0 },
    messages: [
      { id: 1, role: 'user', content: '秘密の依頼文' },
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
afterEach(() => vi.unstubAllEnvs());

// These cases read the Japanese screens.
beforeEach(() => setLanguage('ja'));

describe.each(['ui', 'text'])('study record in %s mode', (mode) => {
  it('changes nothing while VITE_STUDY_FORM_URL is unset', () => {
    vi.stubEnv('VITE_STUDY_FORM_URL', '');
    renderChat(mode);
    expect(screen.queryByText(/チャットID/)).toBeNull();
    expect(screen.queryByText('回答フォームを開く')).toBeNull();
    expect(screen.getByRole('group', { name: '次の操作の候補' })).toBeInTheDocument();
    expect(screen.getByText('この表示に戻す')).toBeInTheDocument();
  });

  it('shows the ID and the form link, and hides the other adjusting buttons, when set', () => {
    vi.stubEnv('VITE_STUDY_FORM_URL', FORM);
    renderChat(mode);
    expect(screen.getByText('392')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: /回答フォームを開く/ });
    expect(link).toHaveAttribute('href', FORM.replace('{chat_id}', '392'));
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.queryByRole('group', { name: '次の操作の候補' })).toBeNull();
    expect(screen.queryByText('この表示に戻す')).toBeNull();
  });
});

it('copies the chat ID alone', async () => {
  vi.stubEnv('VITE_STUDY_FORM_URL', FORM);
  const writeText = vi.fn().mockResolvedValue();
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
  renderChat('ui');
  fireEvent.click(screen.getByRole('button', { name: 'チャットIDをコピー' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'コピーしました' })).toBeInTheDocument());
  expect(writeText).toHaveBeenCalledWith('392');
  vi.unstubAllGlobals();
});

it('links only to an http(s) template that can carry the ID', () => {
  vi.stubEnv('VITE_STUDY_FORM_URL', 'https://example.com/form?e=%7Bchat_id%7D');
  expect(studyFormUrl(7)).toBe('https://example.com/form?e=7');
  vi.stubEnv('VITE_STUDY_FORM_URL', 'https://example.com/form');
  expect(studyFormUrl(7)).toBeNull();
  vi.stubEnv('VITE_STUDY_FORM_URL', 'javascript:alert({chat_id})');
  expect(studyFormUrl(7)).toBeNull();
});
