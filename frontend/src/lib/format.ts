import type {
  BugType,
  Corner,
  Decision,
  Fight,
  FightEvent,
  FightKind,
  FightStatus,
  FoulCode,
  InvalidReason,
  ModelSource,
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
    case 'decision':
      return 'DECISION';
    case 'no_contest':
      return 'NO CONTEST';
  }
}

export function formatFightCount(count: number): string {
  return count === 1 ? '1 fight' : `${count} fights`;
}
