import {
  decisionHeadline,
  fightStageInfo,
  formatDurationMs,
  formatScore,
  foulCodeText,
  invalidReasonText,
  noContestCodeExplanation,
  noContestCodeLabel,
} from '../lib/format';
import type { Corner, Fight } from '../types/api';
import { DiffView } from './DiffView';

export interface DecisionPanelProps {
  fight: Fight;
  mode: 'live' | 'replay';
  decisionRevealed: boolean;
  onSkipToDecision?: () => void;
  approvalExpired?: boolean;
}

function CornerScorecard({
  corner,
  isWinner,
  isExperiment,
  isNoContest,
  reasonCode,
}: {
  corner: Corner;
  isWinner: boolean;
  isExperiment: boolean;
  isNoContest: boolean;
  reasonCode: string | null;
}) {
  const grade = corner.grade;
  const score = isExperiment || isNoContest ? null : corner.score;

  return (
    <article
      className={`scorecard-corner scorecard-corner--${corner.corner}${
        isWinner && !isExperiment && !isNoContest ? ' scorecard-corner--winner' : ''
      }`}
    >
      <header className="scorecard-corner__head">
        <div>
          <span className={`corner-chip corner-chip--${corner.corner}`}>
            {corner.corner === 'a' ? 'RED CORNER A' : 'BLUE CORNER B'}
          </span>
          <h3 className="scorecard-corner__name">{corner.tool_name}</h3>
        </div>
        {isWinner && !isExperiment && !isNoContest ? (
          <span className="winner-stamp">WINNER</span>
        ) : null}
      </header>

      <div className="grade-strip">
        {isNoContest ? (
          <span className="verdict-pill verdict-pill--none">No contest (not scored)</span>
        ) : grade ? (
          <span className={`verdict-pill ${grade.valid ? 'verdict-pill--valid' : 'verdict-pill--invalid'}`}>
            {grade.valid ? 'PASS: VALID FIX' : 'FAIL: INVALID FIX'}
          </span>
        ) : (
          <span className="verdict-pill verdict-pill--none">Not graded</span>
        )}
        {!isNoContest && corner.timed_out ? (
          <span className="verdict-pill verdict-pill--invalid">TIMED OUT</span>
        ) : null}
      </div>

      <dl className="metric-list">
        <div className="metric-list__row">
          <dt>Visible tests</dt>
          <dd className="tabular mono">
            {grade ? `${grade.visible.passed} / ${grade.visible.total} passed` : 'Not recorded'}
          </dd>
        </div>
        <div className="metric-list__row">
          <dt>Hidden tests</dt>
          <dd className="tabular mono">
            {grade ? `${grade.hidden.passed} / ${grade.hidden.total} passed` : 'Not recorded'}
          </dd>
        </div>
        <div className="metric-list__row">
          <dt>Patch applied</dt>
          <dd>{grade ? (grade.applied ? 'Yes' : 'No') : 'Not recorded'}</dd>
        </div>
        <div className="metric-list__row">
          <dt>Execution time</dt>
          <dd className="tabular mono">{formatDurationMs(corner.time_ms)}</dd>
        </div>
        <div className="metric-list__row">
          <dt>Exit code</dt>
          <dd className="tabular mono">
            {corner.exit_code !== null ? String(corner.exit_code) : 'Not recorded'}
          </dd>
        </div>
        <div className="metric-list__row">
          <dt>Lines changed</dt>
          <dd className="tabular mono">
            {corner.lines_changed !== null
              ? `${corner.lines_changed} (+${corner.lines_added ?? 0} / -${corner.lines_removed ?? 0})`
              : 'Not recorded'}
          </dd>
        </div>
      </dl>

      {!isExperiment ? (
        <div className="points-box">
          <h4 className="points-box__title">Points breakdown</h4>
          {score ? (
            <div className="points-bars">
              <div className="point-row">
                <div className="point-row__head">
                  <span>Speed</span>
                  <span className="tabular mono">{formatScore(score.speed)} / 50.0</span>
                </div>
                <div className="point-meter" aria-hidden="true">
                  <div
                    className="point-meter__fill"
                    style={{ width: `${Math.min(100, Math.max(0, (score.speed / 50) * 100))}%` }}
                  />
                </div>
              </div>
              <div className="point-row">
                <div className="point-row__head">
                  <span>Small change</span>
                  <span className="tabular mono">{formatScore(score.size)} / 50.0</span>
                </div>
                <div className="point-meter" aria-hidden="true">
                  <div
                    className="point-meter__fill"
                    style={{ width: `${Math.min(100, Math.max(0, (score.size / 50) * 100))}%` }}
                  />
                </div>
              </div>
              <div className="point-total">
                <span>Total</span>
                <strong className="tabular mono">{formatScore(score.total)} / 100.0</strong>
              </div>
            </div>
          ) : (
            <p className="points-none">
              {isNoContest
                ? 'Not scored because this fight ended as a no contest.'
                : reasonCode === 'only_valid_fix'
                  ? 'Not scored on points because only one fix passed.'
                  : 'No points awarded.'}
            </p>
          )}
        </div>
      ) : null}

      {!isNoContest && grade && grade.invalid_reasons.length > 0 ? (
        <div className="invalid-box">
          <h4 className="invalid-box__title">Why the fix did not count</h4>
          <ul className="plain-list">
            {grade.invalid_reasons.map((reason) => (
              <li key={reason}>{invalidReasonText(reason)}</li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="fouls-box">
        <h4 className="fouls-box__title">Fouls</h4>
        {corner.fouls.length === 0 ? (
          <p className="fouls-none">No fouls recorded.</p>
        ) : (
          <ul className="foul-list">
            {corner.fouls.map((foul, index) => (
              <li key={`${foul.code}-${index}`} className="foul-item">
                <strong>FOUL: {foulCodeText(foul.code)}</strong>
                <span className="foul-evidence mono">{foul.evidence}</span>
              </li>
            ))}
          </ul>
        )}
        {corner.reviews.length > 0 ? (
          <>
            <h4 className="fouls-box__title">Manual review</h4>
            <ul className="foul-list">
              {corner.reviews.map((review, index) => (
                <li key={`${review.code}-${index}`} className="foul-item">
                  <strong>
                    {review.ruling === 'foul'
                      ? 'RULED A FOUL'
                      : review.ruling === 'allowed'
                        ? 'ALLOWED'
                        : 'NOT RULED ON'}
                    : {foulCodeText(review.code)}
                  </strong>
                  <span className="foul-evidence mono">{review.evidence}</span>
                  {review.note ? <span>{review.note}</span> : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </div>
    </article>
  );
}

export function DecisionPanel({
  fight,
  mode,
  decisionRevealed,
  onSkipToDecision,
  approvalExpired = false,
}: DecisionPanelProps) {
  if (mode === 'replay' && !decisionRevealed) {
    return (
      <section className="decision-sealed" aria-labelledby="decision-heading">
        <h2 id="decision-heading" className="section-heading">
          Official Decision
        </h2>
        <p className="decision-sealed__text">
          The winner, scorecard, and code diffs stay sealed until the replay reaches the decision
          moment.
        </p>
        {onSkipToDecision ? (
          <button type="button" className="btn btn--gold" onClick={onSkipToDecision}>
            Skip to the decision
          </button>
        ) : null}
      </section>
    );
  }

  if (fight.status === 'pending' || fight.status === 'running' || fight.status === 'grading') {
    const stageInfo = fightStageInfo(fight.stage, fight.status);
    const isPendingUnstarted = fight.status === 'pending' && fight.stage === null;
    return (
      <section className="decision-pending" aria-labelledby="decision-heading">
        <h2 id="decision-heading" className="section-heading">
          Official Decision
        </h2>
        <p className="decision-pending__text">
          {stageInfo?.code === 'stopping'
            ? 'Cancel requested. Cleaning up both fighters before the fight ends.'
            : stageInfo?.code === 'preparing'
              ? 'Restoring the fighters, the bell has not rung. Decision and patches appear after both corners finish.'
              : isPendingUnstarted
                ? approvalExpired
                  ? 'The approval expired before the worker picked up this fight. Nothing ran, so no decision or patches were recorded.'
                  : 'This fight is not running. Its approval expired before pickup, or it has not been started yet.'
                : stageInfo?.code === 'grading' || fight.status === 'grading'
                  ? 'Both corners have stopped. The referee is grading patches against visible and hidden tests.'
                  : 'Fight in progress. Both patches will be graded against hidden tests after the fighters stop.'}
        </p>
      </section>
    );
  }

  const isExperiment = fight.kind === 'experiment';
  const isNoContest = fight.status === 'no_contest';
  const decision = fight.decision;
  const winnerCorner = !isExperiment && !isNoContest && decision?.outcome === 'win' ? decision.winner : null;
  const noContestExplanation = noContestCodeExplanation(fight.no_contest_code);

  return (
    <section className="decision-panel" aria-labelledby="decision-heading">
      <div
        className={`decision-banner${
          isNoContest
            ? ' decision-banner--no-contest'
            : isExperiment
              ? ' decision-banner--experiment'
              : winnerCorner
                ? ` decision-banner--winner-${winnerCorner}`
                : ' decision-banner--neutral'
        }`}
      >
        <p className="decision-banner__kicker">
          {isNoContest
            ? 'OFFICIAL RULING'
            : isExperiment
              ? 'SETUP TEST SUMMARY'
              : 'OFFICIAL DECISION'}
        </p>
        <h2 id="decision-heading" className="decision-banner__headline">
          {decisionHeadline(fight)}
        </h2>
        {isNoContest ? (
          <div className="no-contest-details">
            {fight.no_contest_code !== null && noContestExplanation ? (
              <p className="decision-banner__code">
                <span className="no-contest-code-tag">
                  {noContestCodeLabel(fight.no_contest_code)}
                </span>{' '}
                <span>{noContestExplanation}</span>
              </p>
            ) : null}
            <p className="decision-banner__reason">
              {fight.no_contest_reason ?? 'No contest reason was not recorded.'}
            </p>
          </div>
        ) : decision ? (
          <p className="decision-banner__reason">{decision.reason}</p>
        ) : null}
        {isNoContest ? (
          <p className="decision-banner__note">
            A no contest does not count as a win, loss, or draw for either tool.
          </p>
        ) : null}
        {isExperiment ? (
          <p className="decision-banner__note">
            Setup test, not scored. No winner, points, or belt are awarded for setup tests.
          </p>
        ) : null}
      </div>

      <div className="scorecard-grid">
        <CornerScorecard
          corner={fight.corners.a}
          isWinner={winnerCorner === 'a'}
          isExperiment={isExperiment}
          isNoContest={isNoContest}
          reasonCode={decision?.reason_code ?? null}
        />
        <CornerScorecard
          corner={fight.corners.b}
          isWinner={winnerCorner === 'b'}
          isExperiment={isExperiment}
          isNoContest={isNoContest}
          reasonCode={decision?.reason_code ?? null}
        />
      </div>

      <section className="patches-section" aria-labelledby="patches-heading">
        <h2 id="patches-heading" className="section-heading">
          Submitted Patches
        </h2>
        <div className="patches-grid">
          <DiffView
            title={fight.corners.a.tool_name}
            corner="a"
            patch={fight.corners.a.patch}
            status={fight.corners.a.patch_status}
            linesAdded={fight.corners.a.lines_added}
            linesRemoved={fight.corners.a.lines_removed}
            linesChanged={fight.corners.a.lines_changed}
          />
          <DiffView
            title={fight.corners.b.tool_name}
            corner="b"
            patch={fight.corners.b.patch}
            status={fight.corners.b.patch_status}
            linesAdded={fight.corners.b.lines_added}
            linesRemoved={fight.corners.b.lines_removed}
            linesChanged={fight.corners.b.lines_changed}
          />
        </div>
      </section>
    </section>
  );
}
