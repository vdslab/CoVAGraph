import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AdminChatPage from '../pages/AdminChatPage';
import AdminPage from '../pages/AdminPage';
import * as api from '../services/api';

vi.mock('../services/api', async () => {
  const actual = await vi.importActual('../services/api');
  return {
    ...actual,
    getAdminChat: vi.fn(),
    getAdminChats: vi.fn(),
    getAdminViewVersionThumbnail: vi.fn(),
    exportAdminChat: vi.fn(),
  };
});

describe('Admin view enhancements', () => {
  it('filters chats by presentation mode on AdminPage', async () => {
    api.getAdminChats.mockResolvedValue({
      data: [
        {
          id: 1,
          name: 'Chat A',
          username: 'u1',
          presentation_mode: 'ui',
          network: 'Net',
          turns: 2,
          tool_calls: 3,
          input_tokens: 100,
          output_tokens: 20,
          estimated_cost_usd: 0.01,
          last_active_at: '2026-12-23T08:00:00Z',
        },
        {
          id: 2,
          name: 'Chat B',
          username: 'u2',
          presentation_mode: 'text',
          network: 'Net',
          turns: 1,
          tool_calls: 1,
          input_tokens: 50,
          output_tokens: 10,
          estimated_cost_usd: 0.005,
          last_active_at: '2026-12-23T08:01:00Z',
        },
      ],
    });

    render(
      <MemoryRouter initialEntries={['/admin']}>
        <AdminPage />
      </MemoryRouter>
    );

    expect(await screen.findByText('Chat A')).toBeInTheDocument();
    expect(screen.getByText('Chat B')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Filter chats'), { target: { value: 'text' } });
    expect(screen.queryByText('Chat A')).not.toBeInTheDocument();
    expect(screen.getByText('Chat B')).toBeInTheDocument();
  });

  it('shows mode, version tag/commit, all view versions, and opens lightbox', async () => {
    const versionMeta = { commit: 'a93fbf5', tag: 'study-v1', describe: 'study-v1' };
    api.getAdminViewVersionThumbnail.mockResolvedValue({
      data: {
        thumbnail: {
          nodes: [[0, 0, '#1f77b4', false]],
          edges: [],
          total_nodes: 1,
        },
      },
    });
    api.getAdminChat.mockResolvedValue({
      data: {
        chat: { id: 42, name: 'Task 2', username: 'alice' },
        record: {
          chat_id: 42,
          presentation_mode: 'text',
          app_versions: [versionMeta],
          network: { root_name: 'Set X' },
          created_at: '2026-12-23T08:00:00Z',
          turns: [
            {
              index: 1,
              message_id: 10,
              reply_message_id: 11,
              user_message: '色分けして',
              reply: '分けました',
              sent_at: '2026-12-23T08:01:00Z',
              elapsed_ms: 1200,
              reply_time_is_lower_bound: false,
              app_version: versionMeta,
              tools: [],
              usage: null,
              trace: null,
            },
          ],
          view_versions: [
            {
              number: 1,
              message_id: null,
              source: 'initial',
              network_id: 8,
              network_name: 'Set X',
              layout: 'forceatlas2',
              styles: [],
              made_by: '',
              has_image: true,
              created_at: '2026-12-23T08:00:10Z',
            },
            {
              number: 2,
              message_id: 11,
              source: 'agent',
              network_id: 8,
              network_name: 'Set X',
              layout: 'forceatlas2',
              styles: ['node_color'],
              made_by: 'visualization_set_node_color',
              has_image: false,
              created_at: '2026-12-23T08:01:02Z',
            },
            {
              number: 3,
              message_id: null,
              source: 'panel',
              network_id: 8,
              network_name: 'Set X',
              layout: 'forceatlas2',
              styles: ['node_color'],
              made_by: 'tuning panel applied',
              has_image: true,
              created_at: '2026-12-23T08:02:00Z',
            },
          ],
          turns_without_reply: [],
          questions: [],
          tunings: [],
          tuning_changes: [],
          system_prompts: {},
        },
      },
    });

    render(
      <MemoryRouter initialEntries={['/admin/chats/42']}>
        <Routes>
          <Route path="/admin/chats/:id" element={<AdminChatPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText('text')).toBeInTheDocument();
    expect(screen.getByText('study-v1 (a93fbf5)')).toBeInTheDocument();

    const gallery = screen.getByRole('region', { name: 'Visualizations' });
    expect(within(gallery).getByText('#1 · initial')).toBeInTheDocument();
    expect(within(gallery).getByText('#2 · agent')).toBeInTheDocument();
    expect(within(gallery).getByText('#3 · panel')).toBeInTheDocument();

    const turn1Views = screen.getByLabelText('Visualizations for turn 1');
    expect(within(turn1Views).getByText('#2 · agent')).toBeInTheDocument();
    expect(within(turn1Views).getByText('#3 · panel')).toBeInTheDocument();

    fireEvent.click(within(gallery).getByRole('button', { name: /Open View #1/ }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('link', { name: /Image/ })).toHaveAttribute(
      'href',
      '/api/admin/chats/42/view-versions/1/image'
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close preview' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
