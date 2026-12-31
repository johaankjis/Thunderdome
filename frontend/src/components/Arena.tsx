import React, { useMemo, useState } from 'react';
import { directArena } from '../lib/arenaDirector';
import {
  bugTypeLabel,
  eventTypeLabel,
  fightKindLabel,
  fightStageInfo,
  fightStatusBadge,
  formatClockMs,
  formatDurationMs,
  formatFightDate,
  formatLimitMs,
  foulCodeText,
  isWaitingForReview,
  modelSourceLabel,
} from '../lib/format';
import {
  type ReplaySpeed,
  type ScheduledEvent,
} from '../lib/replayTiming';
import type { Corner, CornerId, Fight, FightEvent } from '../types/api';
import { ArenaStage } from './arena/ArenaStage';
import { useCalmSnow } from './snow/snowMood';
import { KindBanner, StatusBadge } from './KindBanner';
import { CornerStarIcon, RingRopes, RingsideBellIcon } from './RingsideArt';

export interface ReplayControlsProps {
  isPlaying: boolean;
  speed: ReplaySpeed;
  currentMs: number;
  durationMs: number;
  decisionAtMs: number;
  decisionRevealed: boolean;
  hasAnyRecordedTime: boolean;
  onPlayPause: () => void;
  onRestart: () => void;
  onScrub: (ms: number) => void;
  onSpeedChange: (speed: ReplaySpeed) => void;
  onSkipToDecision: () => void;
}

export interface ArenaProps {
  fight: Fight;
  mode: 'live' | 'replay';
  visibleEvents: ScheduledEvent[];
  fightClockMs: number | null;
  cornerClockMs: Record<CornerId, number | null>;
  cornerTimeNotice: Record<CornerId, string | null>;
  decisionRevealed: boolean;
  liveConnectionState?: 'connecting' | 'connected' | 'reconnecting' | 'closed';
  onReconnect?: () => void;
  ownerControls?: React.ReactNode;
  replayControls?: ReplayControlsProps;
  announcement?: string;
  approvalExpired?: boolean;
}

function renderEventDetail(event: FightEvent): string | null {
  switch (event.type) {
    case 'file_read':
      return event.data.path ? `${event.data.action}: ${event.data.path}` : event.data.action;
    case 'file_edit':
      return event.data.paths.length > 0 ? event.data.paths.join(', ') : null;
    case 'command':
      return event.data.exit_code !== null
        ? `exit ${event.data.exit_code}`
        : 'exit code not recorded';
    case 'test_run':
      return `${event.data.passed} passed, ${event.data.failed} failed`;
    case 'finished':
    case 'timeout':
    case 'crash':
      return event.data.exit_code !== null ? `exit ${event.data.exit_code}` : null;
    case 'foul':
    case 'review':
      return `${foulCodeText(event.data.code)}: ${event.data.evidence}`;
    case 'grade':
      return `visible ${event.data.visible.passed}/${event.data.visible.total}, hidden ${event.data.hidden.passed}/${event.data.hidden.total}`;
    default:
      return null;
  }
}

function CornerTapeColumn({
  corner,
  elapsedMs,
  showFinalMetadata,
}: {
  corner: Corner;
  elapsedMs: number | null;
  showFinalMetadata: boolean;
}) {
  const isA = corner.corner === 'a';
  return (
    <div className={`tape-corner tape-corner--${corner.corner}`}>
      <div className="tape-corner__head">
        <CornerStarIcon corner={corner.corner} />
        <span className={`corner-chip corner-chip--${corner.corner}`}>
          {isA ? 'RED CORNER A' : 'BLUE CORNER B'}
        </span>
      </div>
      <p className="tape-corner__name">{corner.tool_name}</p>
      <dl className="tape-dl">
        <div className="tape-dl__row">
          <dt>Tool ID</dt>
          <dd className="mono">{corner.tool}</dd>
        </div>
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
          <dd>
            <span
              className={`source-tag source-tag--${corner.model_source ?? 'none'}`}
            >
              {modelSourceLabel(corner.model_source)}
            </span>
          </dd>
        </div>
        <div className="tape-dl__row">
          <dt>Clock</dt>
          <dd className="tabular mono">
            {showFinalMetadata
              ? formatDurationMs(corner.time_ms)
              : elapsedMs !== null
                ? formatClockMs(elapsedMs)
                : 'Not recorded'}
            {showFinalMetadata && corner.timed_out ? ' (Timed out)' : ''}
          </dd>
        </div>
      </dl>
    </div>
  );
}

const SPEEDS: readonly ReplaySpeed[] = [1, 4, 16];

export function Arena({
  fight,
  mode,
  visibleEvents,
  fightClockMs,
  cornerClockMs,
  cornerTimeNotice,
  decisionRevealed,
  liveConnectionState,
  onReconnect,
  ownerControls,
  replayControls,
  announcement,
  approvalExpired = false,
}: ArenaProps) {
  const [mobileCornerFilter, setMobileCornerFilter] = useState<'both' | 'a' | 'b'>('both');
  // Counts the jumps in a replay, so that the ring shows a settled picture after one
  // instead of playing the move of an event that the viewer jumped over.
  const [seeks, setSeeks] = useState(0);
  // The snow falls calmly while a fight is really running.
  useCalmSnow(mode === 'live' && fight.status === 'running');

  const safeEvents = useMemo(
    () =>
      visibleEvents.filter((item) => {
        if (!decisionRevealed && (item.event.type === 'decision' || item.event.type === 'no_contest')) {
          return false;
        }
        return true;
      }),
    [visibleEvents, decisionRevealed],
  );

  // The ring only ever shows what these events and this fight say.
  const direction = useMemo(
    () => directArena({ fight, mode, events: safeEvents, decisionRevealed }),
    [fight, mode, safeEvents, decisionRevealed],
  );

  const ringEvents = useMemo(
    () => safeEvents.filter((item) => item.event.corner === null),
    [safeEvents],
  );
  const cornerAEvents = useMemo(
    () => safeEvents.filter((item) => item.event.corner === 'a'),
    [safeEvents],
  );
  const cornerBEvents = useMemo(
    () => safeEvents.filter((item) => item.event.corner === 'b'),
    [safeEvents],
  );

  const stageInfo = mode === 'live' && !isWaitingForReview(fight) ? fightStageInfo(fight.stage, fight.status) : null;
  const isPendingUnstarted = mode === 'live' && fight.status === 'pending' && fight.stage === null;

  const progressPct =
    fightClockMs !== null && fight.limit_ms > 0
      ? Math.min(100, Math.round((fightClockMs / fight.limit_ms) * 100))
      : 0;

  return (
    <section className="arena" aria-label="Fight arena">
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement ?? ''}
      </div>

      <KindBanner kind={fight.kind} />

      <header className="bout-poster">
        <div className="bout-poster__meta">
          <StatusBadge status={fight.status} />
          <span className="badge badge--type">{bugTypeLabel(fight.bug.type)}</span>
          {fight.status === 'no_contest' ? (
            <span className="badge badge--no-contest">NO CONTEST</span>
          ) : null}
          <span className="bout-id mono">{fight.id}</span>
          <span className="bout-date tabular">{formatFightDate(fight)}</span>
        </div>

        <h1 className="poster-title">{fight.bug.title}</h1>

        <p className="bout-matchup">
          <span className="bout-matchup__a">{fight.corners.a.tool_name}</span>
          <span className="bout-matchup__vs">VS</span>
          <span className="bout-matchup__b">{fight.corners.b.tool_name}</span>
        </p>

      </header>

      <ArenaStage
        direction={direction}
        eventCount={safeEvents.length}
        names={{ a: fight.corners.a.tool_name, b: fight.corners.b.tool_name }}
        kindLabel={`${fightKindLabel(fight.kind)} \u00b7 ${mode === 'replay' ? 'Replay' : fightStatusBadge(fight.status).label}`}
        limitLabel={`${formatLimitMs(fight.limit_ms)} limit`}
        seed={fight.id}
        seekCount={seeks}
        playing={mode === 'replay' && replayControls ? replayControls.isPlaying || replayControls.currentMs === 0 : true}
      />
      <p className="ring-legend">
        The sparring is for show and means nothing. A move with a tag is a recorded event: EDIT
        is a big punch, TESTS FAILED is a stumble. Only the referee&apos;s tests score.
      </p>

      <section className="clock-bar" aria-label="Fight timer and controls">
        <div className="clock-display">
          <RingsideBellIcon className="clock-bell" />
          <div className="clock-readout">
            <span className="clock-readout__label">
              {mode === 'live'
                ? stageInfo
                  ? `STAGE: ${stageInfo.label.toUpperCase()}`
                  : isWaitingForReview(fight)
                    ? 'WAITING FOR MANUAL REVIEW'
                    : isPendingUnstarted
                      ? approvalExpired
                        ? 'APPROVAL EXPIRED'
                        : 'WAITING FOR START'
                      : 'RINGSIDE CLOCK'
                : 'FIGHT CLOCK'}
            </span>
            <div className="clock-readout__digits tabular">
              <span>
                {fightClockMs !== null
                  ? formatClockMs(fightClockMs)
                  : mode === 'live' && stageInfo?.code === 'preparing'
                    ? 'Waiting for bell'
                    : isPendingUnstarted
                      ? 'Not started'
                      : 'Not recorded'}
              </span>
              <span className="clock-readout__limit"> / {formatLimitMs(fight.limit_ms)} limit</span>
            </div>
          </div>
        </div>

        {stageInfo ? (
          <div className={`live-stage-bar live-stage-bar--${stageInfo.code}`} role="status">
            <span className="live-stage-bar__tag">{stageInfo.label}</span>
            <span className="live-stage-bar__text">{stageInfo.description}</span>
          </div>
        ) : isPendingUnstarted ? (
          <div className="live-stage-bar" role="status">
            <span className="live-stage-bar__tag">
              {approvalExpired ? 'Approval expired' : 'Pending'}
            </span>
            <span className="live-stage-bar__text">
              {approvalExpired
                ? 'The 10-minute approval expired before the worker picked up this fight. Nothing ran.'
                : 'Approval expired or fight has not been started yet. Nothing is running.'}
            </span>
          </div>
        ) : null}

        <div className="clock-progress" aria-hidden="true">
          <div className="clock-progress__fill" style={{ width: `${progressPct}%` }} />
        </div>

        {mode === 'live' && liveConnectionState && !isPendingUnstarted ? (
          <div className="live-stream-bar">
            <span className={`stream-pill stream-pill--${liveConnectionState}`}>
              {liveConnectionState === 'connected'
                ? 'Stream connected'
                : liveConnectionState === 'connecting'
                  ? 'Connecting to ringside stream...'
                  : liveConnectionState === 'reconnecting'
                    ? 'Connection lost. Reconnecting to ringside stream...'
                    : 'Stream closed'}
            </span>
            {liveConnectionState === 'reconnecting' && onReconnect ? (
              <button type="button" className="btn btn--small btn--secondary" onClick={onReconnect}>
                Reconnect now
              </button>
            ) : null}
          </div>
        ) : null}

        {ownerControls ? <div className="live-owner-controls">{ownerControls}</div> : null}

        {mode === 'replay' && replayControls ? (
          <div className="replay-controls" role="group" aria-label="Replay playback controls">
            <div className="replay-controls__buttons">
              <button
                type="button"
                className="btn btn--primary"
                onClick={replayControls.onPlayPause}
              >
                {replayControls.isPlaying ? 'Pause' : replayControls.currentMs >= replayControls.durationMs ? 'Play again' : 'Play'}
              </button>
              <button
                type="button"
                className="btn btn--secondary"
                onClick={() => {
                  setSeeks((count) => count + 1);
                  replayControls.onRestart();
                }}
              >
                Restart
              </button>

              <div className="speed-group" role="group" aria-label="Playback speed">
                {SPEEDS.map((speedValue) => (
                  <button
                    key={speedValue}
                    type="button"
                    className={`btn btn--small${
                      replayControls.speed === speedValue ? ' btn--speed-active' : ' btn--secondary'
                    }`}
                    aria-pressed={replayControls.speed === speedValue}
                    onClick={() => replayControls.onSpeedChange(speedValue)}
                  >
                    {speedValue}x
                  </button>
                ))}
              </div>

              <button
                type="button"
                className="btn btn--gold"
                onClick={() => {
                  setSeeks((count) => count + 1);
                  replayControls.onSkipToDecision();
                }}
                disabled={replayControls.decisionRevealed}
              >
                {replayControls.decisionRevealed ? 'At the decision' : 'Skip to the decision'}
              </button>
            </div>

            <div className="replay-scrubber">
              <label htmlFor="replay-scrub-range" className="sr-only">
                Replay timeline position
              </label>
              <input
                id="replay-scrub-range"
                type="range"
                min={0}
                max={Math.max(1, replayControls.durationMs)}
                value={Math.min(replayControls.currentMs, Math.max(1, replayControls.durationMs))}
                onChange={(event) => {
                  setSeeks((count) => count + 1);
                  replayControls.onScrub(Number(event.target.value));
                }}
                className="replay-scrubber__input"
              />
              <div className="replay-scrubber__times tabular mono">
                <span>
                  {replayControls.hasAnyRecordedTime
                    ? `Playback position ${formatClockMs(replayControls.currentMs)}`
                    : 'Order playback (exact times not recorded)'}
                </span>
                <span>
                  {replayControls.decisionRevealed
                    ? 'Decision reached'
                    : 'Decision at the end'}
                </span>
                <span>
                  {replayControls.hasAnyRecordedTime
                    ? `Playback length ${formatClockMs(replayControls.durationMs)}`
                    : 'Fight length not recorded'}
                </span>
              </div>
            </div>
          </div>
        ) : null}
      </section>

      <section className="bug-brief-panel">
        <div className="bug-brief">
          <h2 className="bug-brief__label">Bug report given to both corners</h2>
          {fight.bug.report !== null ? (
            <p className="bug-brief__text">{fight.bug.report}</p>
          ) : (
            <p className="bug-brief__text bug-brief__text--muted">
              Bug report text was not included in this payload.
            </p>
          )}
        </div>
      </section>

      <RingRopes />

      {ringEvents.length > 0 ? (
        <section className="ring-bell-feed" aria-labelledby="ring-announcements-heading">
          <h2 id="ring-announcements-heading" className="section-heading section-heading--sub">
            Ringside Bell and Official Calls
          </h2>
          <ol className="event-list event-list--ring">
            {ringEvents.map((item) => (
              <li key={item.event.id} className={`event-item event-item--${item.event.type}`}>
                <span className="event-time tabular mono">
                  {item.event.t_ms !== null ? formatDurationMs(item.event.t_ms) : 'Official'}
                </span>
                <span className="event-tag">{eventTypeLabel(item.event.type)}</span>
                <span className="event-text">{item.event.text}</span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      <section className="corners-arena" aria-labelledby="corner-streams-heading">
        <div className="corners-arena__header">
          <h2 id="corner-streams-heading" className="section-heading">
            Corner Event Streams
          </h2>
          <div className="mobile-corner-tabs" role="group" aria-label="Filter corners on narrow screens">
            <button
              type="button"
              className={`btn btn--small${mobileCornerFilter === 'both' ? ' btn--primary' : ' btn--secondary'}`}
              aria-pressed={mobileCornerFilter === 'both'}
              onClick={() => setMobileCornerFilter('both')}
            >
              Both
            </button>
            <button
              type="button"
              className={`btn btn--small${mobileCornerFilter === 'a' ? ' btn--corner-a' : ' btn--secondary'}`}
              aria-pressed={mobileCornerFilter === 'a'}
              onClick={() => setMobileCornerFilter('a')}
            >
              Corner A
            </button>
            <button
              type="button"
              className={`btn btn--small${mobileCornerFilter === 'b' ? ' btn--corner-b' : ' btn--secondary'}`}
              aria-pressed={mobileCornerFilter === 'b'}
              onClick={() => setMobileCornerFilter('b')}
            >
              Corner B
            </button>
          </div>
        </div>

        {fight.corners.a.tool === 'codex' || fight.corners.b.tool === 'codex' ? (
          <p className="ring-legend">
            Each tool keeps its own kind of log. Claude Code names every search, read and edit, with
            a time. Codex works mostly through shell commands, such as rg to search, cat to read and
            python to edit, and records no times, so a replay spreads its steps evenly. Fewer lines
            do not mean less work.
          </p>
        ) : null}

        <div className={`corners-grid corners-grid--show-${mobileCornerFilter}`}>
          {(['a', 'b'] as const).map((cornerKey) => {
            const corner = fight.corners[cornerKey];
            const items = cornerKey === 'a' ? cornerAEvents : cornerBEvents;
            const notice = cornerTimeNotice[cornerKey];
            const clockValue = cornerClockMs[cornerKey];

            return (
              <section
                key={cornerKey}
                className={`corner-panel corner-panel--${cornerKey}`}
                aria-label={`${cornerKey === 'a' ? 'Red Corner A' : 'Blue Corner B'}: ${corner.tool_name}`}
              >
                <header className="corner-panel__header">
                  <div>
                    <span className={`corner-chip corner-chip--${cornerKey}`}>
                      {cornerKey === 'a' ? 'RED CORNER A' : 'BLUE CORNER B'}
                    </span>
                    <h3 className="corner-panel__title">{corner.tool_name}</h3>
                  </div>
                  <span className="corner-panel__clock tabular mono">
                    {clockValue !== null
                      ? formatClockMs(clockValue)
                      : mode === 'live' && stageInfo?.code === 'preparing'
                        ? 'Waiting'
                        : isPendingUnstarted
                          ? 'Not started'
                          : 'Not recorded'}
                  </span>
                </header>

                {notice ? (
                  <p className="estimated-notice" role="note">
                    {notice}
                  </p>
                ) : null}

                {items.length === 0 ? (
                  <p className="corner-empty">
                    {stageInfo?.code === 'preparing'
                      ? 'Restoring the fighters, the bell has not rung.'
                      : isPendingUnstarted
                        ? 'The approval expired before pickup, or this fight has not started. Nothing ran.'
                        : 'No events recorded yet at this point in the fight.'}
                  </p>
                ) : (
                  <ol className="event-list">
                    {items.map((item) => {
                      const detail = renderEventDetail(item.event);
                      return (
                        <li
                          key={item.event.id}
                          className={`event-item event-item--${item.event.type}`}
                        >
                          <div className="event-item__top">
                            <span className="event-time tabular mono">
                              {item.event.t_ms !== null
                                ? formatDurationMs(item.event.t_ms)
                                : 'Order only'}
                            </span>
                            <span className="event-tag">{eventTypeLabel(item.event.type)}</span>
                            <span className="event-seq mono">#{item.event.id}</span>
                          </div>
                          <p className="event-text">{item.event.text}</p>
                          {detail ? <p className="event-detail mono">{detail}</p> : null}
                        </li>
                      );
                    })}
                  </ol>
                )}
              </section>
            );
          })}
        </div>
      </section>

      <section className="tape-section" aria-labelledby="tale-of-the-tape-heading">
        <h2 id="tale-of-the-tape-heading" className="section-heading">
          Tale of the Tape
        </h2>
        <div className="tape-grid">
          <CornerTapeColumn
            corner={fight.corners.a}
            elapsedMs={cornerClockMs.a}
            showFinalMetadata={decisionRevealed}
          />
          <div className="tape-vs-pillar" aria-hidden="true">
            <span>VS</span>
          </div>
          <CornerTapeColumn
            corner={fight.corners.b}
            elapsedMs={cornerClockMs.b}
            showFinalMetadata={decisionRevealed}
          />
        </div>
      </section>
    </section>
  );
}
