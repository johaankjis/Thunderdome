import { useEffect, useState } from 'react';
import { ApiError, getOriginalPatch, getPrivateReview, ruleOnReview } from '../lib/api';
import { formatOwnerError, foulCodeText, openReviews, reviewRulingLabel } from '../lib/format';
import type { CornerId, Fight, PrivateReview, PrivateReviewCorner, Ruling } from '../types/api';
import { parseUnifiedDiff } from '../lib/diff';
import { NiceOrNaughtyList } from './DecisionPanel';
import { DiffView } from './DiffView';

export interface ReviewPanelProps {
  fight: Fight;
  token: string | null;
  onUpdated: (fight: Fight) => void;
  onUnauthorized: () => void;
}

/** Owner only: the changes that the grade leaves out. The server has written out every invisible character. */
function PrivateChanges({ corner }: { corner: PrivateReviewCorner }) {
  return (
    <div className="review-files">
      <h4 className="fouls-box__title">Private: changed files that are not graded</h4>
      {corner.files.length === 0 ? <p>This fix changed no such file.</p> : null}
      {corner.files.map((file) => (
        <details key={file.name} open className="review-file">
          <summary>
            <span className="mono">{file.name}</span> ({file.change})
          </summary>
          {!file.readable ? (
            <p>A binary file, a link or something else that is not text. Check the original patch.</p>
          ) : null}
          {file.readable && file.diff === '' ? (
            <p>No text changed. The file may be empty, or only its mode changed.</p>
          ) : null}
          {file.diff !== '' ? (
            <pre className="review-diff" tabIndex={0} aria-label={`Changes in ${file.name}`}>
              {parseUnifiedDiff(file.diff).map((line) => (
                <span key={line.index} className={`review-diff__line diff-row--${line.kind}`}>
                  {`${line.kind === 'hunk' ? '' : line.marker}${line.content}\n`}
                </span>
              ))}
            </pre>
          ) : null}
        </details>
      ))}
      {!corner.complete ? (
        <p role="alert">There is more than fits here. Read the original patch before you rule.</p>
      ) : null}
    </div>
  );
}

/** Shown while a working fix has something in it that code could not judge. */
export function ReviewPanel({ fight, token, onUpdated, onUnauthorized }: ReviewPanelProps) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [changes, setChanges] = useState<PrivateReview | null>(null);

  useEffect(() => {
    setChanges(null);
    if (!token) {
      return undefined;
    }
    const controller = new AbortController();
    getPrivateReview(token, fight.id, controller.signal)
      .then(setChanges)
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof ApiError && err.status === 401) {
          onUnauthorized();
        }
        setError(err instanceof ApiError ? err.message : 'Could not load the private changes. Reload the page.');
      });
    return () => controller.abort();
    // The callback is new on every render of the page, and the changes of a fight never change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fight.id, token]);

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
    const digest = changes?.corners[corner]?.patch_sha256;
    if (!token || saving || !digest) {
      return;
    }
    setSaving(true);
    setError(null);
    const note = notes[`${corner}-${review}`]?.trim() || null;
    try {
      onUpdated(await ruleOnReview(token, fight.id, { corner, review, ruling, patch_sha256: digest, note }));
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
        A fix passed every test, but it has something that code does not judge, such as a change to
        a test. The owner decides on each point below whether the fix may count. The code then
        scores the fight and decides the winner.
      </p>
      <NiceOrNaughtyList fight={fight} />
      {error ? (
        <p className="owner-inline-bar__error" role="alert">
          {error}
        </p>
      ) : null}
      {(['a', 'b'] as const).map((key) => {
        const corner = fight.corners[key];
        const open = openReviews(corner);
        const seen = changes?.corners[key] ?? null;
        const locked = saving || !seen?.patch_sha256;
        if (open.length === 0) {
          // A fix that failed grading is out already, so its points need no ruling.
          const settled = corner.reviews.filter((review) => review.ruling === null);
          if (corner.grade === null || corner.grade.valid || settled.length === 0) {
            return null;
          }
          return (
            <div key={key} className="review-corner">
              <h3 className="scorecard-corner__name">
                Corner {key.toUpperCase()}: {corner.tool_name}
              </h3>
              <ul className="foul-list">
                {settled.map((review, index) => (
                  <li key={index} className="foul-item foul-item--settled">
                    <strong>
                      {reviewRulingLabel(review, corner.grade, true)} Point:{' '}
                      {foulCodeText(review.code)}
                    </strong>
                    <span className="foul-evidence mono">{review.evidence}</span>
                  </li>
                ))}
              </ul>
            </div>
          );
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
                  <li key={index} className="foul-item foul-item--waiting">
                    <strong>
                      {reviewRulingLabel(review, corner.grade, true)}: {foulCodeText(review.code)}
                    </strong>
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
                            disabled={locked}
                            onClick={() => rule(key, index, 'allowed')}
                          >
                            Allow it
                          </button>
                          <button
                            type="button"
                            className="btn btn--small btn--danger"
                            disabled={locked}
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
            {token !== null && seen === null && error === null ? <p>Loading the private changes.</p> : null}
            {seen?.problem ? <p role="alert">{seen.problem.message}</p> : null}
            {seen && !seen.problem ? <PrivateChanges corner={seen} /> : null}
            <DiffView
              title={corner.tool_name}
              corner={key}
              patch={corner.patch}
              status={corner.patch_status}
              linesAdded={corner.lines_added}
              linesRemoved={corner.lines_removed}
              linesChanged={corner.lines_changed}
            />
            {token !== null ? (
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
