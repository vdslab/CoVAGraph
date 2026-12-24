import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { setLanguage } from '../i18n';
import HomePage from '../pages/HomePage';
import PrivacyPage from '../pages/PrivacyPage';
import { useAuthStore } from '../stores/authStore';

vi.mock('../components/ChatList', () => ({ default: () => null }));

const signedIn = (user) => act(() => useAuthStore.setState({
  user, isAuthenticated: Boolean(user), isLoading: false,
}));

describe('the privacy page', () => {
  beforeEach(() => signedIn(null));

  it.each([[null], [{ username: 'u', language: 'en' }]])('is linked from Home (%o)', (user) => {
    signedIn(user);
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    expect(screen.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', '/privacy');
  });

  it('is written in both languages, with the same sections', () => {
    act(() => setLanguage('en'));
    const { unmount } = render(<PrivacyPage />);
    const english = screen.getAllByRole('heading').length;
    const items = screen.getAllByRole('listitem').length;
    unmount();
    act(() => setLanguage('ja'));
    render(<PrivacyPage />);
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('プライバシー');
    expect(screen.getAllByRole('heading')).toHaveLength(english);
    expect(screen.getAllByRole('listitem')).toHaveLength(items);
  });
});
