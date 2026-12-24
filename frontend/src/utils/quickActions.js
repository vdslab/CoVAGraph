import { isUnsent, latestInteraction, looksJapanese } from './chatInteraction';
import { getLanguage } from '../i18n';

/**
 * Fixed quick-action chips under the latest reply (ADR 0056).
 *
 * Chosen by rule from what the reply's tools did, never written by the model:
 * the same result always offers the same next steps, and every chip is a
 * request the agent can carry out. A chip only sends its message to the chat;
 * the agent decides how to do it. Next *analysis* steps stay with `ask_user`.
 */
export const MAX_QUICK_ACTIONS = 3;

const ACTIONS = {
  extract: {
    ja: ['この条件で抽出する', 'このフィルターで見えている部分を新しいネットワークとして抽出して表示して。'],
    en: ['Extract this', 'Extract what this filter shows as a new network and show it.'],
  },
  parent: {
    ja: ['元のネットワークに戻る', '元のネットワークに戻して。'],
    en: ['Back to the full network', 'Go back to the network this was extracted from.'],
  },
  thin: {
    ja: ['線を減らして見やすくする', 'エッジが多くて見にくいので、弱いエッジを減らしたい。'],
    en: ['Fewer edges', 'There are too many edges to read; thin out the weak ones.'],
  },
  compareLayouts: {
    ja: ['レイアウトを比べる', 'どのレイアウトがいいか、見比べて選びたい。'],
    en: ['Compare layouts', 'Let me compare layouts and choose one.'],
  },
  tuneLayout: {
    ja: ['配置を調整する', '今のレイアウトを調整するパネルを出して。'],
    en: ['Adjust the layout', 'Give me a panel to adjust the current layout.'],
  },
  granularity: {
    ja: ['分け方の細かさを変える', 'グループの分け方の細かさを調整したい。'],
    en: ['Change group size', 'I want to adjust how finely the groups are split.'],
  },
  emphasize: {
    ja: ['重要なノードを目立たせる', '重要度の高いノードを大きくして、名前を表示して。'],
    en: ['Emphasize key nodes', 'Make the most important nodes larger and label them.'],
  },
  filterRange: {
    ja: ['範囲で絞り込む', '値の範囲でノードやエッジを絞り込んで見たい。'],
    en: ['Filter by range', 'I want to filter nodes or edges by a range of values.'],
  },
  overview: {
    ja: ['全体の特徴を知る', 'このネットワークの全体の特徴を教えて。'],
    en: ['Overview', 'Tell me what this network looks like overall.'],
  },
  findKey: {
    ja: ['重要なノードを探す', '重要なノードを見つけたい。'],
    en: ['Find key nodes', 'I want to find the important nodes.'],
  },
  groups: {
    ja: ['グループに分けて見る', 'グループに分けて見たい。'],
    en: ['See groups', 'I want to see the network split into groups.'],
  },
};

const hasIssue = (executions, issue) => executions.some(
  (execution) => execution.result?.layout_quality?.issues?.includes(issue),
);

// Rules in priority order: the first matches fill the three places.
const RULES = [
  [(names) => names.has('visualization_set_filter'), ['extract']],
  [(names, executions) => hasIssue(executions, 'dense_edges'), ['thin']],
  [(names) => [...names].some((n) => n.startsWith('layout_') && n !== 'layout_suggest_parameters'),
    ['compareLayouts']],
  // Only force layouts have knobs (FORCE_LAYOUTS in hooks/builtin/tuning.py).
  [(names) => [...names].some((n) => FORCE_LAYOUTS.has(n)), ['tuneLayout']],
  [(names) => [...names].some((n) => n.includes('communit')), ['granularity']],
  [(names) => [...names].some((n) => /centrality|pagerank|hits/.test(n)), ['emphasize']],
  [(names) => names.has('visualization_switch_network'), ['parent']],
  [(names) => [...names].some((n) => n.startsWith('analysis_')), ['filterRange']],
];

const FORCE_LAYOUTS = new Set(['layout_forceatlas2', 'layout_spring', 'layout_arf']);

const DEFAULTS = ['overview', 'findKey', 'groups'];

export const quickActionsFor = (messages) => {
  const latest = messages.findLast((message) => !isUnsent(message));
  if (!['assistant', 'model'].includes(latest?.role)) return [];
  // A question on screen is the next step; chips would compete with it.
  if (latestInteraction(messages)?.kind === 'choice') return [];

  const executions = (latest.tool_executions ?? []).filter((e) => e.status !== 'failed');
  const names = new Set(executions.map((e) => e.tool_name).filter(Boolean));
  const chosen = [];
  for (const [matches, ids] of RULES) {
    if (matches(names, executions)) chosen.push(...ids.filter((id) => !chosen.includes(id)));
  }
  const ids = (chosen.length ? chosen : DEFAULTS).slice(0, MAX_QUICK_ACTIONS);
  // The chip is part of the screen; the message it sends belongs to the
  // conversation, whose language it must not change (ADR 0085).
  const conversation = looksJapanese(latest.content) ? 'ja' : 'en';
  return ids.map((id) => ({
    id,
    label: ACTIONS[id][getLanguage()][0],
    message: ACTIONS[id][conversation][1],
  }));
};
