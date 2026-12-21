import { visit } from 'unist-util-visit';

const text = value => ({ type: 'text', value });

// CommonMark can pair the middle markers in **入力（件）**と**出力（件）**.
// Recover a run of plain text and strong nodes together, but only when it
// round-trips to the original source. Escapes and entities must stay literal.
function plainSource(node) {
  if (node.type === 'text') return node.value;
  if (node.type !== 'strong') return null;
  const parts = node.children.map(plainSource);
  return parts.includes(null) ? null : '**' + parts.join('') + '**';
}

function repair(source, original) {
  const result = [];
  let end = 0;
  let changed = false;
  for (const match of source.matchAll(/(?<!\*)\*\*([^*\r\n]+)\*\*(?!\*)/gu)) {
    const value = match[1].trim();
    const before = source.slice(end, match.index);
    // Do not guess the pairing of unfinished or nested Markdown.
    if (!value || before.includes('**')) return original;
    if (before) result.push(text(before));
    result.push({ type: 'strong', children: [text(value)] });
    end = match.index + match[0].length;
    changed ||= value !== match[1] || /[\p{P}\p{S}]/u.test(value[0] + value.at(-1));
  }
  if (!changed) return original;
  if (end < source.length) result.push(text(source.slice(end)));
  return result;
}

export default function remarkChatStrong() {
  return (tree, file) => {
    const source = String(file);
    if (!source.includes('**')) return;
    visit(tree, ['paragraph', 'heading', 'tableCell', 'link', 'emphasis', 'delete'], parent => {
      const children = [];
      let run = [];
      const flush = () => {
        if (!run.length) return;
        const raw = source.slice(run[0].position.start.offset, run.at(-1).position.end.offset);
        children.push(...repair(raw, run));
        run = [];
      };
      for (const child of parent.children) {
        const raw = child.position && source.slice(child.position.start.offset, child.position.end.offset);
        if (raw && plainSource(child) === raw) {
          run.push(child);
        } else {
          flush();
          children.push(child);
        }
      }
      flush();
      parent.children = children;
    });
  };
}
