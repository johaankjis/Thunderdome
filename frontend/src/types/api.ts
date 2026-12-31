export type BugType = 'python' | 'frontend' | 'data' | 'config' | 'other';
export type FightKind = 'official' | 'experiment' | 'sample';
export type FightStatus = 'pending' | 'running' | 'grading' | 'finished' | 'no_contest';
export type FightStage = 'preparing' | 'fighting' | 'grading' | 'stopping' | null;
export type LiveMode = 'off' | 'standin' | 'real';
export type CornerId = 'a' | 'b';
export type ModelSource = 'confirmed' | 'requested' | null;
export type ScoreboardKind = 'official' | 'sample';

export type NoContestCode =
  | 'login'
  | 'usage_limit'
  | 'setup_failed'
  | 'provider_failure'
  | 'connection_lost'
  | 'grading_failed'
  | 'cleanup_failed'
  | 'cancelled'
  | 'timed_out'
  | 'referee_restarted'
  | 'unsafe_output'
  | 'other'
  | null;

export type StandinScript =
  | 'good'
  | 'wrong'
  | 'crash'
  | 'slow'
  | 'login'
  | 'usage_limit'
  | 'setup_failure'
  | 'review';

export interface StandinScripts {
  a: StandinScript;
  b: StandinScript;
}

export type FoulCode =
  | 'test_deleted'
  | 'test_skipped'
  | 'test_weakened'
  | 'test_setup_changed'
  | 'blocked_access'
  | 'hardcoded_answer'
  | 'ungraded_change'
  | 'not_checked';

export type Ruling = 'foul' | 'allowed';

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
  contract_version: 7;
  live_mode: LiveMode;
  active_fight_id: string | null;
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

export interface BugRef {
  id: string;
  title: string;
  type: BugType;
}

export interface BugInput {
  title: string;
  type: BugType;
  report: string;
}

export interface FighterInput {
  tool: string;
  tool_name: string;
}

export interface FightInput {
  bug_id: string;
  kind: FightKind;
  limit_ms: number;
  a: FighterInput;
  b: FighterInput;
  standin?: StandinScripts;
}

export type WorkerJobState = 'queued' | 'claimed' | 'reported';

export interface WorkerJob {
  job_id: string;
  fight_id: string;
  state: WorkerJobState;
  approved_at: string;
  expires_at: string;
  claimed_at: string | null;
}

export interface WorkerStatus {
  connected: boolean;
  last_seen_at: string | null;
  job: WorkerJob | null;
}

/** A bug the owner can start, with the kind of fight it gives on this server. */
export interface OwnerBug extends BugRef {
  kind: FightKind;
}

export interface OwnerOptions {
  live_mode: LiveMode;
  kind: 'experiment' | 'sample' | null;
  bugs: OwnerBug[];
  a: FighterInput | null;
  b: FighterInput | null;
  standin_scripts: StandinScript[];
  limit_ms: {
    min: number;
    max: number;
    default: number;
  };
  active_fight_id: string | null;
  worker: WorkerStatus | null;
}

export type ExportStatus = 'queued' | 'uploading' | 'done' | 'failed';

export interface Export {
  fight_id: string;
  status: ExportStatus;
  approved: boolean;
  attempts: number;
  next_attempt_at: string | null;
  last_error: string | null;
  files_done: number;
  files_total: number;
  finished_at: string | null;
}

export interface ExportFiles {
  fight_id: string;
  manifest_sha256: string;
  approved: boolean;
  files: { name: string; size: number; sha256: string; text: string }[];
}

export interface ExportList {
  connected: boolean;
  /** Fights with possibly private output. Nothing is exported while this is not empty. */
  held_by: string[];
  exports: Export[];
}

export interface TestCount {
  passed: number;
  total: number;
}

export interface Foul {
  code: FoulCode;
  evidence: string;
}

/** Something code could not judge. `ruling` stays null until the owner rules. */
export interface Review extends Foul {
  ruling: Ruling | null;
  note: string | null;
}

export interface ReviewInput {
  corner: CornerId;
  review: number;
  ruling: Ruling;
  /** The exact patch that the owner looked at. The server refuses a ruling about any other. */
  patch_sha256: string;
  note?: string | null;
}

/** Private. One changed file that is not graded, with invisible characters written out. */
export interface UngradedFile {
  name: string;
  change: 'added' | 'changed' | 'deleted';
  readable: boolean;
  diff: string;
}

export interface PrivateReviewCorner {
  patch_sha256: string | null;
  problem: { code: string; message: string } | null;
  files: UngradedFile[];
  complete: boolean;
}

export interface SavedRuling {
  corner: CornerId;
  review: number;
  code: FoulCode;
  ruling: Ruling;
  note: string | null;
  patch_sha256: string;
  ruled_at: string;
}

/** Private. What the owner has to see before ruling. */
export interface PrivateReview {
  fight_id: string;
  corners: { a: PrivateReviewCorner | null; b: PrivateReviewCorner | null };
  rulings: SavedRuling[];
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

/** A withheld patch may hold something private, so only the owner can get it. */
export type PatchStatus = 'none' | 'published' | 'withheld';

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
  /** The exact patch, or null when there is none or it is withheld. */
  patch: string | null;
  patch_status: PatchStatus;
  fouls: Foul[];
  reviews: Review[];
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
  stage: FightStage;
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
  no_contest_code: NoContestCode;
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
  /** What a fighter writes is never published. */
  data: Record<never, never>;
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
    /** Files of the original project. Names that the fighter chose are only counted. */
    paths: string[];
    other_files: number;
  };
}

export interface CommandEvent extends EventBase {
  type: 'command';
  data: {
    /** Known program names, or "other". Arguments are never published. */
    programs: string[];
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

export interface ReviewEvent extends EventBase {
  type: 'review';
  data: Foul;
}

export interface RulingEvent extends EventBase {
  type: 'ruling';
  data: Foul & {
    ruling: Ruling;
    note: string | null;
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
  | ReviewEvent
  | RulingEvent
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
