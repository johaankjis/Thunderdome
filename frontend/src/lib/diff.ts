export type DiffLineKind = 'meta' | 'hunk' | 'add' | 'remove' | 'context';

export interface DiffLine {
  index: number;
  kind: DiffLineKind;
  marker: '+' | '-' | ' ' | '@' | '';
  oldLine: number | null;
  newLine: number | null;
  content: string;
}

const HUNK_HEADER_RE = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/;

export function parseUnifiedDiff(patch: string | null): DiffLine[] {
  if (!patch || patch.trim().length === 0) {
    return [];
  }

  const normalized = patch.replace(/\r\n/g, '\n');
  const rawLines = normalized.split('\n');
  if (rawLines.length > 0 && rawLines[rawLines.length - 1] === '') {
    rawLines.pop();
  }

  const lines: DiffLine[] = [];
  let oldNum: number | null = null;
  let newNum: number | null = null;

  rawLines.forEach((raw, index) => {
    if (
      raw.startsWith('diff --git ') ||
      raw.startsWith('index ') ||
      raw.startsWith('--- ') ||
      raw.startsWith('+++ ') ||
      raw.startsWith('new file mode ') ||
      raw.startsWith('deleted file mode ') ||
      raw.startsWith('rename from ') ||
      raw.startsWith('rename to ') ||
      raw.startsWith('Binary files ')
    ) {
      lines.push({
        index,
        kind: 'meta',
        marker: '',
        oldLine: null,
        newLine: null,
        content: raw,
      });
      return;
    }

    const hunkMatch = HUNK_HEADER_RE.exec(raw);
    if (hunkMatch) {
      oldNum = Number.parseInt(hunkMatch[1] ?? '1', 10);
      newNum = Number.parseInt(hunkMatch[2] ?? '1', 10);
      lines.push({
        index,
        kind: 'hunk',
        marker: '@',
        oldLine: null,
        newLine: null,
        content: raw,
      });
      return;
    }

    if (raw.startsWith('+')) {
      const currentNew = newNum;
      if (newNum !== null) {
        newNum += 1;
      }
      lines.push({
        index,
        kind: 'add',
        marker: '+',
        oldLine: null,
        newLine: currentNew,
        content: raw.slice(1),
      });
      return;
    }

    if (raw.startsWith('-')) {
      const currentOld = oldNum;
      if (oldNum !== null) {
        oldNum += 1;
      }
      lines.push({
        index,
        kind: 'remove',
        marker: '-',
        oldLine: currentOld,
        newLine: null,
        content: raw.slice(1),
      });
      return;
    }

    if (raw.startsWith('\\ ')) {
      lines.push({
        index,
        kind: 'meta',
        marker: '',
        oldLine: null,
        newLine: null,
        content: raw,
      });
      return;
    }

    const currentOld = oldNum;
    const currentNew = newNum;
    if (oldNum !== null) {
      oldNum += 1;
    }
    if (newNum !== null) {
      newNum += 1;
    }
    lines.push({
      index,
      kind: 'context',
      marker: ' ',
      oldLine: currentOld,
      newLine: currentNew,
      content: raw.startsWith(' ') ? raw.slice(1) : raw,
    });
  });

  return lines;
}
