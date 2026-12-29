import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DiffView } from '../components/DiffView';
import { parseUnifiedDiff } from '../lib/diff';

describe('Diff parsing and safe rendering', () => {
  it('parses unified diff line numbers and kinds', () => {
    const patch = [
      'diff --git a/app.py b/app.py',
      '--- a/app.py',
      '+++ b/app.py',
      '@@ -10,3 +10,3 @@',
      ' keep_line()',
      '-old_line()',
      '+new_line()',
    ].join('\n');

    const lines = parseUnifiedDiff(patch);
    expect(lines).toHaveLength(7);
    expect(lines[3]?.kind).toBe('hunk');
    expect(lines[4]).toMatchObject({ kind: 'context', oldLine: 10, newLine: 10, marker: ' ' });
    expect(lines[5]).toMatchObject({ kind: 'remove', oldLine: 11, newLine: null, marker: '-' });
    expect(lines[6]).toMatchObject({ kind: 'add', oldLine: null, newLine: 11, marker: '+' });
  });

  it('renders hostile HTML and script payloads safely as literal text', () => {
    const hostilePatch = [
      'diff --git a/xss.html b/xss.html',
      '--- a/xss.html',
      '+++ b/xss.html',
      '@@ -1,2 +1,2 @@',
      '-<img src=x onerror="alert(1)">',
      '+<script>alert("owned")</script>',
    ].join('\n');

    const { container } = render(
      <DiffView
        title="Sample Tool A"
        corner="a"
        patch={hostilePatch}
        status="published"
        linesAdded={1}
        linesRemoved={1}
        linesChanged={2}
      />,
    );

    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText('<script>alert("owned")</script>')).toBeInTheDocument();
    expect(screen.getByText('<img src=x onerror="alert(1)">')).toBeInTheDocument();

    // Verify added/removed markers exist beyond color alone.
    expect(screen.getByText('Added:')).toBeInTheDocument();
    expect(screen.getByText('Removed:')).toBeInTheDocument();
    expect(screen.getByText('+1')).toBeInTheDocument();
    expect(screen.getByText('-1')).toBeInTheDocument();
  });

  it('handles null patches without crashing', () => {
    render(
      <DiffView
        title="Sample Tool B"
        corner="b"
        patch={null}
        status="none"
        linesAdded={null}
        linesRemoved={null}
        linesChanged={null}
      />,
    );

    expect(screen.getByText('No patch recorded for this corner.')).toBeInTheDocument();
    expect(screen.getByText('Line count not recorded')).toBeInTheDocument();
  });

  it('says when a patch is withheld instead of showing an altered one', () => {
    render(
      <DiffView
        title="Codex"
        corner="b"
        patch={null}
        status="withheld"
        linesAdded={2}
        linesRemoved={1}
        linesChanged={3}
      />,
    );
    expect(screen.getByText(/This patch is withheld/)).toBeInTheDocument();
    expect(screen.getByText('3 source lines')).toBeInTheDocument();
  });
});
