import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Arena } from '../components/Arena';
import { DecisionPanel } from '../components/DecisionPanel';
import { ErrorState, LoadingState, NotFoundState } from '../components/StatusViews';
import {
  ApiError,
  getFight,
  getFightEvents,
  getFightReplay,
  subscribeFightStream,
} from '../lib/api';
import {
  advanceClock,
  buildReplayTimeline,
  clampReplayTime,
  getCornerClockMs,
  getFightClockMs,
  getVisibleEvents,
  isDecisionRevealed,
  type ReplaySpeed,
  type ScheduledEvent,
} from '../lib/replayTiming';
import type { CornerId, Fight, FightEvent, Replay } from '../types/api';

function isRecordedStatus(status: Fight['status']): boolean {
  return status === 'finished' || status === 'no_contest';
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
          : event.type === 'grade'
            ? 'grading'
            : 'fight',
  }));
}

function computeLiveCornerEstimated(events: FightEvent[]): Record<CornerId, boolean> {
  const result: Record<CornerId, boolean> = { a: false, b: false };
  const cornerEnded: Record<CornerId, boolean> = { a: false, b: false };
  for (const event of events) {
    if (event.corner === null) {
      continue;
    }
    if (event.type === 'grade') {
      cornerEnded[event.corner] = true;
      continue;
    }
    if (event.type === 'foul' && cornerEnded[event.corner] && event.t_ms === null) {
      continue;
    }
    if (event.t_ms === null) {
      result[event.corner] = true;
    }
    if (event.type === 'finished' || event.type === 'timeout' || event.type === 'crash') {
      cornerEnded[event.corner] = true;
    }
  }
  return result;
}

export function FightPage({ fightId }: { fightId: string }) {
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

  // Replay clock state
  const [currentMs, setCurrentMs] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeed] = useState<ReplaySpeed>(1);
  const lastFrameRef = useRef<number | null>(null);
  // Someone who watched the fight live has already seen it, so open its replay at the decision.
  const watchedLiveRef = useRef<string | null>(null);

  const retry = useCallback(() => {
    setReloadNonce((n) => n + 1);
  }, []);

  const reconnectStream = useCallback(() => {
    setStreamNonce((n) => n + 1);
  }, []);

  // Load fight and either replay or initial live events.
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setNotFound(null);
    setFight(null);
    setReplay(null);
    setLiveEvents([]);
    setCurrentMs(0);
    setIsPlaying(false);
    setAnnouncement('');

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
      setFight(loadedFight);
      setLiveEvents(mergeEvents([], initialEvents.events));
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

  // Subscribe to live EventSource when fight is pending, running, or grading.
  const latestEventIdRef = useRef(0);
  useEffect(() => {
    latestEventIdRef.current =
      liveEvents.length > 0 ? (liveEvents[liveEvents.length - 1]?.id ?? 0) : 0;
  }, [liveEvents]);

  useEffect(() => {
    if (!fight || isRecordedStatus(fight.status)) {
      return;
    }

    const unsubscribe = subscribeFightStream(fight.id, latestEventIdRef.current, {
      onEvent: (event) => {
        setLiveEvents((prev) => mergeEvents(prev, [event]));
        if (event.type === 'fight_start') {
          setFight((prev) => (prev && prev.status === 'pending' ? { ...prev, status: 'running' } : prev));
          setAnnouncement('The opening bell rang. Fight is underway.');
        } else if (event.type === 'grade') {
          setFight((prev) =>
            prev && (prev.status === 'running' || prev.status === 'pending')
              ? { ...prev, status: 'grading' }
              : prev,
          );
        } else if (event.type === 'decision' || event.type === 'no_contest') {
          setAnnouncement('Fight complete. Loading official decision.');
        }
      },
      onEnd: () => {
        watchedLiveRef.current = fight.id;
        setReloadNonce((n) => n + 1);
      },
      onStatusChange: (status) => {
        setStreamStatus(status);
      },
    });

    return unsubscribe;
  }, [fight?.id, fightStatus, streamNonce]);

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
    const visibleEvents = getVisibleEvents(timeline, currentMs);
    const revealed = isDecisionRevealed(timeline, currentMs);
    const fightClockMs = getFightClockMs(timeline, currentMs);
    const cornerClockMs: Record<CornerId, number> = {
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
          cornerHasEstimatedTimes={timeline.cornerHasEstimatedTimes}
          decisionRevealed={revealed}
          announcement={announcement}
          replayControls={{
            isPlaying,
            speed,
            currentMs,
            durationMs: timeline.durationMs,
            decisionAtMs: timeline.decisionAtMs,
            decisionRevealed: revealed,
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
  const maxEventMs = liveEvents.reduce(
    (max, event) => (event.t_ms !== null ? Math.max(max, event.t_ms) : max),
    0,
  );
  let liveClockMs = maxEventMs;
  if (fight.status === 'running' && fight.started_at) {
    const startedMs = Date.parse(fight.started_at);
    if (!Number.isNaN(startedMs)) {
      liveClockMs = Math.min(fight.limit_ms, Math.max(maxEventMs, liveNowMs - startedMs));
    }
  }

  const cornerClockMs: Record<CornerId, number> = { a: liveClockMs, b: liveClockMs };
  for (const cornerKey of ['a', 'b'] as const) {
    const terminal = liveEvents.find(
      (event) =>
        event.corner === cornerKey &&
        (event.type === 'finished' || event.type === 'timeout' || event.type === 'crash'),
    );
    if (terminal && (terminal.type === 'finished' || terminal.type === 'timeout' || terminal.type === 'crash')) {
      cornerClockMs[cornerKey] = terminal.data.time_ms;
    } else if (fight.corners[cornerKey].time_ms !== null) {
      cornerClockMs[cornerKey] = fight.corners[cornerKey].time_ms;
    }
  }

  return (
    <div className="fight-page">
      <Arena
        fight={fight}
        mode="live"
        visibleEvents={wrappedLive}
        fightClockMs={liveClockMs}
        cornerClockMs={cornerClockMs}
        cornerHasEstimatedTimes={computeLiveCornerEstimated(liveEvents)}
        decisionRevealed={false}
        liveConnectionState={streamStatus}
        onReconnect={reconnectStream}
        announcement={announcement}
      />
      <DecisionPanel fight={fight} mode="live" decisionRevealed={false} />
    </div>
  );
}
