import { useCallback, useEffect, useState } from 'react';
import reindeerReady from '../assets/arena/reindeer-ready.png';
import santaReady from '../assets/arena/santa-ready.png';
import trophyArt from '../assets/arena/trophy.png';
import { KindBanner } from '../components/KindBanner';
import { EmptyState, ErrorState, LoadingState } from '../components/StatusViews';
import { ApiError, getScoreboard } from '../lib/api';
import {
  bugTypeLabel,
  formatDurationMs,
  formatFightCount,
  formatPercent,
} from '../lib/format';
import { Link, useRouter } from '../router';
import {
  BUG_TYPES,
  type Scoreboard,
  type ScoreboardKind,
  type ScoreboardRecord,
  type ToolRecord,
} from '../types/api';

function parseScoreboardKind(search: string): ScoreboardKind {
  const params = new URLSearchParams(search);
  return params.get('kind') === 'sample' ? 'sample' : 'official';
}

function RateCell({
  record,
  rate,
}: {
  record: ScoreboardRecord;
  rate: number | null;
}) {
  if (!record.enough) {
    return (
      <span>
        <span className="not-enough-tag">Not enough fights</span>{' '}
        <span className="tabular">({formatFightCount(record.fights)})</span>
      </span>
    );
  }
  if (rate === null) {
    return <span className="tabular">Not recorded ({formatFightCount(record.fights)})</span>;
  }
  return (
    <span className="tabular">
      <strong>{formatPercent(rate)}</strong> ({formatFightCount(record.fights)})
    </span>
  );
}

function RecordRow({
  label,
  record,
  sublabel,
}: {
  label: string;
  record: ScoreboardRecord;
  sublabel?: string;
}) {
  return (
    <tr>
      <th scope="row">
        <div>{label}</div>
        {sublabel ? <div className="mono">{sublabel}</div> : null}
      </th>
      <td className="tabular mono">{record.fights}</td>
      <td className="tabular mono">
        {record.wins}-{record.losses}-{record.draws}
      </td>
      <td className="tabular mono">{record.valid_fixes}</td>
      <td>
        <RateCell record={record} rate={record.win_rate} />
      </td>
      <td>
        <RateCell record={record} rate={record.valid_fix_rate} />
      </td>
      <td className="tabular mono">{formatDurationMs(record.median_valid_time_ms)}</td>
    </tr>
  );
}

function ToolScoreboardCard({ tool }: { tool: ToolRecord }) {
  const presentBugTypes = BUG_TYPES.filter((type) => tool.by_type[type] !== undefined);

  return (
    <article className="tool-record-card">
      <header className="tool-record-card__head">
        <div className="tool-record-card__id">
          {tool.tool === 'claude' || tool.tool === 'codex' ? (
            <img
              className="tool-record-card__mascot pixel-art"
              src={tool.tool === 'claude' ? santaReady : reindeerReady}
              alt=""
              aria-hidden="true"
            />
          ) : null}
          <h2 className="tool-record-card__name">{tool.tool_name}</h2>
        </div>
        <span className="mono">{tool.tool}</span>
      </header>

      <h3 className="section-heading section-heading--sub">Overall and by bug type</h3>
      <div className="table-scroll">
        <table className="record-table">
          <thead>
            <tr>
              <th scope="col">Category</th>
              <th scope="col">Fights</th>
              <th scope="col">W-L-D</th>
              <th scope="col">Valid fixes</th>
              <th scope="col">Win rate</th>
              <th scope="col">Valid fix rate</th>
              <th scope="col">Median valid time</th>
            </tr>
          </thead>
          <tbody>
            <RecordRow label="Overall" record={tool.overall} />
            {presentBugTypes.map((type) => {
              const typeRecord = tool.by_type[type];
              if (!typeRecord) {
                return null;
              }
              return (
                <RecordRow
                  key={type}
                  label={bugTypeLabel(type)}
                  record={typeRecord}
                />
              );
            })}
          </tbody>
        </table>
      </div>

      <h3 className="section-heading section-heading--sub">By version and model</h3>
      {tool.versions.length === 0 ? (
        <p className="points-none">No version records recorded.</p>
      ) : (
        <div className="table-scroll">
          <table className="record-table">
            <thead>
              <tr>
                <th scope="col">Version and model</th>
                <th scope="col">Fights</th>
                <th scope="col">W-L-D</th>
                <th scope="col">Valid fixes</th>
                <th scope="col">Win rate</th>
                <th scope="col">Valid fix rate</th>
                <th scope="col">Median valid time</th>
              </tr>
            </thead>
            <tbody>
              {tool.versions.map((ver, index) => (
                <RecordRow
                  key={`${ver.version ?? 'unknown'}-${ver.model ?? 'none'}-${index}`}
                  label={`Version: ${ver.version ?? 'Not reported'}`}
                  sublabel={`Model: ${ver.model ?? 'Not reported'}`}
                  record={ver.record}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </article>
  );
}

export function ScoreboardPage() {
  const { location, navigate } = useRouter();
  const kind = parseScoreboardKind(location.search);

  const [scoreboard, setScoreboard] = useState<Scoreboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  const switchKind = (nextKind: ScoreboardKind) => {
    navigate(nextKind === 'sample' ? '/scoreboard?kind=sample' : '/scoreboard');
  };

  useEffect(() => {
    const controller = new AbortController();
    setScoreboard(null);
    setError(null);

    getScoreboard(kind, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) {
          return;
        }
        if (res.kind !== kind) {
          setScoreboard(null);
          setError(
            `The server returned ${res.kind} scoreboard data instead of ${kind}. Try again.`,
          );
          return;
        }
        setScoreboard(res);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError('Could not load the scoreboard. Try again.');
        }
      });

    return () => {
      controller.abort();
    };
  }, [kind, attempt]);

  return (
    <div className="scoreboard-page">
      <div className="scoreboard-controls">
        <div>
          <p className="hero-kicker">North Pole Championship Standings</p>
          <div className="standings-crest">
            <img className="pixel-art" src={trophyArt} alt="" aria-hidden="true" width={64} height={88} />
            <h1 className="poster-title">Scoreboard</h1>
          </div>
          <p className="page-intro">
            Which coding tool is best on these fights. Official and sample records are never mixed.
            Setup tests are never scored.
          </p>
        </div>

        <div className="segmented-toggle" role="group" aria-label="Scoreboard data source">
          <button
            type="button"
            className={`btn btn--small${kind === 'official' ? ' btn--gold' : ' btn--secondary'}`}
            aria-pressed={kind === 'official'}
            onClick={() => switchKind('official')}
          >
            Official fights
          </button>
          <button
            type="button"
            className={`btn btn--small${kind === 'sample' ? ' btn--gold' : ' btn--secondary'}`}
            aria-pressed={kind === 'sample'}
            onClick={() => switchKind('sample')}
          >
            Sample data
          </button>
        </div>
      </div>

      <KindBanner kind={kind} />

      {error ? (
        <ErrorState title="Could not load scoreboard" message={error} onRetry={retry} />
      ) : scoreboard === null || scoreboard.kind !== kind ? (
        <LoadingState message="Calculating fight records..." />
      ) : (
        <>
          <section className="summary-strip" aria-label="Scoreboard summary">
            <div className="summary-tile">
              <span className="summary-tile__label">Scored fights</span>
              <span className="summary-tile__value tabular">{scoreboard.total_fights}</span>
            </div>
            <div className="summary-tile">
              <span className="summary-tile__label">No contests (excluded)</span>
              <span className="summary-tile__value tabular">{scoreboard.no_contests}</span>
            </div>
            <div className="summary-tile">
              <span className="summary-tile__label">Minimum fights for rates</span>
              <span className="summary-tile__value tabular">{scoreboard.min_fights}</span>
            </div>
          </section>

          {scoreboard.tools.length === 0 ? (
            <EmptyState
              title={
                kind === 'official'
                  ? 'No official fights scored yet'
                  : 'No sample fights on the scoreboard'
              }
              message={
                kind === 'official'
                  ? 'Official records appear here once real bugs have been run and graded under the fight rules. Until then, you can inspect the sample scoreboard or browse replays.'
                  : 'No sample fights were found to calculate sample records.'
              }
              action={
                <>
                  {kind === 'official' ? (
                    <button
                      type="button"
                      className="btn btn--gold"
                      onClick={() => switchKind('sample')}
                    >
                      View sample scoreboard
                    </button>
                  ) : null}
                  <Link to="/replays" className="btn btn--primary">
                    Browse Replays
                  </Link>
                </>
              }
            />
          ) : (
            <div>
              {scoreboard.tools.map((tool) => (
                <ToolScoreboardCard key={tool.tool} tool={tool} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
