import { describe, expect, it } from 'vitest';
import type {
  Fight,
  FightEvent,
  FightList,
  Health,
  Replay,
  Scoreboard,
} from '../types/api';

import fightsJson from '../../../contracts/examples/fights.json';
import healthJson from '../../../contracts/examples/health.json';
import replayKnockoutJson from '../../../contracts/examples/replay-f_sample_knockout.json';
import replayNoContestJson from '../../../contracts/examples/replay-f_sample_no_contest.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import scoreboardJson from '../../../contracts/examples/scoreboard.json';

// TypeScript widens imported JSON literals (e.g. "sample" -> string, 1 -> number).
// JsonWidened<T> widens literal primitives while preserving exact object keys,
// arrays, nullability, and nested structures at compile time under `tsc --noEmit`.
type JsonWidened<T> = T extends string
  ? string
  : T extends number
    ? number
    : T extends boolean
      ? boolean
      : T extends null
        ? null
        : T extends ReadonlyArray<infer U>
          ? Array<JsonWidened<U>>
          : T extends object
            ? { [K in keyof T]: JsonWidened<T[K]> }
            : T;

// Compile-time structural type checks of all contract examples against frontend types.
const checkedHealth: JsonWidened<Health> = healthJson;
const checkedFights: JsonWidened<FightList> = fightsJson;
const checkedReplayPoints: JsonWidened<Replay> = replayPointsJson;
const checkedReplayKnockout: JsonWidened<Replay> = replayKnockoutJson;
const checkedReplayNoContest: JsonWidened<Replay> = replayNoContestJson;
const checkedScoreboard: JsonWidened<Scoreboard> = scoreboardJson;

const VALID_KINDS = new Set(['official', 'experiment', 'sample']);
const VALID_STATUSES = new Set(['pending', 'running', 'grading', 'finished', 'no_contest']);
const VALID_BUG_TYPES = new Set(['python', 'frontend', 'data', 'config', 'other']);
const VALID_EVENT_TYPES = new Set([
  'fight_start',
  'message',
  'file_read',
  'file_edit',
  'command',
  'test_run',
  'finished',
  'timeout',
  'crash',
  'grade',
  'foul',
  'decision',
  'no_contest',
]);
const VALID_OUTCOMES = new Set(['win', 'draw', 'no_winner', 'unscored']);
const VALID_REASON_CODES = new Set([
  'only_valid_fix',
  'higher_score',
  'within_three_points',
  'no_valid_fix',
  'experiment',
]);

function assertFightEnums(fight: JsonWidened<Fight>): asserts fight is Fight {
  expect(VALID_KINDS.has(fight.kind)).toBe(true);
  expect(VALID_STATUSES.has(fight.status)).toBe(true);
  expect(VALID_BUG_TYPES.has(fight.bug.type)).toBe(true);
  expect(fight.corners.a.corner).toBe('a');
  expect(fight.corners.b.corner).toBe('b');
  if (fight.decision !== null) {
    expect(VALID_OUTCOMES.has(fight.decision.outcome)).toBe(true);
    expect(VALID_REASON_CODES.has(fight.decision.reason_code)).toBe(true);
  }
}

function assertEventEnums(event: JsonWidened<FightEvent>): asserts event is FightEvent {
  expect(VALID_EVENT_TYPES.has(event.type)).toBe(true);
  expect(event.corner === null || event.corner === 'a' || event.corner === 'b').toBe(true);
  expect(typeof event.text).toBe('string');
}

describe('contracts/examples/ conform to TypeScript API types', () => {
  it('validates health.json', () => {
    expect(checkedHealth.status).toBe('ok');
    expect(checkedHealth.contract_version).toBe(1);
    expect(typeof checkedHealth.live_fights_enabled).toBe('boolean');
  });

  it('validates fights.json', () => {
    expect(checkedFights.fights.length).toBeGreaterThan(0);
    for (const fight of checkedFights.fights) {
      assertFightEnums(fight);
      expect(fight.bug.report).toBeNull();
      expect(fight.corners.a.patch).toBeNull();
      expect(fight.corners.b.patch).toBeNull();
    }
  });

  it('validates all replay example files', () => {
    for (const replay of [checkedReplayPoints, checkedReplayKnockout, checkedReplayNoContest]) {
      assertFightEnums(replay.fight);
      expect(replay.events.length).toBeGreaterThan(0);
      for (const event of replay.events) {
        assertEventEnums(event);
      }
    }
  });

  it('validates scoreboard.json', () => {
    expect(checkedScoreboard.kind === 'official' || checkedScoreboard.kind === 'sample').toBe(true);
    expect(checkedScoreboard.scoring_version).toBe(1);
    expect(checkedScoreboard.min_fights).toBe(3);
    expect(checkedScoreboard.tools.length).toBeGreaterThan(0);
  });
});
