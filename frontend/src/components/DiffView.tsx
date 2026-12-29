import { useMemo } from 'react';
import { parseUnifiedDiff } from '../lib/diff';
import type { PatchStatus } from '../types/api';

export interface DiffViewProps {
  title: string;
  corner: 'a' | 'b';
  patch: string | null;
  status: PatchStatus;
  linesAdded: number | null;
  linesRemoved: number | null;
  linesChanged: number | null;
}

export function DiffView({
  title,
  corner,
  patch,
  status,
  linesAdded,
  linesRemoved,
  linesChanged,
}: DiffViewProps) {
  const lines = useMemo(() => parseUnifiedDiff(patch), [patch]);

  return (
    <article className={`diff-card diff-card--${corner}`}>
      <header className="diff-card__header">
        <h3 className="diff-card__title">
          <span className={`corner-chip corner-chip--${corner}`}>
            {corner === 'a' ? 'CORNER A' : 'CORNER B'}
          </span>{' '}
          {title}
        </h3>
        <div className="diff-card__counts tabular">
          {linesChanged !== null ? (
            <>
              <span className="diff-stat diff-stat--add">+{linesAdded ?? 0}</span>
              <span className="diff-stat diff-stat--rem">-{linesRemoved ?? 0}</span>
              <span className="diff-stat diff-stat--total">{linesChanged} source lines</span>
            </>
          ) : (
            <span className="diff-stat">Line count not recorded</span>
          )}
        </div>
      </header>

      {lines.length === 0 ? (
        <p className="diff-empty">
          {status === 'withheld'
            ? 'This patch is withheld because it may hold something private. The referee keeps the original.'
            : 'No patch recorded for this corner.'}
        </p>
      ) : (
        <div className="diff-scroll" tabIndex={0} role="region" aria-label={`${title} patch diff`}>
          <table className="diff-table">
            <caption className="sr-only">{`${title} unified diff`}</caption>
            <tbody>
              {lines.map((line) => (
                <tr key={line.index} className={`diff-row diff-row--${line.kind}`}>
                  <td className="diff-ln tabular" aria-hidden="true">
                    {line.oldLine ?? ''}
                  </td>
                  <td className="diff-ln tabular" aria-hidden="true">
                    {line.newLine ?? ''}
                  </td>
                  <td className="diff-marker" aria-hidden="true">
                    {line.marker}
                  </td>
                  <td className="diff-code">
                    {line.kind === 'add' ? <span className="sr-only">Added: </span> : null}
                    {line.kind === 'remove' ? <span className="sr-only">Removed: </span> : null}
                    <code>{line.content}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </article>
  );
}
