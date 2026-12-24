import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useLocation } from 'react-router-dom';
import App from '../App';
import { requestedPresentation } from '../hooks/useChatRoute';

vi.mock('../services/api', async (importOriginal) => ({
  ...await importOriginal(),
  getSession: vi.fn().mockResolvedValue({ data: null }),
  login: vi.fn().mockResolvedValue({}),
  getCurrentUser: vi.fn().mockResolvedValue({ data: { username: 'participant' } }),
}));

vi.mock('../pages/NetworkChatPage', () => ({
  default: function ChatDestination() {
    return <div>{requestedPresentation(useLocation().search) ?? 'default'} presentation</div>;
  },
}));

it('restores the requested presentation mode after sign-in', async () => {
  window.history.replaceState(null, '', '/chat/new?presentation=text');
  render(<App />);
  fireEvent.change(await screen.findByLabelText('Username'), { target: { value: 'participant' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

  expect(await screen.findByText('text presentation')).toBeVisible();
  expect(window.location.pathname + window.location.search).toBe('/chat/new?presentation=text');
});
