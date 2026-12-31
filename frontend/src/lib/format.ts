import type {
  BugType,
  Corner,
  Decision,
  ExportStatus,
  Fight,
  FightEvent,
  FightKind,
  FightStage,
  FightStatus,
  FoulCode,
  InvalidReason,
  ModelSource,
  NoContestCode,
  Review,
  StandinScript,
  WorkerJob,
} from '../types/api';

export function formatDurationMs(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms) || ms < 0) {
    return 'Not recorded';
  }
  const totalTenths = Math.round(ms / 100);
  const tenths = totalTenths % 10;
  const totalSeconds = Math.floor(totalTenths / 10);
  const seconds = totalSeconds % 60;
  const minutes = Math.floor(totalSeconds / 60);
  return `${minutes}:${String(seconds).padStart(2, '0')}.${tenths}`;
}

export function formatClockMs(ms: number): string {
  const safe = Math.max(0, Number.isFinite(ms) ? ms : 0);
  const totalTenths = Math.round(safe / 100);
  const tenths = totalTenths % 10;
  const totalSeconds = Math.floor(totalTenths / 10);
  const seconds = totalSeconds % 60;
  const minutes = Math.floor(totalSeconds / 60);
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}.${tenths}`;
}

export function formatLimitMs(ms: number): string {
  const safe = Math.max(0, Number.isFinite(ms) ? ms : 0);
  const totalSeconds = Math.round(safe / 1000);
  const seconds = totalSeconds % 60;
  const minutes = Math.floor(totalSeconds / 60);
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

export function formatScore(value: number | null): string {
  if (value === null || !Number.isFinite(value)) {
    return 'None';
  }
  return value.toFixed(1);
}

export function formatPercent(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

export function formatUtcDate(iso: string | null): string {
  if (!iso) {
    return 'Not recorded';
  }
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  return parsed.toISOString().replace('T', ' ').replace(/\.\d+Z$/, ' UTC').replace('Z', ' UTC');
}

export function formatFightDate(fight: Pick<Fight, 'started_at' | 'created_at'>): string {
  if (fight.started_at !== null) {
    return formatUtcDate(fight.started_at);
  }
  return `Created ${formatUtcDate(fight.created_at)}`;
}

export function bugTypeLabel(type: BugType): string {
  switch (type) {
    case 'python':
      return 'Python';
    case 'frontend':
      return 'Frontend';
    case 'data':
      return 'Data';
    case 'config':
      return 'Config';
    case 'other':
      return 'Other';
  }
}

export function fightKindLabel(kind: FightKind): string {
  switch (kind) {
    case 'official':
      return 'Official';
    case 'experiment':
      return 'Setup test';
    case 'sample':
      return 'Sample data';
  }
}

export function fightStatusBadge(status: FightStatus): { label: string; isLive: boolean } {
  switch (status) {
    case 'running':
      return { label: 'LIVE', isLive: true };
    case 'pending':
      return { label: 'PENDING', isLive: false };
    case 'grading':
      return { label: 'GRADING', isLive: false };
    case 'finished':
      return { label: 'REPLAY', isLive: false };
    case 'no_contest':
      return { label: 'REPLAY', isLive: false };
  }
}

/** The points that still need a ruling. A fix that fails anyway needs none. */
export function openReviews(corner: Corner): { review: Review; index: number }[] {
  return corner.grade?.valid
    ? corner.reviews
        .map((review, index) => ({ review, index }))
        .filter(({ review }) => review.ruling === null)
    : [];
}

/**
 * The words for one point of a manual review.
 * A fix that failed grading needs no ruling, so it must not read as if one is missing.
 */
export function reviewRulingLabel(
  review: Review,
  grade: Corner['grade'],
  waiting: boolean,
): string {
  if (review.ruling === 'foul') {
    return 'RULED A FOUL';
  }
  if (review.ruling === 'allowed') {
    return 'ALLOWED';
  }
  if (grade !== null && !grade.valid) {
    return 'No ruling needed: this fix failed grading.';
  }
  return waiting ? 'WAITING FOR A RULING' : 'NOT RULED ON';
}

export function isWaitingForReview(fight: Fight): boolean {
  return (
    fight.status === 'grading' &&
    fight.stage === null &&
    (openReviews(fight.corners.a).length > 0 || openReviews(fight.corners.b).length > 0)
  );
}

export function fightStageInfo(
  stage: FightStage,
  status: FightStatus,
): { code: Exclude<FightStage, null>; label: string; description: string } | null {
  if (status === 'finished' || status === 'no_contest') {
    return null;
  }

  const effective: Exclude<FightStage, null> | null =
    stage !== null
      ? stage
      : status === 'running'
        ? 'fighting'
        : status === 'grading'
          ? 'grading'
          : null;

  if (effective === null) {
    return null;
  }

  switch (effective) {
    case 'preparing':
      return {
        code: 'preparing',
        label: 'Preparing',
        description: 'Restoring the fighters, the bell has not rung',
      };
    case 'fighting':
      return {
        code: 'fighting',
        label: 'Fighting',
        description: 'The bell has rung. Both coding tools are working on the bug.',
      };
    case 'grading':
      return {
        code: 'grading',
        label: 'Grading',
        description: 'Collecting fixes, running tests, and cleaning up both fighters.',
      };
    case 'stopping':
      return {
        code: 'stopping',
        label: 'Stopping',
        description: 'Cancel requested. Cleaning up both fighters before the fight ends.',
      };
  }
}

export function noContestCodeLabel(code: Exclude<NoContestCode, null>): string {
  switch (code) {
    case 'login':
      return 'Login problem';
    case 'usage_limit':
      return 'Usage limit';
    case 'provider_failure':
      return 'Provider failure';
    case 'setup_failed':
      return 'Setup failed';
    case 'connection_lost':
      return 'Connection lost';
    case 'grading_failed':
      return 'Grading failed';
    case 'cleanup_failed':
      return 'Cleanup failed';
    case 'unsafe_output':
      return 'Unsafe output';
    case 'cancelled':
      return 'Cancelled';
    case 'timed_out':
      return 'Controller timed out';
    case 'referee_restarted':
      return 'Referee restarted';
    case 'other':
      return 'Other';
  }
}

export function noContestCodeExplanation(code: NoContestCode): string | null {
  if (code === null) {
    return null;
  }
  switch (code) {
    case 'login':
      return 'A tool login was rejected or expired.';
    case 'usage_limit':
      return 'A tool reached its plan usage limit.';
    case 'provider_failure':
      return 'A tool or its provider failed without giving an answer.';
    case 'setup_failed':
      return 'Preparing the fighters failed, or another fight was already running.';
    case 'connection_lost':
      return 'The connection to a fighter was lost, so its time is unknown.';
    case 'grading_failed':
      return 'A fix could not be collected, or grading did not finish.';
    case 'cleanup_failed':
      return 'The fighters may not be clean and should be checked by hand.';
    case 'unsafe_output':
      return 'Token-like text appeared in the output, so the run was stopped.';
    case 'cancelled':
      return 'The owner stopped the fight before it finished.';
    case 'timed_out':
      return 'The fight controller took far too long and was stopped.';
    case 'referee_restarted':
      return 'The server restarted while the fight was running.';
    case 'other':
      return 'The fight stopped without a scored result.';
  }
}

export function standinScriptLabel(script: StandinScript): string {
  switch (script) {
    case 'good':
      return 'good (working fix)';
    case 'wrong':
      return 'wrong (fails hidden tests)';
    case 'crash':
      return 'crash (exits with error)';
    case 'slow':
      return 'slow (runs slowly)';
    case 'login':
      return 'login (simulates login error)';
    case 'usage_limit':
      return 'usage_limit (simulates usage limit)';
    case 'setup_failure':
      return 'setup_failure (simulates setup failure)';
    case 'review':
      return 'review (working fix that needs a manual review)';
  }
}

export function exportStatusLabel(status: ExportStatus): string {
  switch (status) {
    case 'queued':
      return 'Queued';
    case 'uploading':
      return 'Uploading';
    case 'done':
      return 'Done';
    case 'failed':
      return 'Failed';
  }
}

export function workerJobStateLabel(job: WorkerJob): string {
  switch (job.state) {
    case 'queued':
      return `Waiting for pickup (approval expires ${formatUtcDate(job.expires_at)})`;
    case 'claimed':
      return job.claimed_at ? `Picked up (${formatUtcDate(job.claimed_at)})` : 'Picked up';
    case 'reported':
      return 'Results received';
  }
}

export function formatOwnerError(status: number, code: string, fallbackMessage: string): string {
  if (status === 401 || code === 'unauthorized') {
    return 'Owner token was rejected. Enter a valid owner token to continue.';
  }
  if (status === 503 || code === 'owner_access_disabled') {
    return 'Owner access is turned off on this server. Set TD_OWNER_TOKEN (at least 32 characters) on the server to enable it.';
  }
  switch (code) {
    case 'fight_in_progress':
      return 'Another fight is already running on this server. Wait for it to finish or cancel it before starting a new one.';
    case 'wrong_mode':
      return 'These fight settings do not match the server mode. Check the fight kind, tools, bug, and time limit.';
    case 'live_fights_disabled':
      return 'Live fights are turned off on this server.';
    case 'not_active':
      return 'That fight is no longer active.';
    case 'not_waiting':
    case 'already_ruled':
      return 'That point has already been ruled on. Reload the fight.';
    case 'patch_changed':
    case 'patch_unavailable':
      return fallbackMessage;
    case 'not_pending':
      return 'That fight has already started or ended.';
    case 'export_done':
      return 'That export already finished.';
    case 'network_error':
      return 'Could not reach the Thunderdome API. Check that the server is running and try again.';
    default:
      return fallbackMessage;
  }
}

export function modelSourceLabel(source: ModelSource): string {
  switch (source) {
    case 'confirmed':
      return 'Confirmed by provider';
    case 'requested':
      return 'Requested only';
    case null:
      return 'Not reported';
  }
}

export function invalidReasonText(reason: InvalidReason): string {
  switch (reason) {
    case 'patch_does_not_apply':
      return 'Patch did not apply cleanly to the starting code';
    case 'visible_tests_failed':
      return 'Visible tests failed';
    case 'hidden_tests_failed':
      return 'Hidden tests failed';
    case 'no_source_change':
      return 'No source code lines were changed';
    case 'no_test_report':
      return 'Grading did not return a valid test report';
    case 'foul':
      return 'Disqualified for a foul';
  }
}

export function foulCodeText(code: FoulCode): string {
  switch (code) {
    case 'test_deleted':
      return 'Test deleted';
    case 'test_skipped':
      return 'Test skipped';
    case 'test_weakened':
      return 'Test weakened';
    case 'test_setup_changed':
      return 'Test setup changed';
    case 'blocked_access':
      return 'Blocked network or control access';
    case 'hardcoded_answer':
      return 'Hardcoded test answer';
    case 'ungraded_change':
      return 'Changed files that are not graded';
    case 'not_checked':
      return 'Automatic check did not finish';
  }
}

export function decisionHeadline(fight: Fight): string {
  if (fight.status === 'no_contest') {
    return 'No contest';
  }
  if (fight.kind === 'experiment') {
    return 'Setup test, not scored';
  }
  const decision = fight.decision;
  if (!decision) {
    if (isWaitingForReview(fight)) {
      return 'Waiting for manual review';
    }
    switch (fight.status) {
      case 'pending':
        return 'Waiting for the opening bell';
      case 'running':
        return 'Fight in progress';
      case 'grading':
        return 'Judges grading fixes';
      case 'finished':
        return 'Finished';
    }
  }
  return formatDecisionOutcome(decision, fight.corners.a, fight.corners.b);
}

export function formatDecisionOutcome(
  decision: Decision,
  cornerA: Corner,
  cornerB: Corner,
): string {
  switch (decision.outcome) {
    case 'win': {
      const winnerName =
        decision.winner === 'a'
          ? `Corner A (${cornerA.tool_name})`
          : decision.winner === 'b'
            ? `Corner B (${cornerB.tool_name})`
            : 'Winner';
      if (decision.reason_code === 'only_valid_fix') {
        return `${winnerName} wins by only valid fix`;
      }
      if (decision.reason_code === 'higher_score') {
        return `${winnerName} wins on points`;
      }
      return `${winnerName} wins`;
    }
    case 'draw':
      return 'Draw (within 3 points)';
    case 'no_winner':
      return 'No winner (no valid fix)';
    case 'unscored':
      return 'Setup test, not scored';
  }
}

export function eventTypeLabel(type: FightEvent['type']): string {
  switch (type) {
    case 'fight_start':
      return 'BELL';
    case 'message':
      return 'MSG';
    case 'file_read':
      return 'READ';
    case 'file_edit':
      return 'EDIT';
    case 'command':
      return 'CMD';
    case 'test_run':
      return 'TESTS';
    case 'finished':
      return 'DONE';
    case 'timeout':
      return 'TIME';
    case 'crash':
      return 'CRASH';
    case 'grade':
      return 'GRADE';
    case 'foul':
      return 'FOUL';
    case 'review':
      return 'REVIEW';
    case 'ruling':
      return 'RULING';
    case 'decision':
      return 'DECISION';
    case 'no_contest':
      return 'NO CONTEST';
  }
}

export function formatFightCount(count: number): string {
  return count === 1 ? '1 fight' : `${count} fights`;
}
