import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import App from '../App';
import ChatList from '../components/ChatList';
import NetworkChatPage from '../pages/NetworkChatPage';
import { requestedSample } from '../hooks/useChatRoute';
import { useChatStore } from '../stores/chatStore';
import { useNetworkStore } from '../stores/networkStore';
import { useAuthStore } from '../stores/authStore';

const apiMocks = vi.hoisted(() => ({
  getSession: vi.fn(),
  login: vi.fn(),
  register: vi.fn(),
  getCurrentUser: vi.fn(),
  createChat: vi.fn(),
  getChat: vi.fn(),
  getChatMessages: vi.fn(),
  getSampleNetworks: vi.fn(),
  loadSampleNetwork: vi.fn(),
  getChats: vi.fn(),
  processMessage: vi.fn(),
}));

vi.mock('../services/api', async (importOriginal) => ({
  ...await importOriginal(),
  ...apiMocks,
}));

const connectionState = vi.hoisted(() => ({ isConnected: false }));

vi.mock('../hooks/useChatConnection', () => ({
  useChatConnection: () => ({ isConnected: connectionState.isConnected, sseError: null }),
}));

vi.mock('../components/NetworkGraph', () => ({ default: () => <div data-testid="graph" /> }));
vi.mock('../components/LegendPanel', () => ({ default: () => null }));
vi.mock('../components/ChatInterface', () => ({
  default: ({ importing }) => <div data-testid="chat" data-importing={String(importing)} />,
}));
vi.mock('../components/NodeDetailsPanel', () => ({ default: () => null }));
vi.mock('../components/workspace/GraphToolbar', () => ({ default: () => null }));
vi.mock('../components/workspace/ChatListDrawer', () => ({ default: () => null }));
vi.mock('../components/workspace/ResizeHandle', () => ({ default: () => null }));

const LocationProbe = () => {
  const location = useLocation();
  return (
    <div
      data-testid="location-probe"
      data-path={location.pathname + location.search}
      data-initial-sample={location.state?.initialSample ?? ''}
    />
  );
};

beforeEach(() => {
  vi.clearAllMocks();
  connectionState.isConnected = false;
  useAuthStore.setState({ user: { username: 'participant' }, isAuthenticated: true, isLoading: false });
  useNetworkStore.getState().reset();
  useChatStore.setState({
    chatId: null,
    chatName: 'New Chat',
    chatPresentation: 'ui',
    messages: [],
    isLoading: false,
    importing: false,
    sampleNetworks: [
      {
        id: 'syllabus-info-sci',
        name: 'セットX：情報科学科の履修科目',
        description: 'テスト用',
        node_count: 457,
        edge_count: 6914,
        source_url: 'https://example.com',
        group: 'experiment',
      },
    ],
    sampleNetworksStatus: 'ready',
    sampleNetworksError: null,
  });
  apiMocks.getSession.mockResolvedValue({ data: null });
  apiMocks.getCurrentUser.mockResolvedValue({ data: { username: 'participant' } });
  apiMocks.login.mockResolvedValue({});
  apiMocks.register.mockResolvedValue({});
  apiMocks.createChat.mockResolvedValue({ data: { id: 42, name: 'New Chat', presentation_mode: 'text' } });
  apiMocks.getChat.mockResolvedValue({
    data: { id: 42, name: 'New Chat', presentation_mode: 'text', network: null },
  });
  apiMocks.getChatMessages.mockResolvedValue({ data: [] });
  apiMocks.getSampleNetworks.mockResolvedValue({ data: [] });
  apiMocks.loadSampleNetwork.mockResolvedValue({ status: 202 });
  apiMocks.getChats.mockResolvedValue({ data: [] });
});

describe('requestedSample', () => {
  it('parses the sample query parameter and ignores blank values', () => {
    expect(requestedSample('?sample=syllabus-info-sci')).toBe('syllabus-info-sci');
    expect(requestedSample('?presentation=text&sample=syllabus-master-division')).toBe('syllabus-master-division');
    expect(requestedSample('?sample=   ')).toBeUndefined();
    expect(requestedSample('?presentation=text')).toBeUndefined();
  });
});

describe('auth redirects preserving presentation and sample', () => {
  it('redirects back to /chat/new?presentation=text&sample=... after sign-in', async () => {
    useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false });
    window.history.replaceState(null, '', '/chat/new?presentation=text&sample=syllabus-info-sci');

    render(<App />);
    fireEvent.change(await screen.findByLabelText('Username'), { target: { value: 'participant' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    await waitFor(() => {
      expect(apiMocks.createChat).toHaveBeenCalledWith('New Chat', undefined, undefined, 'text');
    });
  });

  it('preserves the target URL across /login -> /register and after creating an account', async () => {
    useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false });
    window.history.replaceState(null, '', '/chat/new?presentation=text&sample=syllabus-info-sci');

    render(<App />);
    fireEvent.click(await screen.findByRole('link', { name: 'Sign up' }));
    await screen.findByRole('heading', { name: 'Create account' });
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'newuser' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    await waitFor(() => {
      expect(apiMocks.register).toHaveBeenCalledWith('newuser', 'password', 'en');
      expect(apiMocks.createChat).toHaveBeenCalledWith('New Chat', undefined, undefined, 'text');
    });
  });
});

describe('auto-loading sample from /chat/new', () => {
  it('waits for chat readiness and SSE connection, loads the sample once, and clears location.state', async () => {
    const view = render(
      <MemoryRouter initialEntries={['/chat/new?presentation=text&sample=syllabus-info-sci']}>
        <Routes>
          <Route path="/chat/:id" element={<><NetworkChatPage /><LocationProbe /></>} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(apiMocks.createChat).toHaveBeenCalledWith('New Chat', undefined, undefined, 'text');
      expect(screen.getByTestId('location-probe')).toHaveAttribute('data-path', '/chat/42');
      expect(screen.getByTestId('location-probe')).toHaveAttribute('data-initial-sample', 'syllabus-info-sci');
    });
    expect(apiMocks.loadSampleNetwork).not.toHaveBeenCalled();
    // A message sent before the sample has even been requested waits for it.
    expect(screen.getByTestId('chat')).toHaveAttribute('data-importing', 'true');
    apiMocks.processMessage.mockResolvedValue({ status: 202 });
    act(() => { useChatStore.getState().sendMessage('Colour the groups'); });

    connectionState.isConnected = true;
    await act(async () => {
      view.rerender(
        <MemoryRouter initialEntries={['/chat/new?presentation=text&sample=syllabus-info-sci']}>
          <Routes>
            <Route path="/chat/:id" element={<><NetworkChatPage /><LocationProbe /></>} />
          </Routes>
        </MemoryRouter>,
      );
    });

    await waitFor(() => {
      expect(apiMocks.loadSampleNetwork).toHaveBeenCalledTimes(1);
      expect(apiMocks.loadSampleNetwork).toHaveBeenCalledWith(42, 'syllabus-info-sci');
      expect(screen.getByTestId('location-probe')).toHaveAttribute('data-initial-sample', '');
    });
    expect(screen.getByTestId('chat')).toHaveAttribute('data-importing', 'true');

    // The import's turn ends: the message goes out, after the import's reply.
    expect(apiMocks.processMessage).not.toHaveBeenCalled();
    await act(async () => {
      useNetworkStore.setState({ nodes: [{ id: '1' }] });
      useChatStore.getState().addMessage({ id: 9, role: 'assistant', content: 'Loaded' });
    });
    expect(screen.getByTestId('chat')).toHaveAttribute('data-importing', 'false');
    expect(apiMocks.processMessage).toHaveBeenCalledExactlyOnceWith(42, 'Colour the groups');
    expect(useChatStore.getState().messages.map((m) => m.content))
      .toEqual(['Loaded', 'Colour the groups']);
  });
});

describe('ChatList New button presentation carry-over', () => {
  it('navigates to /chat/new?presentation=text when current chat is in text mode', async () => {
    useChatStore.setState({ chatPresentation: 'text' });
    render(
      <MemoryRouter initialEntries={['/chat/42']}>
        <Routes>
          <Route path="/chat/:id" element={<><ChatList currentChatId={42} /><LocationProbe /></>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'New' }));
    await waitFor(() => {
      expect(screen.getByTestId('location-probe')).toHaveAttribute('data-path', '/chat/new?presentation=text');
    });
  });

  it('navigates to /chat/new when current chat is in ui mode', async () => {
    useChatStore.setState({ chatPresentation: 'ui' });
    render(
      <MemoryRouter initialEntries={['/chat/42']}>
        <Routes>
          <Route path="/chat/:id" element={<><ChatList currentChatId={42} /><LocationProbe /></>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'New' }));
    await waitFor(() => {
      expect(screen.getByTestId('location-probe')).toHaveAttribute('data-path', '/chat/new');
    });
  });
});
