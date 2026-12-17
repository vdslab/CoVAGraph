// One line per trace event, for the admin view (ADR 0075). The event kinds and
// fields are those of backend/app/services/llm/trace.py.

const list = (items) => (items && items.length ? items.join(', ') : '—');

const preview = (text, length = 80) => {
  if (!text) return '';
  const flat = String(text).replace(/\s+/g, ' ').trim();
  return flat.length > length ? `${flat.slice(0, length)}…` : flat;
};

const SUMMARIES = {
  turn_start: (e) => [
    `${e.provider ?? ''}/${e.model ?? ''}`,
    e.answer_channel && `answer: ${e.answer_channel}`,
    `skills suggested: ${list(e.skills_suggested)}`,
  ],
  generation: (e) => [`${(e.tools || []).length} tools offered`, e.exposure_mode],
  model_response: (e) => [
    e.tool_calls?.length ? `calls ${list(e.tool_calls)}` : 'no calls',
    `${e.input_tokens ?? 0} in / ${e.output_tokens ?? 0} out`,
    preview(e.text),
  ],
  tool: (e) => [
    `${e.name} ${e.status}`,
    e.decision && e.decision !== 'allow' && `${e.decision} by ${e.decided_by}: ${preview(e.reason)}`,
    e.duration_ms != null && `${e.duration_ms} ms`,
    e.error && preview(e.error),
  ],
  continuation: (e) => [`requested by ${e.requested_by}`],
  budget_exhausted: () => ['tool budget used up'],
  turn_end: (e) => [
    `${e.iteration ?? 0} rounds`,
    // tools_run leaves out skill_load and tool_search, counted apart.
    `${e.tools_run ?? 0} tools + ${e.preparation_tools_run ?? 0} preparation`,
    `skills loaded: ${list(e.skills_loaded)}`,
    e.error && `error: ${preview(e.error)}`,
  ],
};

/** A short description of one trace event. */
export const summarizeEvent = (event) => {
  const parts = (SUMMARIES[event.event] || (() => []))(event);
  return parts.filter(Boolean).join(' · ');
};

/** What a reader looks for first in a turn's trace. */
export const traceHighlights = (events = []) => {
  const start = events.find((e) => e.event === 'turn_start') || {};
  const end = events.find((e) => e.event === 'turn_end') || {};
  const tools = events.filter((e) => e.event === 'tool');
  return {
    skillsSuggested: start.skills_suggested || [],
    skillsLoaded: end.skills_loaded || [],
    rounds: end.iteration ?? null,
    refused: tools.filter((e) => e.decision === 'deny' || e.decision === 'defer').length,
    error: end.error || null,
  };
};
