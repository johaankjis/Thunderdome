import type { CornerId, Fight, FightEvent } from '../types/api';

export type ReplaySpeed = 1 | 4 | 16;

export type EventPhase = 'start' | 'fight' | 'grading' | 'decision';

export interface ScheduledEvent {
  event: FightEvent;
  displayMs: number;
  estimated: boolean;
  phase: EventPhase;
}

export interface ReplayTimeline {
  scheduled: ScheduledEvent[];
  actionEndMs: number;
  decisionAtMs: number;
  durationMs: number;
  // Null when the record does not say when this corner started.
  cornerStartMs: Record<CornerId, number | null>;
  cornerEndMs: Record<CornerId, number>;
  cornerTimeNotice: Record<CornerId, string | null>;
  hasDecisionEvent: boolean;
  hasAnyRecordedTime: boolean;
}

export const ESTIMATED_TIME_NOTICE = 'Order recorded, exact times not recorded';
export const PARTLY_ESTIMATED_TIME_NOTICE = 'Order recorded, some exact times not recorded';

export function timeNotice(events: readonly FightEvent[]): string | null {
  if (events.every((event) => event.t_ms !== null)) {
    return null;
  }
  return events.some((event) => event.t_ms !== null && !isCornerTerminalEvent(event))
    ? PARTLY_ESTIMATED_TIME_NOTICE
    : ESTIMATED_TIME_NOTICE;
}

const GRADING_STEP_MS = 1000;
const DECISION_GAP_MS = 1500;

const PHASE_ORDER: Record<EventPhase, number> = {
  start: 0,
  fight: 1,
  grading: 2,
  decision: 3,
};

function isCornerTerminalEvent(
  event: FightEvent,
): event is Extract<FightEvent, { type: 'finished' | 'timeout' | 'crash' }> {
  return event.type === 'finished' || event.type === 'timeout' || event.type === 'crash';
}

function computeCornerStartMs(
  items: readonly FightEvent[],
  cornerTimeMs: number | null,
): number | null {
  const terminal = items.find(isCornerTerminalEvent);
  if (!terminal || terminal.t_ms === null) {
    return null;
  }
  const durationMs =
    cornerTimeMs !== null && Number.isFinite(cornerTimeMs)
      ? cornerTimeMs
      : Number.isFinite(terminal.data.time_ms)
        ? terminal.data.time_ms
        : null;
  if (durationMs === null) {
    return null;
  }
  return Math.max(0, terminal.t_ms - durationMs);
}

function resolveCornerFightEvents(
  items: FightEvent[],
  cornerTimeMs: number | null,
  otherCornerTimeMs: number | null,
  limitMs: number,
  startMs: number,
): { scheduled: ScheduledEvent[]; endMs: number } {
  if (items.length === 0) {
    return {
      scheduled: [],
      endMs: cornerTimeMs !== null ? Math.max(0, startMs + cornerTimeMs) : 0,
    };
  }

  const rawAnchors: Array<number | null> = items.map((event) => {
    if (event.t_ms !== null) {
      return Math.max(0, event.t_ms);
    }
    if (isCornerTerminalEvent(event) && Number.isFinite(event.data.time_ms)) {
      return Math.max(0, startMs + event.data.time_ms);
    }
    return null;
  });

  // Enforce non-decreasing known anchors so event order never inverts.
  let maxKnown = startMs;
  let hasAnyKnown = false;
  const anchors: Array<number | null> = rawAnchors.map((val) => {
    if (val === null) {
      return null;
    }
    hasAnyKnown = true;
    const monotonic = Math.max(maxKnown, val);
    maxKnown = monotonic;
    return monotonic;
  });

  let upperBoundMs: number;
  if (cornerTimeMs !== null && Number.isFinite(cornerTimeMs)) {
    upperBoundMs = Math.max(0, startMs + cornerTimeMs, maxKnown);
  } else if (hasAnyKnown) {
    upperBoundMs = maxKnown;
  } else if (otherCornerTimeMs !== null && Number.isFinite(otherCornerTimeMs) && otherCornerTimeMs > 0) {
    upperBoundMs = otherCornerTimeMs;
  } else if (limitMs > 0) {
    upperBoundMs = limitMs;
  } else {
    upperBoundMs = items.length * 1000;
  }

  const resolvedTimes: number[] = new Array<number>(items.length).fill(0);
  let i = 0;
  while (i < items.length) {
    const anchor = anchors[i];
    if (anchor !== null && anchor !== undefined) {
      resolvedTimes[i] = anchor;
      i += 1;
      continue;
    }

    const runStart = i;
    while (i < items.length && anchors[i] === null) {
      i += 1;
    }
    const runEnd = i - 1;
    const count = runEnd - runStart + 1;
    const prevMs = runStart === 0 ? startMs : (resolvedTimes[runStart - 1] ?? startMs);
    const nextAnchor = i < items.length ? anchors[i] : null;
    const nextMs = nextAnchor !== null && nextAnchor !== undefined ? nextAnchor : upperBoundMs;
    const gap = Math.max(0, nextMs - prevMs);

    for (let k = 0; k < count; k += 1) {
      resolvedTimes[runStart + k] = Math.round(prevMs + (gap * (k + 1)) / (count + 1));
    }
  }

  const scheduled: ScheduledEvent[] = items.map((event, idx) => ({
    event,
    displayMs: resolvedTimes[idx] ?? 0,
    estimated: event.t_ms === null,
    phase: 'fight',
  }));

  const maxScheduled = scheduled.reduce((acc, item) => Math.max(acc, item.displayMs), 0);
  const endMs =
    cornerTimeMs !== null && Number.isFinite(cornerTimeMs)
      ? Math.max(0, startMs + cornerTimeMs, maxScheduled)
      : maxScheduled;

  return {
    scheduled,
    endMs,
  };
}

export function buildReplayTimeline(
  fight: Fight,
  events: readonly FightEvent[],
): ReplayTimeline {
  const sortedEvents = [...events].sort((a, b) => a.id - b.id);

  const startEvents: FightEvent[] = [];
  const cornerFightEvents: Record<CornerId, FightEvent[]> = { a: [], b: [] };
  const cornerEnded: Record<CornerId, boolean> = { a: false, b: false };
  const gradingEvents: FightEvent[] = [];
  const decisionEvents: FightEvent[] = [];

  for (const event of sortedEvents) {
    if (event.type === 'fight_start') {
      startEvents.push(event);
      continue;
    }
    if (event.type === 'decision' || event.type === 'no_contest') {
      decisionEvents.push(event);
      continue;
    }
    if (event.type === 'grade' || event.type === 'review' || event.type === 'ruling') {
      if (event.corner !== null) {
        cornerEnded[event.corner] = true;
      }
      gradingEvents.push(event);
      continue;
    }
    if (event.type === 'foul') {
      if (event.corner === null || (cornerEnded[event.corner] && event.t_ms === null)) {
        gradingEvents.push(event);
      } else {
        cornerFightEvents[event.corner].push(event);
      }
      continue;
    }
    if (event.corner !== null) {
      cornerFightEvents[event.corner].push(event);
      if (isCornerTerminalEvent(event)) {
        cornerEnded[event.corner] = true;
      }
    } else {
      gradingEvents.push(event);
    }
  }

  const scheduledStart: ScheduledEvent[] = startEvents.map((event) => ({
    event,
    displayMs: event.t_ms !== null ? Math.max(0, event.t_ms) : 0,
    estimated: event.t_ms === null,
    phase: 'start',
  }));

  const cornerStartA = computeCornerStartMs(cornerFightEvents.a, fight.corners.a.time_ms);
  const cornerStartB = computeCornerStartMs(cornerFightEvents.b, fight.corners.b.time_ms);

  const cornerAResolved = resolveCornerFightEvents(
    cornerFightEvents.a,
    fight.corners.a.time_ms,
    fight.corners.b.time_ms,
    fight.limit_ms,
    cornerStartA ?? 0,
  );

  const cornerBResolved = resolveCornerFightEvents(
    cornerFightEvents.b,
    fight.corners.b.time_ms,
    fight.corners.a.time_ms,
    fight.limit_ms,
    cornerStartB ?? 0,
  );

  const maxFightEventMs = Math.max(
    0,
    ...scheduledStart.map((e) => e.displayMs),
    ...cornerAResolved.scheduled.map((e) => e.displayMs),
    ...cornerBResolved.scheduled.map((e) => e.displayMs),
  );

  let actionEndMs = maxFightEventMs;
  if (fight.status === 'finished') {
    actionEndMs = Math.max(
      actionEndMs,
      cornerAResolved.endMs,
      cornerBResolved.endMs,
    );
  } else {
    if (cornerFightEvents.a.length > 0) {
      actionEndMs = Math.max(actionEndMs, cornerAResolved.endMs);
    }
    if (cornerFightEvents.b.length > 0) {
      actionEndMs = Math.max(actionEndMs, cornerBResolved.endMs);
    }
  }

  let cursorMs = actionEndMs;
  const scheduledGrading: ScheduledEvent[] = gradingEvents.map((event) => {
    const displayMs =
      event.t_ms !== null
        ? Math.max(cursorMs, event.t_ms)
        : cursorMs + GRADING_STEP_MS;
    cursorMs = displayMs;
    return {
      event,
      displayMs,
      estimated: event.t_ms === null,
      phase: 'grading',
    };
  });

  const hasFightOrGradingContent =
    actionEndMs > 0 ||
    cornerFightEvents.a.length > 0 ||
    cornerFightEvents.b.length > 0 ||
    gradingEvents.length > 0;

  let decisionAtMs: number;
  const scheduledDecision: ScheduledEvent[] = [];

  if (decisionEvents.length > 0) {
    decisionEvents.forEach((event, idx) => {
      let displayMs: number;
      if (event.t_ms !== null) {
        displayMs = Math.max(cursorMs, event.t_ms);
      } else if (idx === 0) {
        displayMs = hasFightOrGradingContent ? cursorMs + DECISION_GAP_MS : 0;
      } else {
        displayMs = cursorMs;
      }
      cursorMs = displayMs;
      scheduledDecision.push({
        event,
        displayMs,
        estimated: event.t_ms === null,
        phase: 'decision',
      });
    });
    decisionAtMs = scheduledDecision[0]?.displayMs ?? cursorMs;
  } else {
    decisionAtMs = hasFightOrGradingContent ? cursorMs + DECISION_GAP_MS : 0;
  }

  const allScheduled = [
    ...scheduledStart,
    ...cornerAResolved.scheduled,
    ...cornerBResolved.scheduled,
    ...scheduledGrading,
    ...scheduledDecision,
  ].sort((x, y) => {
    if (x.displayMs !== y.displayMs) {
      return x.displayMs - y.displayMs;
    }
    if (PHASE_ORDER[x.phase] !== PHASE_ORDER[y.phase]) {
      return PHASE_ORDER[x.phase] - PHASE_ORDER[y.phase];
    }
    return x.event.id - y.event.id;
  });

  const maxAllMs = allScheduled.reduce((acc, item) => Math.max(acc, item.displayMs), 0);
  const durationMs = Math.max(decisionAtMs, maxAllMs);

  const hasAnyRecordedTime =
    fight.corners.a.time_ms !== null ||
    fight.corners.b.time_ms !== null ||
    sortedEvents.some((event) => event.type !== 'fight_start' && event.t_ms !== null);

  return {
    scheduled: allScheduled,
    actionEndMs,
    decisionAtMs,
    durationMs,
    cornerStartMs: {
      a: cornerStartA,
      b: cornerStartB,
    },
    cornerEndMs: {
      a: cornerAResolved.endMs,
      b: cornerBResolved.endMs,
    },
    cornerTimeNotice: {
      a: timeNotice(cornerFightEvents.a),
      b: timeNotice(cornerFightEvents.b),
    },
    hasDecisionEvent: decisionEvents.length > 0,
    hasAnyRecordedTime,
  };
}

export function clampReplayTime(ms: number, durationMs: number): number {
  if (!Number.isFinite(ms)) {
    return 0;
  }
  const safeDuration = Math.max(0, Number.isFinite(durationMs) ? durationMs : 0);
  return Math.min(safeDuration, Math.max(0, ms));
}

export function advanceClock(
  currentMs: number,
  deltaRealMs: number,
  speed: ReplaySpeed,
  durationMs: number,
): { nextMs: number; reachedEnd: boolean } {
  const safeDelta = Math.max(0, Number.isFinite(deltaRealMs) ? deltaRealMs : 0);
  const safeDuration = Math.max(0, Number.isFinite(durationMs) ? durationMs : 0);
  const rawNext = Math.max(0, currentMs) + safeDelta * speed;
  if (rawNext >= safeDuration) {
    return { nextMs: safeDuration, reachedEnd: true };
  }
  return { nextMs: rawNext, reachedEnd: false };
}

export function getVisibleEvents(
  timeline: ReplayTimeline,
  currentMs: number,
): ScheduledEvent[] {
  const safeMs = Math.max(0, currentMs);
  return timeline.scheduled.filter((item) => item.displayMs <= safeMs);
}

export function isDecisionRevealed(
  timeline: ReplayTimeline,
  currentMs: number,
): boolean {
  return currentMs >= timeline.decisionAtMs;
}

export function getFightClockMs(
  timeline: ReplayTimeline,
  currentMs: number,
): number | null {
  if (!timeline.hasAnyRecordedTime) {
    return null;
  }
  return Math.min(Math.max(0, currentMs), timeline.actionEndMs);
}

export function getCornerClockMs(
  timeline: ReplayTimeline,
  fight: Fight,
  corner: CornerId,
  currentMs: number,
): number | null {
  const recordedTime = fight.corners[corner].time_ms;
  if (recordedTime === null) {
    return null;
  }
  const startMs = timeline.cornerStartMs[corner];
  if (startMs === null) {
    // Only the total is known, so show nothing until this corner is done.
    return currentMs >= timeline.cornerEndMs[corner] ? Math.max(0, recordedTime) : null;
  }
  const elapsed = Math.max(0, currentMs - startMs);
  return Math.min(elapsed, Math.max(0, recordedTime));
}
