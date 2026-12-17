import { describe, expect, it } from 'vitest';
import { summarizeEvent, traceHighlights } from '../utils/adminTrace';

describe('summarizeEvent', () => {
  it('names a refused tool and the hook that refused it', () => {
    const line = summarizeEvent({
      event: 'tool',
      name: 'layout_spring',
      status: 'failed',
      decision: 'deny',
      decided_by: 'guard_network',
      reason: 'not this network',
      duration_ms: 3,
    });
    expect(line).toBe('layout_spring failed · deny by guard_network: not this network · 3 ms');
  });

  it('says when the model called nothing', () => {
    expect(summarizeEvent({ event: 'model_response', tool_calls: [], text: 'Done.' }))
      .toBe('no calls · 0 in / 0 out · Done.');
  });

  it('counts preparation apart from work at the end of a turn', () => {
    expect(summarizeEvent({
      event: 'turn_end', iteration: 5, tools_run: 4, preparation_tools_run: 3, skills_loaded: [],
    })).toBe('5 rounds · 4 tools + 3 preparation · skills loaded: —');
  });

  it('describes an unknown event as nothing', () => {
    expect(summarizeEvent({ event: 'later_kind' })).toBe('');
  });
});

describe('traceHighlights', () => {
  it('reads skills, rounds and refusals', () => {
    const highlights = traceHighlights([
      { event: 'turn_start', skills_suggested: ['layout'] },
      { event: 'tool', decision: 'defer' },
      { event: 'tool', decision: 'allow' },
      { event: 'turn_end', iteration: 3, skills_loaded: ['layout'], error: null },
    ]);
    expect(highlights).toEqual({
      skillsSuggested: ['layout'],
      skillsLoaded: ['layout'],
      rounds: 3,
      refused: 1,
      error: null,
    });
  });
});
