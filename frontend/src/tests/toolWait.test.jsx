import { beforeEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import TurnStatus from '../components/chat/TurnStatus';
import { useChatStore } from '../stores/chatStore';
import { setLanguage } from '../i18n';

const NOTICE = /順番を待っています/;

describe('waiting for a calculation slot (ADR 0091)', () => {
  beforeEach(() => {
    setLanguage('ja');
    useChatStore.getState().beginTurn();
  });

  it('is shown under the running tool only while it waits', () => {
    const props = { isLoading: true, progressSteps: [], runningTool: { name: 'layout_spring' } };
    const { rerender } = render(<TurnStatus {...props} toolWaiting />);
    expect(screen.getByText('layout_spring')).toBeInTheDocument();
    expect(screen.getByText(NOTICE)).toBeInTheDocument();

    rerender(<TurnStatus {...props} toolWaiting={false} />);
    expect(screen.queryByText(NOTICE)).toBeNull();
  });

  it('is cleared when the tool or the turn ends, even if no event said so', () => {
    const { setToolWaiting, setRunningTool, endTurn } = useChatStore.getState();
    setToolWaiting(true);
    setRunningTool(null);
    expect(useChatStore.getState().toolWaiting).toBe(false);

    setToolWaiting(true);
    endTurn();
    expect(useChatStore.getState().toolWaiting).toBe(false);
  });
});
