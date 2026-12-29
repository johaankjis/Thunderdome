import { useState } from 'react';
import { ApiError, getOriginalPatch, ruleOnReview } from '../lib/api';
import { formatOwnerError, foulCodeText, openReviews } from '../lib/format';
import type { CornerId, Fight, Ruling } from '../types/api';
import { DiffView } from './DiffView';

export interface ReviewPanelProps {
  fight: Fight;
  token: string | null;
  onUpdated: (fight: Fight) => void;
  onUnauthorized: () => void;
}

/** Shown while a working fix has something in it that code could not judge. */
export function ReviewPanel({ fight, token, onUpdated, onUnauthorized }: ReviewPanelProps) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const download = async (corner: CornerId) => {
    if (!token) {
      return;
    }
    setError(null);
    try {
      const url = URL.createObjectURL(await getOriginalPatch(token, fight.id, corner));
      const link = document.createElement('a');
      link.href = url;
      link.download = `${fight.id}-patch-${corner}.diff`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof ApiError ? err.message : 'Could not get the patch. Try again.');
    }
  };

  const rule = async (corner: CornerId, review: number, ruling: Ruling) => {
    if (!token || saving) {
      return;
    }
    setSaving(true);
    setError(null);
    const note = notes[`${corner}-${review}`]?.trim() || null;
    try {
      onUpdated(await ruleOnReview(token, fight.id, { corner, review, ruling, note }));
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          onUnauthorized();
        }
        setError(formatOwnerError(err.status, err.code, err.message));
      } else {
        setError('Could not save the ruling. Try again.');
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="decision-pending" aria-labelledby="decision-heading">
      <h2 id="decision-heading" className="section-heading">
        Waiting for manual review
      </h2>
      <p className="decision-pending__text">
        A fix passed every test, but the referee&apos;s code found something it cannot judge. The
        owner has to rule on each point below. The code then decides the winner.
      </p>
      {error ? (
        <p className="owner-inline-bar__error" role="alert">
          {error}
        </p>
      ) : null}
      {(['a', 'b'] as const).map((key) => {
        const corner = fight.corners[key];
        const open = openReviews(corner);
        if (open.length === 0) {
          return null;
        }
        return (
          <div key={key} className="review-corner">
            <h3 className="scorecard-corner__name">
              Corner {key.toUpperCase()}: {corner.tool_name}
            </h3>
            <ul className="foul-list">
              {open.map(({ review, index }) => {
                const id = `review-note-${key}-${index}`;
                return (
                  <li key={index} className="foul-item">
                    <strong>POSSIBLE FOUL: {foulCodeText(review.code)}</strong>
                    <span className="foul-evidence mono">{review.evidence}</span>
                    {token !== null ? (
                      <div className="review-form">
                        <label htmlFor={id} className="form-label">Reason (shown to everyone, optional)</label>
                        <input
                          id={id}
                          className="form-input"
                          maxLength={500}
                          value={notes[`${key}-${index}`] ?? ''}
                          onChange={(event) =>
                            setNotes({ ...notes, [`${key}-${index}`]: event.target.value })
                          }
                        />
                        <div className="review-form__actions">
                          <button
                            type="button"
                            className="btn btn--small btn--secondary"
                            disabled={saving}
                            onClick={() => rule(key, index, 'allowed')}
                          >
                            Allow it
                          </button>
                          <button
                            type="button"
                            className="btn btn--small btn--danger"
                            disabled={saving}
                            onClick={() => rule(key, index, 'foul')}
                          >
                            Call a foul
                          </button>
                        </div>
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
            <DiffView
              title={corner.tool_name}
              corner={key}
              patch={corner.patch}
              status={corner.patch_status}
              linesAdded={corner.lines_added}
              linesRemoved={corner.lines_removed}
              linesChanged={corner.lines_changed}
            />
            {token !== null && corner.patch_status === 'withheld' ? (
              <button
                type="button"
                className="btn btn--small btn--secondary"
                onClick={() => download(key)}
              >
                Download the original patch (private)
              </button>
            ) : null}
          </div>
        );
      })}
      {token === null ? (
        <p className="decision-pending__text">Only the owner can rule on these points.</p>
      ) : null}
    </section>
  );
}
