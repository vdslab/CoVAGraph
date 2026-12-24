import { describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ja from '../i18n/ja';
import { getLanguage, setLanguage, t, translateMessage } from '../i18n';
import SettingsPage from '../pages/SettingsPage';
import * as api from '../services/api';
import { useAuthStore } from '../stores/authStore';

vi.mock('../services/api', async () => ({
  ...(await vi.importActual('../services/api')),
  updateUserSettings: vi.fn(),
}));

const sources = Object.entries(
  import.meta.glob(['../**/*.{js,jsx}', '!../tests/**', '!../i18n/ja.js'], {
    query: '?raw', import: 'default', eager: true,
  }),
);

describe('the Japanese dictionary', () => {
  it('covers every sentence passed to t()', () => {
    const literal = /\bt\((?:[^()'"]*\? ?)?\s*(?:'([^']+)'|"([^"]+)")(?:\s*: '([^']+)')?/g;
    const missing = sources.flatMap(([file, source]) => [...source.matchAll(literal)]
      .flatMap((match) => match.slice(1).filter(Boolean))
      .filter((english) => !(english in ja))
      .map((english) => `${file}: ${english}`));
    expect(missing).toEqual([]);
  });

  it('keeps every placeholder', () => {
    const names = (text) => (text.match(/\{\w+\}/g) ?? []).sort();
    for (const [english, japanese] of Object.entries(ja)) {
      expect(names(japanese), english).toEqual(names(english));
    }
  });
});

describe('the language of the screens', () => {
  it('follows the account, and the browser once signed out', () => {
    act(() => useAuthStore.setState({ user: { username: 'u', language: 'ja' } }));
    expect(getLanguage()).toBe('ja');
    expect(document.documentElement.lang).toBe('ja');
    act(() => useAuthStore.setState({ user: null }));
    expect(getLanguage()).toBe('en');
  });

  it('shows English for a sentence without a translation', () => {
    setLanguage('ja');
    expect(t('Not in the dictionary {n}', { n: 3 })).toBe('Not in the dictionary 3');
  });

  it('translates what the backend refuses with', () => {
    setLanguage('ja');
    expect(translateMessage('File too large. Maximum size is 50MB.'))
      .toBe('ファイルが大きすぎます。50MB までアップロードできます。');
    expect(translateMessage('rendered 34 nodes, 78 edges; louvain_community: 4 categories'))
      .toBe('34 ノード、78 エッジを描画（louvain_community: 4 種類）');
    expect(translateMessage('Something new')).toBe('Something new');
  });

  it('changes at once when picked in the settings', async () => {
    act(() => useAuthStore.setState({ user: { username: 'u', language: 'en' } }));
    api.updateUserSettings.mockResolvedValue({ data: { username: 'u', language: 'ja' } });
    render(<MemoryRouter><SettingsPage /></MemoryRouter>);
    fireEvent.change(screen.getByLabelText('Language'), { target: { value: 'ja' } });
    await waitFor(() => expect(screen.getByRole('heading', { name: '設定' })).toBeInTheDocument());
    expect(api.updateUserSettings).toHaveBeenCalledWith({ language: 'ja' });
    expect(screen.getByLabelText('言語')).toHaveValue('ja');
    act(() => useAuthStore.setState({ user: null }));
  });
});
