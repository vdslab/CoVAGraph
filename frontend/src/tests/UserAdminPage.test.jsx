import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import UserAdminPage from '../pages/UserAdminPage';
import * as api from '../services/api';

vi.mock('../services/api', async () => {
  const actual = await vi.importActual('../services/api');
  return {
    ...actual,
    getAdminUsers: vi.fn(),
    createAdminUser: vi.fn(),
    updateAdminUser: vi.fn(),
  };
});

describe('UserAdminPage', () => {
  it('lists existing users and creates a new user', async () => {
    api.getAdminUsers.mockResolvedValue({
      data: [
        { id: 1, username: 'admin', is_admin: true, language: 'ja', chat_count: 3 },
      ],
    });
    api.createAdminUser.mockResolvedValue({
      data: { id: 2, username: 'participant01', is_admin: false, language: 'en', chat_count: 0 },
    });

    render(
      <MemoryRouter>
        <UserAdminPage />
      </MemoryRouter>
    );

    const list = screen.getByRole('region', { name: 'Existing users' });
    expect(await within(list).findByText('admin')).toBeInTheDocument();
    expect(within(list).getByText('Administrator')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'participant01' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password123' } });
    fireEvent.change(screen.getByLabelText('Language'), { target: { value: 'en' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create user' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Created user participant01.');
    expect(api.createAdminUser).toHaveBeenCalledWith('participant01', 'password123', 'en');
    expect(within(list).getByText('participant01')).toBeInTheDocument();
  });

  it('shows each account\'s language and changes it in place', async () => {
    const rows = [
      { id: 1, username: 'admin', is_admin: true, language: 'ja', chat_count: 3 },
      { id: 2, username: 'guest', is_admin: false, language: 'en', chat_count: 0 },
    ];
    api.getAdminUsers.mockResolvedValue({ data: rows });
    api.updateAdminUser.mockResolvedValue({ data: { ...rows[1], language: 'ja' } });
    render(
      <MemoryRouter>
        <UserAdminPage />
      </MemoryRouter>
    );

    expect(await screen.findByLabelText('Language of admin')).toHaveValue('ja');
    const guest = screen.getByLabelText('Language of guest');
    expect(guest).toHaveValue('en');
    fireEvent.change(guest, { target: { value: 'ja' } });
    expect(api.updateAdminUser).toHaveBeenCalledWith(2, { language: 'ja' });
    await waitFor(() => expect(guest).toHaveValue('ja'));
  });

  it('shows server error message when creation fails', async () => {
    api.getAdminUsers.mockResolvedValue({ data: [] });
    api.createAdminUser.mockRejectedValue({
      response: { data: { detail: 'Username already registered' } },
    });

    render(
      <MemoryRouter>
        <UserAdminPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(api.getAdminUsers).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'existing' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create user' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Username already registered');
  });
});
