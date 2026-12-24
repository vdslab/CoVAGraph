import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import UsageAdminPage from '../pages/UsageAdminPage';
import UserDetailPage from '../pages/UserDetailPage';
import { setLanguage } from '../i18n';
import { useChatStore } from '../stores/chatStore';
import { fillDays } from '../utils/usageDays';
import * as api from '../services/api';

vi.mock('../services/api', async () => ({
  ...(await vi.importActual('../services/api')),
  getAdminUsage: vi.fn(),
  getAdminUser: vi.fn(),
  getAdminChats: vi.fn(),
  updateAdminUser: vi.fn(),
  saveUsageTag: vi.fn(),
  deleteUsageTag: vi.fn(),
}));

const totals = (cost, input = 1000) => ({
  input_tokens: input, output_tokens: 100, cached_input_tokens: 0, cache_write_tokens: 0,
  reasoning_tokens: 0, estimated_cost_usd: cost, unpriced_count: 0, task_count: 1, request_count: 1,
});
const report = {
  since: '2026-12-01T00:00:00Z',
  until: null,
  totals: totals(5),
  by_user: [{ ...totals(4, 7777), user_id: 2, username: 'ann' }, { ...totals(1), user_id: null, username: null }],
  by_chat: [{ ...totals(3), chat_id: 9, chat_name: 'Task 1', username: 'ann' }],
  by_model: [{ ...totals(5), provider: 'google', model: 'gemini-helium' }],
  by_day: [{ ...totals(5), date: '2026-12-02' }],
  tags: [
    { id: 1, name: 'Pilot', starts_at: '2026-12-01T00:00:00Z', ends_at: '2026-12-10T00:00:00Z', section: totals(2), to_date: totals(5) },
    { id: 2, name: 'Main', starts_at: '2026-12-10T00:00:00Z', ends_at: null, section: totals(3), to_date: totals(3) },
  ],
};
const table = (name) => within(screen.getByRole('table', { name }));

describe('spending for administrators', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setLanguage('en');
    api.getAdminUsage.mockResolvedValue({ data: report });
  });

  it('shows who spent what, per chat, and narrows to a tag', async () => {
    render(<MemoryRouter><UsageAdminPage /></MemoryRouter>);
    expect(await screen.findByRole('link', { name: 'Task 1' })).toHaveAttribute('href', '/admin/chats/9');
    expect(table('By user').getByRole('link', { name: 'ann' })).toHaveAttribute('href', '/admin/users/2');
    expect(table('By user').getByText('7,777')).toBeInTheDocument();
    expect(table('By user').getByText('Deleted user')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Show the section of Pilot' }));
    await waitFor(() => expect(api.getAdminUsage).toHaveBeenLastCalledWith(expect.objectContaining({
      since: '2026-12-01T00:00:00.000Z', until: '2026-12-10T00:00:00.000Z', userId: undefined,
    })));
  });

  it('adds a tag and reloads', async () => {
    api.saveUsageTag.mockResolvedValue({ data: { id: 3 } });
    render(<MemoryRouter><UsageAdminPage /></MemoryRouter>);
    fireEvent.change(await screen.findByLabelText('Tag name'), { target: { value: 'Study' } });
    fireEvent.change(screen.getByLabelText('Starts at'), { target: { value: '2026-12-20T09:00' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add tag' }));
    await waitFor(() => expect(api.getAdminUsage).toHaveBeenCalledTimes(2));
    expect(api.saveUsageTag).toHaveBeenCalledWith({
      id: undefined, name: 'Study', starts_at: new Date('2026-12-20T09:00').toISOString(),
    });
  });

  it('is in Japanese for an administrator who uses Japanese', async () => {
    act(() => setLanguage('ja'));
    render(<MemoryRouter><UsageAdminPage /></MemoryRouter>);
    expect(await screen.findByRole('table', { name: 'ユーザー別' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '使用量と金額' })).toBeInTheDocument();
  });

  it('shows one account with its chats and changes its default model', async () => {
    const user = { id: 2, username: 'ann', language: 'ja', default_provider: null, default_model: null };
    useChatStore.setState({
      fetchLlmProviders: vi.fn().mockResolvedValue(),
      llmProviders: [{ id: 'google', label: 'Google', models: [{ id: 'gemini-helium', label: 'Helium' }] }],
    });
    api.getAdminUser.mockResolvedValue({ data: user });
    api.getAdminChats.mockResolvedValue({ data: [{ id: 9, name: 'Her chat', turns: 1, tool_calls: 0 }] });
    api.updateAdminUser.mockResolvedValue({
      data: { ...user, default_provider: 'google', default_model: 'gemini-helium' },
    });
    render(
      <MemoryRouter initialEntries={['/admin/users/2']}>
        <Routes><Route path="/admin/users/:id" element={<UserDetailPage />} /></Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByRole('link', { name: 'Her chat' })).toBeInTheDocument();
    expect(api.getAdminChats).toHaveBeenCalledWith('2');
    expect(api.getAdminUsage).toHaveBeenCalledWith(expect.objectContaining({ userId: 2 }));
    // Tags are edited on the page for everyone.
    await screen.findByRole('button', { name: 'Show the section of Main' });
    expect(screen.queryByLabelText('Tag name')).not.toBeInTheDocument();

    const model = screen.getByLabelText('Default model');
    fireEvent.change(model, { target: { value: 'google::gemini-helium' } });
    await waitFor(() => expect(model).toHaveValue('google::gemini-helium'));
    expect(api.updateAdminUser).toHaveBeenCalledWith(2, {
      default_provider: 'google', default_model: 'gemini-helium',
    });
  });
});

it('fills days up to an exclusive end', () => {
  const days = fillDays([], new Date(2026, 11, 1).toISOString(), new Date(2026, 11, 3).toISOString());
  expect(days.map((day) => day.date)).toEqual(['2026-12-01', '2026-12-02']);
});
