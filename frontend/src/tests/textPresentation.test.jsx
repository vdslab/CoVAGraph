import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import ToolCall from '../components/chat/ToolCall';
import InputRequestText from '../components/chat/InputRequestText';
import TuningText from '../components/chat/TuningText';
import api from '../services/api';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { answersByNumber } from '../utils/chatInteraction';
import { requestedPresentation } from '../hooks/useChatRoute';
import { setLanguage } from '../i18n';

// ADR 0069: the same question and panel, written out as text.
vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal();
  Object.assign(actual.default, { get: vi.fn(), post: vi.fn() });
  return actual;
});
vi.mock('../stores/chatStore');
vi.mock('../stores/networkStore');
vi.mock('../hooks/useToolDescriptions', () => ({ default: () => ({}) }));

const question = {
  id: 'q1', chat_id: 1, network_id: 1, status: 'pending',
  question: 'どの分析から始めますか？',
  fields: [{
    id: 'goal', label: '分析の目的', kind: 'select',
    options: ['中心性', 'コミュニティ', '経路'],
    preview_layouts: { 中心性: 'forceatlas2', コミュニティ: 'circular', 経路: 'spring' },
  }],
};

const tuning = {
  id: 't1', chat_id: 1, network_id: 1, status: 'active',
  question: '見え方を調整できます',
  fields: [{
    id: 'analysis_louvain.resolution', tool: 'analysis_louvain', argument: 'resolution',
    kind: 'slider', label: '分け方の細かさ', minimum: 0.5, maximum: 2, step: 0.1,
    low_label: '大きなまとまり', high_label: '細かいまとまり',
    rationale: '密な部分が二つに割れているため',
  }],
  values: { 'analysis_louvain.resolution': 1 },
  suggested_values: { 'analysis_louvain.resolution': 1.2 },
};

let chatPresentation;
beforeEach(() => {
  vi.clearAllMocks();
  chatPresentation = 'ui';
  useChatStore.mockImplementation((selector) => selector({
    chatId: 1, isLoading: false, messages: [], sendMessage: vi.fn(), chatPresentation,
  }));
  useNetworkStore.mockImplementation((selector) => selector({ networkId: 1, setNetworkData: vi.fn() }));
  api.get.mockResolvedValue({ data: question });
});

// These cases read the Japanese screens.
beforeEach(() => setLanguage('ja'));

describe('text presentation', () => {
  it('lists the options in the card order, numbered, with no controls or previews', () => {
    render(<InputRequestText request={question} />);
    const items = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(items.map((item) => item.textContent)).toEqual(['中心性', 'コミュニティ', '経路']);
    expect(screen.getByRole('list').tagName).toBe('OL');
    expect(screen.getByText('番号か文章で答えてください。')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.queryByRole('radio')).toBeNull();
    expect(screen.queryByRole('img')).toBeNull();
  });

  it('carries the same option details as the card', () => {
    const detailed = { ...question, fields: [{
      ...question.fields[0],
      option_details: ['次数', 'Louvain法', '最短経路'].map((calculation) => ({ calculation, display: '色' })),
    }] };
    render(<InputRequestText request={detailed} />);
    const items = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(items[1]).toHaveTextContent('コミュニティ計算：Louvain法表示：色');
  });

  it('does not number a question that a number cannot answer', () => {
    const twoFields = {
      ...question,
      fields: [
        { id: 'a', label: '方法', kind: 'select', options: ['A', 'B'] },
        { id: 'n', label: '反復', kind: 'slider', minimum: 10, maximum: 100 },
      ],
    };
    render(<InputRequestText request={twoFields} />);
    expect(screen.getByRole('list').tagName).toBe('UL');
    expect(screen.getByText('反復（範囲 10–100）')).toBeInTheDocument();
    expect(screen.getByText('チャットで答えてください。')).toBeInTheDocument();
    expect(answersByNumber(twoFields)).toBe(false);
    expect(answersByNumber(question)).toBe(true);
  });

  it('writes out what the tuning panel shows, suggestion and reason included', () => {
    render(<TuningText tuning={tuning} />);
    expect(screen.getByText('resolution')).toBeInTheDocument();
    expect(screen.getByText(/分け方の細かさ/)).toHaveTextContent('現在 1.0');
    expect(screen.getByText(/分け方の細かさ/)).toHaveTextContent('範囲 0.5–2.0');
    expect(screen.getByText(/推奨/)).toHaveTextContent('推奨 1.2: 密な部分が二つに割れているため');
    expect(screen.getByText(/大きなまとまり/)).toHaveTextContent('0.5 大きなまとまり ↔ 2 細かいまとまり');
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.queryByRole('slider')).toBeNull();
  });

  it('ToolCall picks the text form only in a text chat', () => {
    const asking = { tool_name: 'ask_user', status: 'completed', result: { input_request: question } };
    const offering = { tool_name: 'offer_parameter_tuning', status: 'completed', result: { parameter_tuning: tuning } };

    const { container, unmount } = render(<><ToolCall execution={asking} /><ToolCall execution={offering} /></>);
    expect(container.querySelectorAll('[data-presentation="text"]')).toHaveLength(0);
    unmount();
    api.get.mockClear();

    chatPresentation = 'text';
    const text = render(<><ToolCall execution={asking} /><ToolCall execution={offering} /></>);
    expect(text.container.querySelectorAll('[data-presentation="text"]')).toHaveLength(2);
    expect(api.get).not.toHaveBeenCalled();
  });

  it('takes the mode only from an explicit presentation parameter', () => {
    expect(requestedPresentation('?presentation=text')).toBe('text');
    expect(requestedPresentation('?presentation=ui')).toBe('ui');
    expect(requestedPresentation('?presentation=cards')).toBeUndefined();
    expect(requestedPresentation('')).toBeUndefined();
  });
});
