import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import InputRequest from '../components/chat/InputRequest';
import api from '../services/api';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { setLanguage } from '../i18n';

// The real request helpers, over a mocked HTTP client.
vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal();
  Object.assign(actual.default, { get: vi.fn(), post: vi.fn() });
  return actual;
});
vi.mock('../stores/chatStore');
vi.mock('../stores/networkStore');
const request = {
  id: 'question-1', chat_id: 1, status: 'pending', question: '分析条件を選択',
  fields: [
    { id: 'method', label: '分析目的', kind: 'select', options: ['経路', '中心性'] },
    { id: 'iterations', label: '反復回数', kind: 'slider', minimum: 10, maximum: 100, step: 10 },
    { id: 'metrics', label: '比較する指標', kind: 'multiselect', options: ['次数', '媒介'] },
  ],
};
let sendMessage;
beforeEach(() => {
  vi.clearAllMocks();
  sendMessage = vi.fn().mockResolvedValue(true);
  useChatStore.mockImplementation((selector) => selector({ chatId: 1, isLoading: false, messages: [], sendMessage }));
  useNetworkStore.mockImplementation((selector) => selector({ networkId: 1 }));
  api.get.mockResolvedValue({ data: request });
});

// These cases read the Japanese screens.
beforeEach(() => setLanguage('ja'));

describe('InputRequest', () => {
  it('waits for validation and submits only after an explicit click', async () => {
    render(<InputRequest request={request} />);
    expect(screen.getByRole('button')).toBeDisabled();
    await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
    expect(sendMessage).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText('経路'));
    fireEvent.change(screen.getByLabelText('反復回数'), { target: { value: '30' } });
    fireEvent.click(screen.getByLabelText('次数'));
    fireEvent.click(screen.getByRole('button'));
    await waitFor(() => expect(sendMessage).toHaveBeenCalledWith(
      expect.stringContaining('反復回数: 30'),
      { input_request_id: 'question-1', input_values: { method: '経路', iterations: 30, metrics: ['次数'] } },
    ));
    expect(await screen.findByText(/回答済み/)).toBeInTheDocument();
  });

  it('does not allow answering expired requests after reload', async () => {
    api.get.mockResolvedValue({ data: { ...request, status: 'expired' } });
    render(<InputRequest request={request} />);
    expect(await screen.findByText(/この質問は現在の分析では利用できません/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows a recoverable error when validation cannot be loaded', async () => {
    api.get.mockRejectedValue(new Error('offline'));
    render(<InputRequest request={request} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('offline');
    expect(screen.getByRole('button')).toBeDisabled();
  });
});

it('offers three candidates plus Other and sends custom text explicitly', async () => {
  const form = { ...request, fields: [
    { id: 'goal', label: '分析目的', kind: 'select', options: ['属性', '中心性', 'コミュニティ'] },
  ] };
  api.get.mockResolvedValue({ data: form });
  render(<InputRequest request={form} />);
  await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
  expect(screen.getAllByRole('radio')).toHaveLength(4); // three candidates + Other
  fireEvent.click(screen.getByLabelText('その他（自由記述）'));
  const custom = screen.getByLabelText('分析目的: その他の内容');
  expect(custom).toBeRequired();
  fireEvent.click(screen.getByRole('button'));
  expect(sendMessage).not.toHaveBeenCalled();
  fireEvent.change(custom, { target: { value: '二つのクラブの橋渡しを比較' } });
  fireEvent.click(screen.getByRole('button'));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledWith(
    expect.stringContaining('Other: 二つのクラブの橋渡しを比較'),
    { input_request_id: 'question-1', input_values: { goal: { other: '二つのクラブの橋渡しを比較' } } },
  ));
  expect(await screen.findByText(/回答済み/)).toBeInTheDocument();
  expect(screen.getByText(/二つのクラブの橋渡しを比較/)).toBeInTheDocument();
});

it('discards custom input when switching back to a candidate', async () => {
  const form = { ...request, fields: [request.fields[0]] };
  api.get.mockResolvedValue({ data: form });
  render(<InputRequest request={form} />);
  await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
  fireEvent.click(screen.getByLabelText('その他（自由記述）'));
  fireEvent.change(screen.getByLabelText('分析目的: その他の内容'), { target: { value: '使わない文章' } });
  fireEvent.click(screen.getByLabelText('経路'));
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button'));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledWith(
    expect.not.stringContaining('使わない文章'),
    { input_request_id: 'question-1', input_values: { method: '経路' } },
  ));
});

it('renders a persisted custom answer after reload', async () => {
  api.get.mockResolvedValue({ data: { ...request, status: 'answered', answer: { method: { other: 'club別の比較' } } } });
  render(<InputRequest request={request} />);
  expect(await screen.findByText(/回答済み/)).toBeInTheDocument();
  expect(screen.getByText(/その他: club別の比較/)).toBeInTheDocument();
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});

it('renders an English conversation without introducing Japanese UI text', async () => {
  setLanguage('en');
  const form = { ...request, question: 'What would you like to explore?', fields: [
    { id: 'analysis_goal', label: 'Analysis goal', kind: 'select', options: ['Compare clubs', 'Find hubs', 'Explore communities'] },
  ] };
  api.get.mockResolvedValue({ data: form });
  render(<InputRequest request={form} />);
  await waitFor(() => expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled());
  expect(screen.getByRole('radio', { name: 'Other (free text)' })).toBeInTheDocument();
  expect(screen.queryByRole('option')).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('Compare clubs'));
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledWith(
    'What would you like to explore?\nAnalysis goal: Compare clubs',
    { input_request_id: 'question-1', input_values: { analysis_goal: 'Compare clubs' } },
  ));
});

it('writes the form chrome in the language of the account', async () => {
  // Even around an English question (ADR 0085).
  const english = { ...request, question: 'Which measure?' };
  api.get.mockResolvedValue({ data: english });
  render(<InputRequest request={english} />);
  await waitFor(() => expect(screen.getByRole('button', { name: '決定' })).toBeEnabled());
  expect(screen.getByRole('radio', { name: 'その他（自由記述）' })).toBeInTheDocument();
  expect(screen.getByText('チャットで直接返信することもできます。')).toBeInTheDocument();
  expect(screen.queryByText(/Other \(free text\)/)).not.toBeInTheDocument();
  expect(screen.queryByText('Continue')).not.toBeInTheDocument();
});

it('marks the free-text card of a multi-select as selected once checked', async () => {
  const multi = {
    ...request,
    fields: [{ id: 'metrics', label: '比較する指標', kind: 'multiselect', options: ['次数', '媒介'] }],
  };
  api.get.mockResolvedValue({ data: multi });
  render(<InputRequest request={multi} />);
  const other = await screen.findByRole('checkbox', { name: 'その他（自由記述）' });
  await waitFor(() => expect(other).toBeEnabled());

  fireEvent.click(other);

  expect(other.closest('label')).toHaveClass('is-selected');
});

it('shows what each option calculates and displays, and answers with the option alone', async () => {
  const form = { ...request, fields: [{
    id: 'goal', label: '基準', kind: 'select', options: ['ハブ', '橋渡し'],
    option_details: [
      { calculation: '次数中心性', display: 'ノードの大きさ' },
      { calculation: '媒介中心性', display: 'ノードの色' },
    ],
  }] };
  api.get.mockResolvedValue({ data: form });
  render(<InputRequest request={form} />);
  await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
  const hub = screen.getByRole('radio', { name: 'ハブ' });
  expect(hub).toHaveAccessibleDescription(/計算：次数中心性.*表示：ノードの大きさ/);
  fireEvent.click(screen.getByText('表示：ノードの色'));
  fireEvent.click(screen.getByRole('button'));
  await waitFor(() => expect(sendMessage).toHaveBeenCalledWith(
    '分析条件を選択\n基準: 橋渡し',
    { input_request_id: 'question-1', input_values: { goal: '橋渡し' } },
  ));
});
