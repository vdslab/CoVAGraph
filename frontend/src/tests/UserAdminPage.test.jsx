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
  };
});

describe('UserAdminPage', () => {
  it('lists existing users and creates a new user', async () => {
    api.getAdminUsers.mockResolvedValue({
      data: [
        { id: 1, username: 'admin', is_admin: true, chat_count: 3 },
      ],
    });
    api.createAdminUser.mockResolvedValue({
      data: { id: 2, username: 'participant01', is_admin: false, chat_count: 0 },
    });

    render(
      <MemoryRouter>
        <UserAdminPage />
      </MemoryRouter>
    );

    const list = screen.getByRole('region', { name: 'Existing users' });
    expect(await within(list).findByText('admin')).toBeInTheDocument();
    expect(within(list).getByText('Admin')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'participant01' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create user' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Created user participant01.');
    expect(api.createAdminUser).toHaveBeenCalledWith('participant01', 'password123');
    expect(within(list).getByText('participant01')).toBeInTheDocument();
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
