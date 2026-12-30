import { describe, expect, it } from 'vitest';
import type {
  ExportList,
  Fight,
  FightEvent,
  FightList,
  Health,
  OwnerOptions,
  Replay,
  Scoreboard,
} from '../types/api';

import exportsJson from '../../../contracts/examples/exports.json';
import fightsJson from '../../../contracts/examples/fights.json';
import healthJson from '../../../contracts/examples/health.json';
import ownerOptionsJson from '../../../contracts/examples/owner-options.json';
import replayKnockoutJson from '../../../contracts/examples/replay-f_sample_knockout.json';
import replayNoContestJson from '../../../contracts/examples/replay-f_sample_no_contest.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import scoreboardJson from '../../../contracts/examples/scoreboard.json';

// TypeScript widens imported JSON literals (e.g. "sample" -> string, 2 -> number).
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
const checkedOwnerOptions: JsonWidened<OwnerOptions> = ownerOptionsJson;
const checkedExports: JsonWidened<ExportList> = exportsJson;

const VALID_KINDS = new Set(['official', 'experiment', 'sample']);
const VALID_STATUSES = new Set(['pending', 'running', 'grading', 'finished', 'no_contest']);
const VALID_STAGES = new Set(['preparing', 'fighting', 'grading', 'stopping']);
const VALID_LIVE_MODES = new Set(['off', 'standin', 'real']);
const VALID_NO_CONTEST_CODES = new Set([
  'login',
  'usage_limit',
  'setup_failed',
  'provider_failure',
  'connection_lost',
  'grading_failed',
  'cleanup_failed',
  'cancelled',
  'timed_out',
  'referee_restarted',
  'unsafe_output',
  'other',
]);
const VALID_WORKER_JOB_STATES = new Set(['queued', 'claimed', 'reported']);
const VALID_STANDIN_SCRIPTS = new Set([
  'good',
  'wrong',
  'crash',
  'slow',
  'login',
  'usage_limit',
  'setup_failure',
  'review',
]);
const VALID_EXPORT_STATUSES = new Set(['queued', 'uploading', 'done', 'failed']);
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
  'review',
  'ruling',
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
  expect(fight.stage === null || VALID_STAGES.has(fight.stage)).toBe(true);
  expect(
    fight.no_contest_code === null || VALID_NO_CONTEST_CODES.has(fight.no_contest_code),
  ).toBe(true);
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

describe('contracts/examples/ conform to TypeScript API types (v6)', () => {
  it('validates health.json', () => {
    expect(checkedHealth.status).toBe('ok');
    expect(checkedHealth.contract_version).toBe(6);
    expect(typeof checkedHealth.live_fights_enabled).toBe('boolean');
    expect(VALID_LIVE_MODES.has(checkedHealth.live_mode)).toBe(true);
    expect(
      checkedHealth.active_fight_id === null || typeof checkedHealth.active_fight_id === 'string',
    ).toBe(true);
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

  it('validates owner-options.json', () => {
    expect(VALID_LIVE_MODES.has(checkedOwnerOptions.live_mode)).toBe(true);
    expect(
      checkedOwnerOptions.kind === null ||
        checkedOwnerOptions.kind === 'sample' ||
        checkedOwnerOptions.kind === 'experiment',
    ).toBe(true);
    expect(checkedOwnerOptions.bugs.length).toBeGreaterThan(0);
    for (const script of checkedOwnerOptions.standin_scripts) {
      expect(VALID_STANDIN_SCRIPTS.has(script)).toBe(true);
    }
    expect(checkedOwnerOptions.limit_ms.min).toBeLessThanOrEqual(
      checkedOwnerOptions.limit_ms.default,
    );
    expect(checkedOwnerOptions.limit_ms.default).toBeLessThanOrEqual(
      checkedOwnerOptions.limit_ms.max,
    );
    expect('worker' in checkedOwnerOptions).toBe(true);
    const worker = checkedOwnerOptions.worker;
    expect(worker === null || typeof worker === 'object').toBe(true);
    if (worker !== null && worker !== undefined) {
      expect(typeof worker.connected).toBe('boolean');
      expect(worker.last_seen_at === null || typeof worker.last_seen_at === 'string').toBe(true);
      expect(worker.job === null || typeof worker.job === 'object').toBe(true);
      if (worker.job !== null && worker.job !== undefined) {
        expect(typeof worker.job.job_id).toBe('string');
        expect(typeof worker.job.fight_id).toBe('string');
        expect(VALID_WORKER_JOB_STATES.has(worker.job.state)).toBe(true);
        expect(typeof worker.job.approved_at).toBe('string');
        expect(typeof worker.job.expires_at).toBe('string');
        expect(
          worker.job.claimed_at === null || typeof worker.job.claimed_at === 'string',
        ).toBe(true);
      }
    }
  });

  it('validates exports.json', () => {
    expect(typeof checkedExports.connected).toBe('boolean');
    expect(checkedExports.exports.length).toBeGreaterThan(0);
    for (const item of checkedExports.exports) {
      expect(VALID_EXPORT_STATUSES.has(item.status)).toBe(true);
      expect(item.attempts).toBeGreaterThanOrEqual(0);
      expect(item.files_done).toBeLessThanOrEqual(item.files_total);
    }
  });
});
