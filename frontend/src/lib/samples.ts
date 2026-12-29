import type {
  ExportList,
  Fight,
  FightKind,
  FightList,
  FightStatus,
  Health,
  OwnerOptions,
  Replay,
  Scoreboard,
  ScoreboardKind,
} from '../types/api';

import exportsExample from '../../../contracts/examples/exports.json';
import fightsExample from '../../../contracts/examples/fights.json';
import healthExample from '../../../contracts/examples/health.json';
import ownerOptionsExample from '../../../contracts/examples/owner-options.json';
import replayKnockoutExample from '../../../contracts/examples/replay-f_sample_knockout.json';
import replayNoContestExample from '../../../contracts/examples/replay-f_sample_no_contest.json';
import replayPointsExample from '../../../contracts/examples/replay-f_sample_points.json';
import scoreboardExample from '../../../contracts/examples/scoreboard.json';

const SAMPLE_REPLAYS: Record<string, Replay> = {
  f_sample_points: replayPointsExample as unknown as Replay,
  f_sample_knockout: replayKnockoutExample as unknown as Replay,
  f_sample_no_contest: replayNoContestExample as unknown as Replay,
};

export function getSampleHealth(): Health {
  return healthExample as unknown as Health;
}

export function getSampleFights(params?: {
  kind?: FightKind | '';
  status?: FightStatus | '';
  limit?: number;
}): FightList {
  const base = fightsExample as unknown as FightList;
  let items = [...base.fights];
  if (params?.kind) {
    items = items.filter((fight) => fight.kind === params.kind);
  }
  if (params?.status) {
    items = items.filter((fight) => fight.status === params.status);
  }
  if (params?.limit !== undefined) {
    items = items.slice(0, params.limit);
  }
  return { fights: items };
}

export function getSampleFight(id: string): Fight | null {
  const replay = SAMPLE_REPLAYS[id];
  if (replay) {
    return replay.fight;
  }
  return null;
}

export function getSampleReplay(id: string): Replay | null {
  return SAMPLE_REPLAYS[id] ?? null;
}

export function getSampleScoreboard(kind: ScoreboardKind): Scoreboard {
  if (kind === 'sample') {
    return scoreboardExample as unknown as Scoreboard;
  }
  return {
    kind: 'official',
    scoring_version: 1,
    min_fights: 3,
    total_fights: 0,
    no_contests: 0,
    tools: [],
  };
}

export function getSampleOwnerOptions(): OwnerOptions {
  return ownerOptionsExample as unknown as OwnerOptions;
}

export function getSampleOwnerExports(): ExportList {
  return exportsExample as unknown as ExportList;
}
