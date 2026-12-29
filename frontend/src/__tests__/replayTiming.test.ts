import { describe, expect, it } from 'vitest';
import replayKnockoutJson from '../../../contracts/examples/replay-f_sample_knockout.json';
import replayNoContestJson from '../../../contracts/examples/replay-f_sample_no_contest.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import {
  ESTIMATED_TIME_NOTICE,
  PARTLY_ESTIMATED_TIME_NOTICE,
  advanceClock,
  buildReplayTimeline,
  clampReplayTime,
  getCornerClockMs,
  getFightClockMs,
  getVisibleEvents,
  isDecisionRevealed,
} from '../lib/replayTiming';
import { formatClockMs, formatDurationMs } from '../lib/format';
import type { Fight, FightEvent, Replay } from '../types/api';

const replayPoints = replayPointsJson as unknown as Replay;
const replayKnockout = replayKnockoutJson as unknown as Replay;
const replayNoContest = replayNoContestJson as unknown as Replay;

function makeBaseFight(overrides: Partial<Fight> = {}): Fight {
  return {
    ...replayPoints.fight,
    corners: {
      a: { ...replayPoints.fight.corners.a },
      b: { ...replayPoints.fight.corners.b },
    },
    ...overrides,
  };
}

describe('replayTiming', () => {
  it('handles mixed timed and null-time corners (replay-f_sample_points)', () => {
    const timeline = buildReplayTimeline(replayPoints.fight, replayPoints.events);

    expect(timeline.cornerTimeNotice.a).toBeNull();
    expect(timeline.cornerTimeNotice.b).toBe(ESTIMATED_TIME_NOTICE);
    expect(timeline.actionEndMs).toBe(200000);
    expect(timeline.decisionAtMs).toBeGreaterThan(timeline.actionEndMs);

    // Corner B has 4 null-time events before finished at 200000 -> spaced evenly at 40s, 80s, 120s, 160s.
    const cornerB = timeline.scheduled.filter(
      (item) => item.event.corner === 'b' && item.phase === 'fight',
    );
    expect(cornerB.map((item) => item.displayMs)).toEqual([
      40000, 80000, 120000, 160000, 200000,
    ]);
    expect(cornerB.slice(0, 4).every((item) => item.estimated)).toBe(true);
    expect(cornerB[4]?.estimated).toBe(false);

    // Corner A keeps exact recorded timestamps.
    const cornerA = timeline.scheduled.filter(
      (item) => item.event.corner === 'a' && item.phase === 'fight',
    );
    expect(cornerA.map((item) => item.displayMs)).toEqual([
      4000, 21000, 70000, 112000, 120000,
    ]);
    expect(cornerA.every((item) => !item.estimated)).toBe(true);
  });

  it('does not mark corners as estimated when only post-fight grade events have null t_ms', () => {
    const timeline = buildReplayTimeline(replayKnockout.fight, replayKnockout.events);

    expect(timeline.cornerTimeNotice.a).toBeNull();
    expect(timeline.cornerTimeNotice.b).toBeNull();
    expect(timeline.actionEndMs).toBe(140000);
    expect(timeline.decisionAtMs).toBeGreaterThan(140000);
  });

  it('handles all-null events for a corner up to corner time_ms and when time_ms is null', () => {
    const fight = makeBaseFight({
      limit_ms: 90000,
      corners: {
        a: { ...replayPoints.fight.corners.a, time_ms: 60000 },
        b: { ...replayPoints.fight.corners.b, time_ms: null },
      },
    });
    const events: FightEvent[] = [
      {
        id: 1,
        fight_id: fight.id,
        corner: null,
        t_ms: 0,
        type: 'fight_start',
        text: 'Bell rings',
        data: { limit_ms: 90000 },
      },
      {
        id: 2,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'message',
        text: 'A step 1',
        data: { message: 'A step 1' },
      },
      {
        id: 3,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'file_edit',
        text: 'A step 2',
        data: { paths: ['app.py'] },
      },
      {
        id: 4,
        fight_id: fight.id,
        corner: 'b',
        t_ms: null,
        type: 'message',
        text: 'B step 1',
        data: { message: 'B step 1' },
      },
      {
        id: 5,
        fight_id: fight.id,
        corner: 'b',
        t_ms: null,
        type: 'file_edit',
        text: 'B step 2',
        data: { paths: ['app.py'] },
      },
    ];

    const timeline = buildReplayTimeline(fight, events);
    expect(timeline.cornerTimeNotice.a).toBe(ESTIMATED_TIME_NOTICE);
    expect(timeline.cornerTimeNotice.b).toBe(ESTIMATED_TIME_NOTICE);

    const aTimes = timeline.scheduled
      .filter((s) => s.event.corner === 'a')
      .map((s) => s.displayMs);
    const bTimes = timeline.scheduled
      .filter((s) => s.event.corner === 'b')
      .map((s) => s.displayMs);

    // Corner A spaced evenly inside 0..60000 -> 20000, 40000
    expect(aTimes).toEqual([20000, 40000]);
    // Corner B has null time_ms so falls back to other corner's time_ms (60000) -> 20000, 40000
    expect(bTimes).toEqual([20000, 40000]);
    // Corner B has null time_ms, so getCornerClockMs must return null rather than an invented time.
    // Nor does A get a running clock, because nothing says when it started. Only its total is known.
    expect(timeline.cornerStartMs.a).toBeNull();
    expect(getCornerClockMs(timeline, fight, 'a', 30000)).toBeNull();
    expect(getCornerClockMs(timeline, fight, 'a', 60000)).toBe(60000);
    expect(getCornerClockMs(timeline, fight, 'b', 30000)).toBeNull();
  });

  it('returns null fight clock when no corner or step times were recorded', () => {
    const fight = makeBaseFight({
      limit_ms: 90000,
      corners: {
        a: { ...replayPoints.fight.corners.a, time_ms: null },
        b: { ...replayPoints.fight.corners.b, time_ms: null },
      },
    });
    const events: FightEvent[] = [
      {
        id: 1,
        fight_id: fight.id,
        corner: null,
        t_ms: 0,
        type: 'fight_start',
        text: 'Bell rings',
        data: { limit_ms: 90000 },
      },
      {
        id: 2,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'message',
        text: 'Working',
        data: { message: 'Working' },
      },
    ];

    const timeline = buildReplayTimeline(fight, events);
    expect(timeline.hasAnyRecordedTime).toBe(false);
    expect(getFightClockMs(timeline, 15000)).toBeNull();
    expect(getCornerClockMs(timeline, fight, 'a', 15000)).toBeNull();
    expect(getCornerClockMs(timeline, fight, 'b', 15000)).toBeNull();
  });

  it('interpolates mixed null events between known anchors within one corner', () => {
    const fight = makeBaseFight({
      corners: {
        a: { ...replayPoints.fight.corners.a, time_ms: 100000 },
        b: { ...replayPoints.fight.corners.b, time_ms: 100000 },
      },
    });
    const events: FightEvent[] = [
      {
        id: 1,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'message',
        text: 'Early null',
        data: { message: 'Early null' },
      },
      {
        id: 2,
        fight_id: fight.id,
        corner: 'a',
        t_ms: 20000,
        type: 'file_read',
        text: 'Read at 20s',
        data: { action: 'read', path: 'x.py' },
      },
      {
        id: 3,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'file_edit',
        text: 'Middle null 1',
        data: { paths: ['x.py'] },
      },
      {
        id: 4,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'command',
        text: 'Middle null 2',
        data: { command: 'pytest', exit_code: 0 },
      },
      {
        id: 5,
        fight_id: fight.id,
        corner: 'a',
        t_ms: 80000,
        type: 'test_run',
        text: 'Tests at 80s',
        data: { passed: 5, failed: 0 },
      },
      {
        id: 6,
        fight_id: fight.id,
        corner: 'a',
        t_ms: null,
        type: 'finished',
        text: 'Finished',
        data: { time_ms: 100000, exit_code: 0 },
      },
    ];

    const timeline = buildReplayTimeline(fight, events);
    expect(timeline.cornerTimeNotice.a).toBe(PARTLY_ESTIMATED_TIME_NOTICE);
    expect(timeline.cornerTimeNotice.b).toBeNull();
    expect(timeline.scheduled.map((s) => s.displayMs)).toEqual([
      10000, 20000, 40000, 60000, 80000, 100000,
    ]);
  });

  it('counts a delayed-start corner clock from its own start and reaches final time at finish', () => {
    const fight = makeBaseFight({
      limit_ms: 60000,
      corners: {
        a: { ...replayPoints.fight.corners.a, time_ms: 2000 },
        b: { ...replayPoints.fight.corners.b, time_ms: 3000 },
      },
    });
    const events: FightEvent[] = [
      {
        id: 1,
        fight_id: fight.id,
        corner: null,
        t_ms: 0,
        type: 'fight_start',
        text: 'Bell rings',
        data: { limit_ms: 60000 },
      },
      {
        id: 2,
        fight_id: fight.id,
        corner: 'a',
        t_ms: 2000,
        type: 'finished',
        text: 'Corner A finished',
        data: { time_ms: 2000, exit_code: 0 },
      },
      {
        id: 3,
        fight_id: fight.id,
        corner: 'b',
        t_ms: 2500,
        type: 'message',
        text: 'Corner B started late',
        data: { message: 'Corner B started late' },
      },
      {
        id: 4,
        fight_id: fight.id,
        corner: 'b',
        t_ms: 4500,
        type: 'finished',
        text: 'Corner B finished',
        data: { time_ms: 3000, exit_code: 0 },
      },
    ];

    const timeline = buildReplayTimeline(fight, events);
    expect(timeline.cornerStartMs.a).toBe(0);
    expect(timeline.cornerStartMs.b).toBe(1500);

    // Before Corner B starts (1,500 ms delay), its clock stays at 00:00.0.
    expect(getCornerClockMs(timeline, fight, 'b', 0)).toBe(0);
    expect(getCornerClockMs(timeline, fight, 'b', 1000)).toBe(0);
    expect(getCornerClockMs(timeline, fight, 'b', 1500)).toBe(0);

    // At 3,500 ms: 3,500 - 1,500 = 2,000 ms -> 00:02.0.
    const at3500 = getCornerClockMs(timeline, fight, 'b', 3500);
    expect(at3500).toBe(2000);
    expect(formatClockMs(at3500!)).toBe('00:02.0');

    // At 4,500 ms (finish event): 4,500 - 1,500 = 3,000 ms -> 00:03.0.
    const at4500 = getCornerClockMs(timeline, fight, 'b', 4500);
    expect(at4500).toBe(3000);
    expect(formatClockMs(at4500!)).toBe('00:03.0');

    // After finish, stays capped at 3,000 ms.
    expect(getCornerClockMs(timeline, fight, 'b', 8000)).toBe(3000);
  });

  it('handles one-corner no_contest replay cleanly', () => {
    const timeline = buildReplayTimeline(replayNoContest.fight, replayNoContest.events);

    expect(timeline.cornerTimeNotice.a).toBeNull();
    expect(timeline.cornerTimeNotice.b).toBeNull();
    expect(timeline.actionEndMs).toBe(2100);
    expect(timeline.decisionAtMs).toBeGreaterThan(2100);
    expect(isDecisionRevealed(timeline, 2100)).toBe(false);
    expect(isDecisionRevealed(timeline, timeline.decisionAtMs)).toBe(true);
  });

  it('hides decision before decisionAtMs and reveals it at decisionAtMs', () => {
    const timeline = buildReplayTimeline(replayPoints.fight, replayPoints.events);

    expect(isDecisionRevealed(timeline, 0)).toBe(false);
    expect(isDecisionRevealed(timeline, timeline.actionEndMs)).toBe(false);
    expect(isDecisionRevealed(timeline, timeline.decisionAtMs - 1)).toBe(false);
    expect(isDecisionRevealed(timeline, timeline.decisionAtMs)).toBe(true);

    const beforeDecision = getVisibleEvents(timeline, timeline.decisionAtMs - 1);
    expect(beforeDecision.some((item) => item.event.type === 'decision')).toBe(false);

    const atDecision = getVisibleEvents(timeline, timeline.decisionAtMs);
    expect(atDecision.some((item) => item.event.type === 'decision')).toBe(true);
  });

  it('advances clock accurately at 1x, 4x, and 16x and freezes corner clocks when finished', () => {
    const timeline = buildReplayTimeline(replayPoints.fight, replayPoints.events);

    expect(advanceClock(0, 1000, 1, 50000)).toEqual({ nextMs: 1000, reachedEnd: false });
    expect(advanceClock(0, 1000, 4, 50000)).toEqual({ nextMs: 4000, reachedEnd: false });
    expect(advanceClock(0, 1000, 16, 50000)).toEqual({ nextMs: 16000, reachedEnd: false });
    expect(advanceClock(45000, 1000, 16, 50000)).toEqual({ nextMs: 50000, reachedEnd: true });
    expect(clampReplayTime(-50, 50000)).toBe(0);
    expect(clampReplayTime(999999, 50000)).toBe(50000);

    // Corner A finished at 120000 while Corner B ran to 200000.
    expect(getCornerClockMs(timeline, replayPoints.fight, 'a', 150000)).toBe(120000);
    expect(getCornerClockMs(timeline, replayPoints.fight, 'b', 150000)).toBe(150000);
    // Fight clock caps at actionEndMs during grading/decision phase.
    expect(getFightClockMs(timeline, timeline.decisionAtMs)).toBe(200000);
  });
});

describe('clock formatting', () => {
  it('shows the same tenth on the clock and in the result', () => {
    expect(formatClockMs(18481)).toBe('00:18.5');
    expect(formatDurationMs(18481)).toBe('0:18.5');
    expect(formatClockMs(59960)).toBe('01:00.0');
  });
});
