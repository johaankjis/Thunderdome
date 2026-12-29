export type BugType = 'python' | 'frontend' | 'data' | 'config' | 'other';
export type FightKind = 'official' | 'experiment' | 'sample';
export type FightStatus = 'pending' | 'running' | 'grading' | 'finished' | 'no_contest';
export type CornerId = 'a' | 'b';
export type ModelSource = 'confirmed' | 'requested' | null;
export type ScoreboardKind = 'official' | 'sample';

export type FoulCode =
  | 'test_deleted'
  | 'test_skipped'
  | 'test_weakened'
  | 'test_setup_changed'
  | 'blocked_access';

export type InvalidReason =
  | 'patch_does_not_apply'
  | 'visible_tests_failed'
  | 'hidden_tests_failed'
  | 'no_source_change'
  | 'no_test_report'
  | 'foul';

export type DecisionOutcome = 'win' | 'draw' | 'no_winner' | 'unscored';
export type DecisionReasonCode =
  | 'only_valid_fix'
  | 'higher_score'
  | 'within_three_points'
  | 'no_valid_fix'
  | 'experiment';

export interface Health {
  status: 'ok';
  live_fights_enabled: boolean;
  contract_version: 1;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
  };
}

export interface Bug {
  id: string;
  title: string;
  type: BugType;
  report: string | null;
}

export interface TestCount {
  passed: number;
  total: number;
}

export interface Foul {
  code: FoulCode;
  evidence: string;
}

export interface Grade {
  valid: boolean;
  applied: boolean;
  visible: TestCount;
  hidden: TestCount;
  invalid_reasons: InvalidReason[];
}

export interface Score {
  speed: number;
  size: number;
  total: number;
}

export interface Corner {
  corner: CornerId;
  tool: string;
  tool_name: string;
  version: string | null;
  model: string | null;
  model_source: ModelSource;
  time_ms: number | null;
  timed_out: boolean | null;
  exit_code: number | null;
  lines_added: number | null;
  lines_removed: number | null;
  lines_changed: number | null;
  patch: string | null;
  fouls: Foul[];
  grade: Grade | null;
  score: Score | null;
}

export interface Decision {
  outcome: DecisionOutcome;
  winner: CornerId | null;
  reason_code: DecisionReasonCode;
  reason: string;
}

export interface Fight {
  id: string;
  kind: FightKind;
  status: FightStatus;
  bug: Bug;
  limit_ms: number;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  scoring_version: number | null;
  corners: {
    a: Corner;
    b: Corner;
  };
  decision: Decision | null;
  no_contest_reason: string | null;
}

export interface FightList {
  fights: Fight[];
}

interface EventBase {
  id: number;
  fight_id: string;
  corner: CornerId | null;
  t_ms: number | null;
  text: string;
}

export interface FightStartEvent extends EventBase {
  type: 'fight_start';
  data: {
    limit_ms: number;
  };
}

export interface MessageEvent extends EventBase {
  type: 'message';
  data: {
    message: string;
  };
}

export interface FileReadEvent extends EventBase {
  type: 'file_read';
  data: {
    action: 'read' | 'search';
    path: string | null;
  };
}

export interface FileEditEvent extends EventBase {
  type: 'file_edit';
  data: {
    paths: string[];
  };
}

export interface CommandEvent extends EventBase {
  type: 'command';
  data: {
    command: string;
    exit_code: number | null;
  };
}

export interface TestRunEvent extends EventBase {
  type: 'test_run';
  data: {
    passed: number;
    failed: number;
  };
}

export interface FinishedEvent extends EventBase {
  type: 'finished';
  data: {
    time_ms: number;
    exit_code: number | null;
  };
}

export interface TimeoutEvent extends EventBase {
  type: 'timeout';
  data: {
    time_ms: number;
    exit_code: number | null;
  };
}

export interface CrashEvent extends EventBase {
  type: 'crash';
  data: {
    time_ms: number;
    exit_code: number | null;
  };
}

export interface GradeEvent extends EventBase {
  type: 'grade';
  data: {
    valid: boolean;
    visible: TestCount;
    hidden: TestCount;
    invalid_reasons: InvalidReason[];
  };
}

export interface FoulEvent extends EventBase {
  type: 'foul';
  data: {
    code: FoulCode;
    evidence: string;
  };
}

export interface DecisionEvent extends EventBase {
  type: 'decision';
  data: {
    outcome: DecisionOutcome;
    winner: CornerId | null;
    reason: string;
  };
}

export interface NoContestEvent extends EventBase {
  type: 'no_contest';
  data: {
    reason: string;
  };
}

export type FightEvent =
  | FightStartEvent
  | MessageEvent
  | FileReadEvent
  | FileEditEvent
  | CommandEvent
  | TestRunEvent
  | FinishedEvent
  | TimeoutEvent
  | CrashEvent
  | GradeEvent
  | FoulEvent
  | DecisionEvent
  | NoContestEvent;

export interface EventList {
  events: FightEvent[];
}

export interface Replay {
  fight: Fight;
  events: FightEvent[];
}

export interface ScoreboardRecord {
  fights: number;
  wins: number;
  losses: number;
  draws: number;
  valid_fixes: number;
  enough: boolean;
  win_rate: number | null;
  valid_fix_rate: number | null;
  median_valid_time_ms: number | null;
}

export interface VersionRecord {
  version: string | null;
  model: string | null;
  record: ScoreboardRecord;
}

export interface ToolRecord {
  tool: string;
  tool_name: string;
  overall: ScoreboardRecord;
  by_type: Partial<Record<BugType, ScoreboardRecord>>;
  versions: VersionRecord[];
}

export interface Scoreboard {
  kind: ScoreboardKind;
  scoring_version: 1;
  min_fights: 3;
  total_fights: number;
  no_contests: number;
  tools: ToolRecord[];
}

export const BUG_TYPES: readonly BugType[] = [
  'python',
  'frontend',
  'data',
  'config',
  'other',
];

export const FIGHT_KINDS: readonly FightKind[] = [
  'official',
  'experiment',
  'sample',
];
