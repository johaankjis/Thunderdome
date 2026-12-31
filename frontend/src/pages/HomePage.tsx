import React, { useCallback, useEffect, useState } from 'react';
import clausBell from '../assets/arena/claus-bell.png';
import reindeerReady from '../assets/arena/reindeer-ready.png';
import ringArt from '../assets/arena/ring.png';
import santaReady from '../assets/arena/santa-ready.png';
import wallArt from '../assets/arena/wall.png';
import { KindBadge, KindBanner, StatusBadge } from '../components/KindBanner';
import { RingRopes } from '../components/RingsideArt';
import { EmptyState, ErrorState, LoadingState } from '../components/StatusViews';
import { ApiError, getFights } from '../lib/api';
import { MASCOT_NAME, mascotsFor } from '../lib/arenaDirector';
import {
  bugTypeLabel,
  decisionHeadline,
  fightStageInfo,
  formatFightDate,
  modelSourceLabel,
  noContestCodeExplanation,
  noContestCodeLabel,
} from '../lib/format';
import { Link } from '../router';
import type { Fight } from '../types/api';

function mainEventCtaLabel(fight: Fight): string {
  if (fight.status === 'running') {
    return 'Enter live arena';
  }
  if (fight.status === 'finished' || fight.status === 'no_contest') {
    return 'Watch replay';
  }
  return 'Open fight card';
}

/** The two mascots squaring up in the workshop. Decoration for the poster. */
function PosterRing({ fight }: { fight: Fight }) {
  const mascots = mascotsFor(fight.corners.a.tool, fight.corners.b.tool);
  const art = (corner: 'a' | 'b') => {
    const mascot = mascots[corner];
    // Santa is drawn facing right and the reindeer facing left.
    const turned = mascot === 'santa' ? corner === 'b' : corner === 'a';
    return (
      <div className={`hero-ring__fighter hero-ring__fighter--${corner}`}>
        <img
          className={`pixel-art hero-ring__${mascot}`}
          src={mascot === 'santa' ? santaReady : reindeerReady}
          alt={`${fight.corners[corner].tool_name} fights as ${MASCOT_NAME[mascot]}`}
          style={turned ? { transform: 'scaleX(-1)' } : undefined}
        />
        <span className="hero-ring__role">
          {mascot === 'santa' ? "Santa's Heavyweight" : 'The Rebel Reindeer'}
        </span>
      </div>
    );
  };
  return (
    <div
      className="hero-ring pixel-art"
      style={{ backgroundImage: `url(${ringArt}), url(${wallArt})` }}
    >
      <img
        className="hero-ring__claus pixel-art"
        src={clausBell}
        alt="Mrs. Claus, the referee, with her bell"
      />
      {art('a')}
      {art('b')}
    </div>
  );
}

export function HomePage() {
  const [fights, setFights] = useState<Fight[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setFights(null);
    setError(null);

    getFights({ limit: 8 }, controller.signal)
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
          setError('Could not load the main event. Try again.');
        }
      });

    return () => {
      controller.abort();
    };
  }, [attempt]);

  if (error) {
    return <ErrorState title="Could not load main event" message={error} onRetry={retry} />;
  }

  if (fights === null) {
    return <LoadingState message="Loading tonight's main event..." />;
  }

  const mainEvent = fights[0] ?? null;
  const recentFights = fights.slice(1, 5);
  const mainStage = mainEvent ? fightStageInfo(mainEvent.stage, mainEvent.status) : null;
  const mainNoContestExplanation = mainEvent
    ? noContestCodeExplanation(mainEvent.no_contest_code)
    : null;

  return (
    <div className="home-page">
      {mainEvent ? (
        <section className="hero-poster" aria-labelledby="main-event-heading">
          <p className="hero-kicker">North Pole Championship. Main Event: Latest Bout</p>
          <PosterRing fight={mainEvent} />
          <KindBanner kind={mainEvent.kind} />

          <div className="bout-poster__meta">
            <StatusBadge status={mainEvent.status} />
            <span className="badge badge--type">{bugTypeLabel(mainEvent.bug.type)}</span>
            {mainEvent.status === 'no_contest' ? (
              <span className="badge badge--no-contest">NO CONTEST</span>
            ) : null}
            <span className="bout-id mono">{mainEvent.id}</span>
            <span className="bout-date tabular">{formatFightDate(mainEvent)}</span>
          </div>

          <h1 id="main-event-heading" className="poster-title">
            {mainEvent.bug.title}
          </h1>

          <p className="bout-matchup">
            <span className="bout-matchup__a">{mainEvent.corners.a.tool_name}</span>
            <span className="bout-matchup__vs">VS</span>
            <span className="bout-matchup__b">{mainEvent.corners.b.tool_name}</span>
          </p>

          <div className="tape-grid">
            {(['a', 'b'] as const).map((key) => {
              const corner = mainEvent.corners[key];
              return (
                <React.Fragment key={key}>
                  <div className={`tape-corner tape-corner--${key}`}>
                    <span className={`corner-chip corner-chip--${key}`}>
                      {key === 'a' ? 'RED CORNER A' : 'BLUE CORNER B'}
                    </span>
                    <p className="tape-corner__name">{corner.tool_name}</p>
                    <dl className="tape-dl">
                      <div className="tape-dl__row">
                        <dt>Version</dt>
                        <dd className="mono">{corner.version ?? 'Not reported'}</dd>
                      </div>
                      <div className="tape-dl__row">
                        <dt>Model</dt>
                        <dd className="mono">{corner.model ?? 'Not reported'}</dd>
                      </div>
                      <div className="tape-dl__row">
                        <dt>Model source</dt>
                        <dd>{modelSourceLabel(corner.model_source)}</dd>
                      </div>
                    </dl>
                  </div>
                  {key === 'a' ? (
                    <div className="tape-vs-pillar" aria-hidden="true">
                      <span>VS</span>
                    </div>
                  ) : null}
                </React.Fragment>
              );
            })}
          </div>

          <div className="hero-outcome">
            <strong>
              {mainEvent.decision && mainEvent.kind !== 'experiment'
                ? 'The decision is in'
                : decisionHeadline(mainEvent)}
            </strong>
            {mainStage ? (
              <p>{mainStage.description}</p>
            ) : mainEvent.status === 'pending' && mainEvent.stage === null ? (
              <p>
                This fight is not running. Its approval expired before pickup, or it has not been
                started yet.
              </p>
            ) : mainEvent.status === 'no_contest' ? (
              <>
                {mainEvent.no_contest_code !== null && mainNoContestExplanation ? (
                  <p>
                    <strong>{noContestCodeLabel(mainEvent.no_contest_code)}:</strong>{' '}
                    {mainNoContestExplanation}
                  </p>
                ) : null}
                {mainEvent.no_contest_reason ? <p>{mainEvent.no_contest_reason}</p> : null}
              </>
            ) : mainEvent.kind === 'experiment' ? (
              <p>Setup test, not scored. Open the bout to inspect the event stream and patches.</p>
            ) : mainEvent.decision ? (
              <p>Watch the replay to see who won, or skip straight to the decision.</p>
            ) : null}
          </div>

          <div className="hero-actions">
            <Link to={`/fights/${encodeURIComponent(mainEvent.id)}`} className="btn btn--gold">
              {mainEventCtaLabel(mainEvent)}
            </Link>
            <Link to="/replays" className="btn btn--primary">
              Browse Replays
            </Link>
            <Link to="/scoreboard" className="btn btn--secondary">
              View Scoreboard
            </Link>
          </div>
        </section>
      ) : (
        <EmptyState
          title="No fights recorded yet"
          message="The ring is set, but no bouts have been recorded by the API yet. Check back after the first fight runs."
          action={
            <>
              <Link to="/replays" className="btn btn--primary">
                Replays
              </Link>
              <Link to="/scoreboard" className="btn btn--secondary">
                Scoreboard
              </Link>
            </>
          }
        />
      )}

      <RingRopes />

      <section className="quick-links-grid" aria-label="Arena navigation">
        <article className="poster-card">
          <div>
            <h2>Fight Replays</h2>
            <p>
              Step through every recorded fight with a single clock, filter by official bouts,
              setup tests, or sample data, and inspect both patches.
            </p>
          </div>
          <div>
            <Link to="/replays" className="btn btn--primary">
              Open Replays
            </Link>
          </div>
        </article>

        <article className="poster-card">
          <div>
            <h2>Scoreboard</h2>
            <p>
              See which coding tool is best on these fights, overall, by bug type, and by version.
              Rates appear only after at least 3 scored fights.
            </p>
          </div>
          <div>
            <Link to="/scoreboard" className="btn btn--primary">
              Open Scoreboard
            </Link>
          </div>
        </article>
      </section>

      {recentFights.length > 0 ? (
        <section aria-labelledby="undercard-heading">
          <h2 id="undercard-heading" className="section-heading">
            Recent Bouts on the Card
          </h2>
          <div className="fight-cards">
            {recentFights.map((fight) => {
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
                    <span className="bout-date tabular">{formatFightDate(fight)}</span>
                  </div>
                  <h3 className="fight-row-card__title">
                    <Link to={`/fights/${encodeURIComponent(fight.id)}`}>{fight.bug.title}</Link>
                  </h3>
                  <div className="fight-row-card__corners">
                    <span className="bout-matchup__a">A: {fight.corners.a.tool_name}</span>
                    <span className="bout-matchup__b">B: {fight.corners.b.tool_name}</span>
                  </div>
                  <div className="fight-row-card__footer">
                    <p className="fight-row-card__result">
                      <strong>{decisionHeadline(fight)}</strong>
                      {fight.status === 'no_contest' && fight.no_contest_code && noContestExplanation
                        ? `: ${noContestCodeLabel(fight.no_contest_code)} (${noContestExplanation})`
                        : ''}
                      {fight.status === 'no_contest' && fight.no_contest_reason
                        ? ` ${fight.no_contest_reason}`
                        : ''}
                    </p>
                    <Link
                      to={`/fights/${encodeURIComponent(fight.id)}`}
                      className="btn btn--small btn--secondary"
                    >
                      {mainEventCtaLabel(fight)}
                    </Link>
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      ) : null}
    </div>
  );
}
