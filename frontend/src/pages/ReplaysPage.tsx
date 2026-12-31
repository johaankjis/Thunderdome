import { useCallback, useEffect, useState } from 'react';
import { KindBadge, StatusBadge } from '../components/KindBanner';
import { EmptyState, ErrorState, LoadingState } from '../components/StatusViews';
import { ApiError, getFights } from '../lib/api';
import {
  bugTypeLabel,
  decisionHeadline,
  formatFightDate,
  noContestCodeExplanation,
  noContestCodeLabel,
} from '../lib/format';
import { Link, useRouter } from '../router';
import type { Fight, FightKind } from '../types/api';

type KindFilter = '' | FightKind;

function parseKindParam(search: string): KindFilter {
  const params = new URLSearchParams(search);
  const raw = params.get('kind');
  if (raw === 'official' || raw === 'experiment' || raw === 'sample') {
    return raw;
  }
  return '';
}

const FILTER_OPTIONS: ReadonlyArray<{ value: KindFilter; label: string }> = [
  { value: '', label: 'All fights' },
  { value: 'official', label: 'Official' },
  { value: 'experiment', label: 'Setup tests' },
  { value: 'sample', label: 'Sample data' },
];

export function ReplaysPage() {
  const { location, navigate } = useRouter();
  const selectedKind = parseKindParam(location.search);

  const [fights, setFights] = useState<Fight[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  const setKindFilter = (kind: KindFilter) => {
    navigate(kind ? `/replays?kind=${kind}` : '/replays');
  };

  useEffect(() => {
    const controller = new AbortController();
    setFights(null);
    setError(null);

    getFights({ kind: selectedKind, limit: 100 }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setFights(res.fights);
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError('Could not load replays. Try again.');
        }
      });

    return () => {
      controller.abort();
    };
  }, [selectedKind, attempt]);

  return (
    <div className="replays-page">
      <header className="page-header">
        <p className="hero-kicker">Christmas Fight Archives</p>
        <h1 className="poster-title">Fight Replays</h1>
        <p className="page-intro">
          Every recorded bout, newest first. Every card labels whether it is an official fight, a
          setup test, or sample data.
        </p>
      </header>

      <div className="filter-bar" role="group" aria-label="Filter fights by kind">
        {FILTER_OPTIONS.map((option) => (
          <button
            key={option.value || 'all'}
            type="button"
            className={`btn btn--small${
              selectedKind === option.value ? ' btn--gold' : ' btn--secondary'
            }`}
            aria-pressed={selectedKind === option.value}
            onClick={() => setKindFilter(option.value)}
          >
            {option.label}
          </button>
        ))}
      </div>

      {error ? (
        <ErrorState title="Could not load replays" message={error} onRetry={retry} />
      ) : fights === null ? (
        <LoadingState message="Loading fight archive..." />
      ) : fights.length === 0 ? (
        <EmptyState
          title="No fights match this filter"
          message={
            selectedKind === 'official'
              ? 'No official fights have been recorded yet.'
              : selectedKind === 'experiment'
                ? 'No setup test runs have been recorded yet.'
                : selectedKind === 'sample'
                  ? 'No sample fights were returned by the server.'
                  : 'No fights have been recorded yet.'
          }
          action={
            selectedKind ? (
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => setKindFilter('')}
              >
                Show all fights
              </button>
            ) : null
          }
        />
      ) : (
        <div className="fight-cards">
          {fights.map((fight) => {
            const noContestExplanation = noContestCodeExplanation(fight.no_contest_code);
            return (
              <article key={fight.id} className="fight-row-card">
                <div className="fight-row-card__top">
                  <KindBadge kind={fight.kind} />
                  <StatusBadge status={fight.status} />
                  <span className="badge badge--type">{bugTypeLabel(fight.bug.type)}</span>
                  {fight.status === 'no_contest' ? (
                    <span className="badge badge--no-contest">NO CONTEST</span>
                  ) : null}
                  <span className="bout-id mono">{fight.id}</span>
                  <span className="bout-date tabular">{formatFightDate(fight)}</span>
                </div>

                <h2 className="fight-row-card__title">
                  <Link to={`/fights/${encodeURIComponent(fight.id)}`}>{fight.bug.title}</Link>
                </h2>

                <div className="fight-row-card__corners">
                  <span className="bout-matchup__a">
                    Corner A: {fight.corners.a.tool_name}
                    {fight.corners.a.version ? ` (${fight.corners.a.version})` : ''}
                  </span>
                  <span className="bout-matchup__b">
                    Corner B: {fight.corners.b.tool_name}
                    {fight.corners.b.version ? ` (${fight.corners.b.version})` : ''}
                  </span>
                </div>

                <p className="fight-row-card__result">
                  <strong>Result:</strong> {decisionHeadline(fight)}
                </p>

                {fight.status === 'no_contest' ? (
                  <div className="fight-row-card__reason">
                    {fight.no_contest_code !== null && noContestExplanation ? (
                      <p className="fight-row-card__code">
                        <strong>{noContestCodeLabel(fight.no_contest_code)}:</strong>{' '}
                        {noContestExplanation}
                      </p>
                    ) : null}
                    <p className="fight-row-card__reason-text">
                      <strong>No contest reason:</strong>{' '}
                      {fight.no_contest_reason ?? 'No reason recorded.'}
                    </p>
                  </div>
                ) : fight.kind === 'experiment' ? (
                  <p className="fight-row-card__reason">
                    Setup test, not scored. Excluded from official scoreboard records.
                  </p>
                ) : fight.decision ? (
                  <p className="fight-row-card__reason">{fight.decision.reason}</p>
                ) : null}

                <div className="fight-row-card__footer">
                  <span className="mono tabular">
                    Limit: {Math.round(fight.limit_ms / 1000)}s
                  </span>
                  <Link
                    to={`/fights/${encodeURIComponent(fight.id)}`}
                    className="btn btn--small btn--primary"
                  >
                    {fight.status === 'running'
                      ? 'Open live arena'
                      : fight.status === 'finished' || fight.status === 'no_contest'
                        ? 'Watch replay'
                        : 'Open fight'}
                  </Link>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
