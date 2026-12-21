import { describe, it, expect } from 'vitest';
import { render, waitFor } from '@testing-library/react';
import Markdown from '../components/chat/Markdown';

describe('Markdown', () => {
  it('renders inline math', async () => {
    const { container } = render(<Markdown>{'A $\\rightarrow$ B'}</Markdown>);
    await waitFor(() => expect(container.querySelector('.katex')).not.toBeNull());
    expect(container.textContent).not.toContain('$');
  });

  it('shows a model-drawn HTML swatch as one colour chip and no markup', () => {
    const { container } = render(
      <Markdown>{'<span style="background-color:#1f77b4"></span> `#1f77b4`'}</Markdown>,
    );
    expect(container.querySelectorAll('.color-chip')).toHaveLength(1);
    expect(container.textContent).not.toContain('<span');
  });
});

describe('Japanese emphasis in chat replies', () => {
  it.each([
    ['これは**「重要」**です', '「重要」'],
    ['**DAG（有向非巡回グラフ）**として', 'DAG（有向非巡回グラフ）'],
    ['**重要：**次の操作', '重要：'],
    ['** 重要 **', '重要'],
    ['これは**通常**です', '通常'],
  ])('renders %s without adding spaces', (source, expected) => {
    const { container } = render(<Markdown>{source}</Markdown>);
    expect(container.querySelector('strong')?.textContent).toBe(expected);
    expect(container.textContent).toBe(source.replaceAll('**', '').trim());
  });

  it('keeps the conjunction between two bold phrases unstyled', () => {
    const { container } = render(<Markdown>{'**入力（件）**と**出力（件）**です'}</Markdown>);
    expect([...container.querySelectorAll('strong')].map(n => n.textContent))
      .toEqual(['入力（件）', '出力（件）']);
    expect(container.textContent).toBe('入力（件）と出力（件）です');
  });

  it('leaves incomplete markers alone and updates as the stream completes', () => {
    const { container, rerender } = render(<Markdown>{'**重要：'}</Markdown>);
    expect(container.textContent).toBe('**重要：');
    rerender(<Markdown>{'**重要：**続き'}</Markdown>);
    expect(container.querySelector('strong')?.textContent).toBe('重要：');
  });

  it('respects escapes, code, math and link destinations', async () => {
    const source = [
      '\\*\\* 例 \\*\\*、`** 例 **`、$a ** b ** c$',
      '[リンク](https://example.org/**a**)',
      '```',
      '** 例 **',
      '```',
    ].join('\n');
    const { container } = render(<Markdown>{source}</Markdown>);
    await waitFor(() => expect(container.querySelector('.katex')).not.toBeNull());
    expect(container.querySelector('strong')).toBeNull();
    expect(container.querySelector('a').getAttribute('href')).toBe('https://example.org/**a**');
    expect(container.querySelector('pre code').textContent.trim()).toBe('** 例 **');
  });
});
