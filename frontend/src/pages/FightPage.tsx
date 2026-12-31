import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Arena } from '../components/Arena';
import { DecisionPanel } from '../components/DecisionPanel';
import { ReviewPanel } from '../components/ReviewPanel';
import { ErrorState, LoadingState, NotFoundState } from '../components/StatusViews';
import {
  ApiError,
  cancelFight,
  getFight,
  getFightEvents,
  getFightReplay,
  subscribeFightStream,
} from '../lib/api';
import { audio } from '../lib/audio';
import { formatOwnerError, isWaitingForReview } from '../lib/format';
import { useOwnerToken } from '../lib/ownerAuth';
import { Link } from '../router';
import {
  advanceClock,
  buildReplayTimeline,
  clampReplayTime,
  getCornerClockMs,
  getFightClockMs,
  getVisibleEvents,
  isDecisionRevealed,
  timeNotice,
  type ReplaySpeed,
  type ScheduledEvent,
} from '../lib/replayTiming';
import type { CornerId, Fight, FightEvent, Replay } from '../types/api';

const STATUS_RANK: Record<Fight['status'], number> = {
  pending: 0,
  running: 1,
  grading: 2,
  finished: 3,
  no_contest: 3,
};

const REFEREE_EVENTS = new Set<FightEvent['type']>(['grade', 'foul', 'review', 'ruling']);

function isRecordedStatus(status: Fight['status']): boolean {
  return status === 'finished' || status === 'no_contest';
}

function isActiveLiveFight(fight: Fight): boolean {
  if (isRecordedStatus(fight.status)) {
    return false;
  }
  if (fight.status === 'pending' && fight.stage === null) {
    return false;
  }
  return true;
}

function mergeEvents(existing: FightEvent[], incoming: FightEvent[]): FightEvent[] {
  const byId = new Map<number, FightEvent>();
  for (const event of existing) {
    byId.set(event.id, event);
  }
  for (const event of incoming) {
    byId.set(event.id, event);
  }
  return Array.from(byId.values()).sort((a, b) => a.id - b.id);
}

function wrapLiveEvents(events: FightEvent[]): ScheduledEvent[] {
  return events.map((event) => ({
    event,
    displayMs: event.t_ms !== null ? Math.max(0, event.t_ms) : 0,
    estimated: event.t_ms === null,
    phase:
      event.type === 'fight_start'
        ? 'start'
        : event.type === 'decision' || event.type === 'no_contest'
          ? 'decision'
          : event.type === 'grade' || event.type === 'review' || event.type === 'ruling'
            ? 'grading'
            : 'fight',
  }));
}

function computeLiveTimeNotice(events: FightEvent[]): Record<CornerId, string | null> {
  // The referee writes grades and fouls after the action, so they never have a time.
  const steps = events.filter((event) => !REFEREE_EVENTS.has(event.type));
  return {
    a: timeNotice(steps.filter((event) => event.corner === 'a')),
    b: timeNotice(steps.filter((event) => event.corner === 'b')),
  };
}

export function FightPage({ fightId }: { fightId: string }) {
  const { token, forgetToken } = useOwnerToken();

  const [fight, setFight] = useState<Fight | null>(null);
  const [replay, setReplay] = useState<Replay | null>(null);
  const [liveEvents, setLiveEvents] = useState<FightEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [streamNonce, setStreamNonce] = useState(0);
  const [streamStatus, setStreamStatus] = useState<
    'connecting' | 'connected' | 'reconnecting' | 'closed'
  >('connecting');
  const [liveNowMs, setLiveNowMs] = useState(() => Date.now());
  const [announcement, setAnnouncement] = useState('');
  const [approvalExpired, setApprovalExpired] = useState(false);
  const wasPreparingRef = useRef<string | null>(null);

  // Owner cancel controls state (only used when owner token is in memory)
  const [confirmCancelOpen, setConfirmCancelOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const cancelInFlightRef = useRef(false);

  // Replay clock state
  const [currentMs, setCurrentMs] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeed] = useState<ReplaySpeed>(1);
  const lastFrameRef = useRef<number | null>(null);
  // Someone who watched the fight live has already seen it, so open its replay at the decision.
  const watchedLiveRef = useRef<string | null>(null);
  const latestEventIdRef = useRef(0);

  const retry = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  const reconnectStream = useCallback(() => {
    setStreamNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    wasPreparingRef.current = null;
    setApprovalExpired(false);
  }, [fightId]);

  // This page is an arena, however the visitor got here.
  useEffect(() => audio.begin(), []);

  // Load fight and either replay or initial live events.
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setNotFound(null);
    setFight(null);
    setReplay(null);
    setLiveEvents([]);
    latestEventIdRef.current = 0;
    setCurrentMs(0);
    setIsPlaying(false);
    setAnnouncement('');
    setConfirmCancelOpen(false);
    setCancelError(null);

    async function load() {
      const loadedFight = await getFight(fightId, controller.signal);
      if (controller.signal.aborted) {
        return;
      }

      if (isRecordedStatus(loadedFight.status)) {
        const loadedReplay = await getFightReplay(fightId, controller.signal);
        if (controller.signal.aborted) {
          return;
        }
        setFight(loadedReplay.fight);
        setReplay(loadedReplay);
        if (watchedLiveRef.current === fightId) {
          watchedLiveRef.current = null;
          setCurrentMs(buildReplayTimeline(loadedReplay.fight, loadedReplay.events).durationMs);
        }
        setLoading(false);
        return;
      }

      const initialEvents = await getFightEvents(fightId, 0, controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      const merged = mergeEvents([], initialEvents.events);
      latestEventIdRef.current = merged.length > 0 ? (merged[merged.length - 1]?.id ?? 0) : 0;
      if (loadedFight.stage === 'preparing') {
        wasPreparingRef.current = fightId;
        setApprovalExpired(false);
      } else if (loadedFight.status === 'pending' && loadedFight.stage === null) {
        if (wasPreparingRef.current === fightId) {
          setApprovalExpired(true);
          setAnnouncement('Approval expired before the worker picked up this fight. Nothing ran.');
        }
        setStreamStatus('closed');
      }
      setFight(loadedFight);
      setLiveEvents(merged);
      setLoading(false);
    }

    load().catch((err: unknown) => {
      if (controller.signal.aborted) {
        return;
      }
      setLoading(false);
      if (err instanceof ApiError && err.status === 404) {
        setNotFound(err.message);
        return;
      }
      if (err instanceof ApiError) {
        setError(err.message);
        return;
      }
      setError('Could not load this fight. Try again.');
    });

    return () => {
      controller.abort();
    };
  }, [fightId, reloadNonce]);

  const isReplayMode = replay !== null;
  const fightStatus = fight?.status ?? null;
  const activeFightId = fight && isActiveLiveFight(fight) ? fight.id : null;

  const refreshActiveFightMetadata = useCallback(
    (id: string) => {
      getFight(id)
        .then((refreshed) => {
          if (isRecordedStatus(refreshed.status)) {
            watchedLiveRef.current = id;
            setReloadNonce((n) => n + 1);
            return;
          }
          if (refreshed.stage === 'preparing') {
            wasPreparingRef.current = id;
            setApprovalExpired(false);
          } else if (refreshed.status === 'pending' && refreshed.stage === null) {
            if (wasPreparingRef.current === id) {
              setApprovalExpired(true);
              setAnnouncement(
                'Approval expired before the worker picked up this fight. Nothing ran.',
              );
            }
            setStreamStatus('closed');
          }
          setFight((prev) => {
            if (!prev || prev.id !== id) {
              return prev;
            }
            if (STATUS_RANK[refreshed.status] < STATUS_RANK[prev.status]) {
              return refreshed.stage === 'stopping' ? { ...prev, stage: 'stopping' } : prev;
            }
            return refreshed;
          });
        })
        .catch(() => {
          // Ignore transient metadata poll failures while SSE is active.
        });
    },
    [],
  );

  // Subscribe to live EventSource while fight is pending, running, or grading.
  // Keeping activeFightId stable across pending -> running -> grading avoids tearing down SSE.
  useEffect(() => {
    if (!activeFightId) {
      return;
    }

    const unsubscribe = subscribeFightStream(activeFightId, latestEventIdRef.current, {
      onEvent: (event) => {
        if (event.id > latestEventIdRef.current) {
          latestEventIdRef.current = event.id;
        }
        setLiveEvents((prev) => mergeEvents(prev, [event]));
        if (event.type === 'fight_start') {
          setFight((prev) => {
            if (!prev) {
              return prev;
            }
            return {
              ...prev,
              status: prev.status === 'pending' ? 'running' : prev.status,
              stage: prev.stage === 'stopping' ? 'stopping' : 'fighting',
            };
          });
          setAnnouncement('The opening bell rang. Fight is underway.');
        } else if (event.type === 'grade') {
          setFight((prev) => {
            if (!prev) {
              return prev;
            }
            return {
              ...prev,
              status: prev.status === 'running' || prev.status === 'pending' ? 'grading' : prev.status,
              stage: prev.stage === 'stopping' ? 'stopping' : 'grading',
            };
          });
        } else if (event.type === 'review' || event.type === 'ruling') {
          refreshActiveFightMetadata(activeFightId);
        } else if (event.type === 'decision' || event.type === 'no_contest') {
          setAnnouncement('Fight complete. Loading official decision.');
        }
      },
      onEnd: () => {
        watchedLiveRef.current = activeFightId;
        setReloadNonce((n) => n + 1);
      },
      onStatusChange: (status) => {
        setStreamStatus(status);
      },
      onReconnectOpen: () => {
        refreshActiveFightMetadata(activeFightId);
      },
    });

    return unsubscribe;
  }, [activeFightId, streamNonce, refreshActiveFightMetadata]);

  // Periodically sync stage changes (preparing -> fighting -> grading -> stopping) while active.
  useEffect(() => {
    if (!activeFightId) {
      return;
    }
    const timer = setInterval(() => {
      refreshActiveFightMetadata(activeFightId);
    }, 5000);
    return () => {
      clearInterval(timer);
    };
  }, [activeFightId, refreshActiveFightMetadata]);

  // Tick the live clock while status is running.
  useEffect(() => {
    if (fightStatus !== 'running') {
      return;
    }
    const timer = setInterval(() => {
      setLiveNowMs(Date.now());
    }, 250);
    return () => {
      clearInterval(timer);
    };
  }, [fightStatus]);

  // Build pure replay timeline.
  const timeline = useMemo(() => {
    if (!replay) {
      return null;
    }
    return buildReplayTimeline(replay.fight, replay.events);
  }, [replay]);

  // Drive single replay clock with requestAnimationFrame.
  useEffect(() => {
    if (!isPlaying || !timeline) {
      lastFrameRef.current = null;
      return;
    }

    let rafId = 0;
    const step = (timestamp: number) => {
      if (lastFrameRef.current === null) {
        lastFrameRef.current = timestamp;
      }
      const delta = timestamp - lastFrameRef.current;
      lastFrameRef.current = timestamp;

      setCurrentMs((prev) => {
        const result = advanceClock(prev, delta, speed, timeline.durationMs);
        if (result.reachedEnd) {
          setIsPlaying(false);
          setAnnouncement('Replay reached the official decision.');
        }
        return result.nextMs;
      });

      rafId = window.requestAnimationFrame(step);
    };

    rafId = window.requestAnimationFrame(step);
    return () => {
      window.cancelAnimationFrame(rafId);
      lastFrameRef.current = null;
    };
  }, [isPlaying, speed, timeline]);

  const handlePlayPause = useCallback(() => {
    if (!timeline) {
      return;
    }
    setIsPlaying((prev) => {
      if (!prev && currentMs >= timeline.durationMs) {
        setCurrentMs(0);
        return true;
      }
      return !prev;
    });
  }, [timeline, currentMs]);

  const handleRestart = useCallback(() => {
    setIsPlaying(false);
    setCurrentMs(0);
    setAnnouncement('Replay reset to the opening bell.');
  }, []);

  const handleScrub = useCallback(
    (ms: number) => {
      if (!timeline) {
        return;
      }
      setCurrentMs(clampReplayTime(ms, timeline.durationMs));
    },
    [timeline],
  );

  const handleSkipToDecision = useCallback(() => {
    if (!timeline) {
      return;
    }
    setIsPlaying(false);
    setCurrentMs(timeline.durationMs);
    setAnnouncement('Skipped to the official decision.');
  }, [timeline]);

  const handleConfirmCancel = useCallback(async () => {
    if (!token || !activeFightId || cancelInFlightRef.current) {
      return;
    }
    cancelInFlightRef.current = true;
    setCancelling(true);
    setCancelError(null);
    try {
      const updated = await cancelFight(token, activeFightId);
      setFight(updated);
      setConfirmCancelOpen(false);
      setAnnouncement('Cancel requested. Cleaning up both fighters.');
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          forgetToken();
        }
        setCancelError(formatOwnerError(err.status, err.code, err.message));
      } else {
        setCancelError('Could not cancel the fight. Try again.');
      }
    } finally {
      cancelInFlightRef.current = false;
      setCancelling(false);
    }
  }, [token, activeFightId, forgetToken]);

  if (notFound) {
    return <NotFoundState title="Fight not found" message={notFound} />;
  }

  if (error) {
    return <ErrorState title="Could not load fight" message={error} onRetry={retry} />;
  }

  if (loading || !fight) {
    return <LoadingState message="Loading bout from the referee..." />;
  }

  if (isReplayMode && timeline) {
    // Until Play is pressed the bell has not rung, so that viewers see and hear it when it does.
    const beforeBell = !isPlaying && currentMs === 0 && timeline.durationMs > 0;
    const visibleEvents = beforeBell ? [] : getVisibleEvents(timeline, currentMs);
    const revealed = isDecisionRevealed(timeline, currentMs);
    const fightClockMs = getFightClockMs(timeline, currentMs);
    const cornerClockMs: Record<CornerId, number | null> = {
      a: getCornerClockMs(timeline, fight, 'a', currentMs),
      b: getCornerClockMs(timeline, fight, 'b', currentMs),
    };

    return (
      <div className="fight-page">
        <Arena
          fight={fight}
          mode="replay"
          visibleEvents={visibleEvents}
          fightClockMs={fightClockMs}
          cornerClockMs={cornerClockMs}
          cornerTimeNotice={timeline.cornerTimeNotice}
          decisionRevealed={revealed}
          announcement={announcement}
          replayControls={{
            isPlaying,
            speed,
            currentMs,
            durationMs: timeline.durationMs,
            decisionAtMs: timeline.decisionAtMs,
            decisionRevealed: revealed,
            hasAnyRecordedTime: timeline.hasAnyRecordedTime,
            onPlayPause: handlePlayPause,
            onRestart: handleRestart,
            onScrub: handleScrub,
            onSpeedChange: setSpeed,
            onSkipToDecision: handleSkipToDecision,
          }}
        />
        <DecisionPanel
          fight={fight}
          mode="replay"
          decisionRevealed={revealed}
          onSkipToDecision={handleSkipToDecision}
        />
      </div>
    );
  }

  // Live mode calculations using the exact same Arena component.
  const wrappedLive = wrapLiveEvents(liveEvents);
  const maxEventMs = liveEvents.reduce<number | null>(
    (max, event) =>
      event.t_ms !== null ? (max === null ? event.t_ms : Math.max(max, event.t_ms)) : max,
    null,
  );

  let liveClockMs: number | null = maxEventMs;
  if (fight.status === 'pending' && fight.started_at === null && maxEventMs === null) {
    liveClockMs = null;
  } else if (fight.status === 'running' && fight.started_at) {
    const startedMs = Date.parse(fight.started_at);
    if (!Number.isNaN(startedMs)) {
      liveClockMs = Math.min(fight.limit_ms, Math.max(maxEventMs ?? 0, liveNowMs - startedMs));
    }
  }

  const cornerClockMs: Record<CornerId, number | null> = { a: null, b: null };
  for (const cornerKey of ['a', 'b'] as const) {
    const terminal = liveEvents.find(
      (event) =>
        event.corner === cornerKey &&
        (event.type === 'finished' || event.type === 'timeout' || event.type === 'crash'),
    );
    if (
      terminal &&
      (terminal.type === 'finished' || terminal.type === 'timeout' || terminal.type === 'crash')
    ) {
      cornerClockMs[cornerKey] = terminal.data.time_ms;
    } else if (fight.corners[cornerKey].time_ms !== null) {
      cornerClockMs[cornerKey] = fight.corners[cornerKey].time_ms;
    } else if (fight.status === 'running') {
      cornerClockMs[cornerKey] = liveClockMs;
    } else {
      cornerClockMs[cornerKey] = null;
    }
  }

  const isPendingUnstarted = fight.status === 'pending' && fight.stage === null;

  const ownerControls =
    token !== null && activeFightId !== null && !isWaitingForReview(fight) ? (
      <div className="owner-inline-bar" role="region" aria-label="Owner live controls">
        <div className="owner-inline-bar__head">
          <span className="owner-inline-bar__label">Owner controls</span>
          {fight.stage === 'stopping' ? (
            <span className="owner-inline-bar__status">
              Cancel requested. Waiting for both fighters to clean up.
            </span>
          ) : !confirmCancelOpen ? (
            <button
              type="button"
              className="btn btn--small btn--danger"
              onClick={() => {
                setCancelError(null);
                setConfirmCancelOpen(true);
              }}
              disabled={cancelling}
            >
              Cancel fight
            </button>
          ) : null}
        </div>

        {confirmCancelOpen && fight.stage !== 'stopping' ? (
          <div className="owner-confirm-inline">
            <p className="owner-confirm-inline__text">
              Stop this fight now? Both fighters will be cleaned up before it ends as a no contest.
            </p>
            <div className="owner-confirm-inline__actions">
              <button
                type="button"
                className="btn btn--small btn--danger"
                onClick={handleConfirmCancel}
                disabled={cancelling}
              >
                {cancelling ? 'Stopping...' : 'Confirm cancel'}
              </button>
              <button
                type="button"
                className="btn btn--small btn--secondary"
                onClick={() => setConfirmCancelOpen(false)}
                disabled={cancelling}
              >
                Keep running
              </button>
            </div>
          </div>
        ) : null}

        {cancelError ? (
          <p className="owner-inline-bar__error" role="alert">
            {cancelError}
          </p>
        ) : null}
      </div>
    ) : token !== null && isPendingUnstarted ? (
      <div className="owner-inline-bar" role="region" aria-label="Owner live controls">
        <div className="owner-inline-bar__head">
          <span className="owner-inline-bar__label">Owner controls</span>
          <span className="owner-inline-bar__status">
            Approval expired before pickup. Nothing ran.
          </span>
          <Link to="/owner" className="btn btn--small btn--gold">
            Open Promoter's Office
          </Link>
        </div>
      </div>
    ) : null;

  return (
    <div className="fight-page">
      <Arena
        fight={fight}
        mode="live"
        visibleEvents={wrappedLive}
        fightClockMs={liveClockMs}
        cornerClockMs={cornerClockMs}
        cornerTimeNotice={computeLiveTimeNotice(liveEvents)}
        decisionRevealed={false}
        liveConnectionState={streamStatus}
        onReconnect={reconnectStream}
        ownerControls={ownerControls}
        announcement={announcement}
        approvalExpired={approvalExpired}
      />
      {isWaitingForReview(fight) ? (
        <ReviewPanel
          fight={fight}
          token={token}
          onUpdated={(updated) => {
            if (isRecordedStatus(updated.status)) {
              watchedLiveRef.current = updated.id;
              setReloadNonce((n) => n + 1);
            } else {
              setFight(updated);
            }
          }}
          onUnauthorized={forgetToken}
        />
      ) : (
        <DecisionPanel
          fight={fight}
          mode="live"
          decisionRevealed={false}
          approvalExpired={approvalExpired}
        />
      )}
    </div>
  );
}
