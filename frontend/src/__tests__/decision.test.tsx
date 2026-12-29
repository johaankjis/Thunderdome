import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import replayKnockoutJson from '../../../contracts/examples/replay-f_sample_knockout.json';
import replayNoContestJson from '../../../contracts/examples/replay-f_sample_no_contest.json';
import replayPointsJson from '../../../contracts/examples/replay-f_sample_points.json';
import { DecisionPanel } from '../components/DecisionPanel';
import { noContestCodeExplanation, noContestCodeLabel } from '../lib/format';
import type { Corner, Fight, NoContestCode, Replay } from '../types/api';

const pointsFight = (replayPointsJson as unknown as Replay).fight;
const knockoutFight = (replayKnockoutJson as unknown as Replay).fight;
const noContestFight = (replayNoContestJson as unknown as Replay).fight;

function makeAllNullCorner(corner: 'a' | 'b'): Corner {
  return {
    corner,
    tool: `tool-${corner}`,
    tool_name: corner === 'a' ? 'Tool Alpha' : 'Tool Beta',
    version: null,
    model: null,
    model_source: null,
    time_ms: null,
    timed_out: null,
    exit_code: null,
    lines_added: null,
    lines_removed: null,
    lines_changed: null,
    patch: null,
    patch_status: 'none',
    fouls: [],
    reviews: [],
    grade: null,
    score: null,
  };
}

describe('DecisionPanel outcomes and honesty rules', () => {
  it('hides the winner before the decision moment in replay mode and offers Skip to the decision', async () => {
    const onSkip = vi.fn();
    render(
      <DecisionPanel
        fight={pointsFight}
        mode="replay"
        decisionRevealed={false}
        onSkipToDecision={onSkip}
      />,
    );

    expect(screen.queryByText(/wins on points/i)).not.toBeInTheDocument();
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();
    expect(screen.queryByText('90.0 / 100.0')).not.toBeInTheDocument();

    const skipButton = screen.getByRole('button', { name: 'Skip to the decision' });
    await userEvent.click(skipButton);
    expect(onSkip).toHaveBeenCalledTimes(1);
  });

  it('renders win by points with speed, size, and total points breakdown', () => {
    render(<DecisionPanel fight={pointsFight} mode="replay" decisionRevealed={true} />);

    expect(
      screen.getByRole('heading', { name: 'Corner A (Sample Tool A) wins on points' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Both fixes work. A scored 90.0 and B scored 80.0.')).toBeInTheDocument();
    expect(screen.getByText('WINNER')).toBeInTheDocument();
    expect(screen.getAllByText('50.0 / 50.0')).toHaveLength(2);
    expect(screen.getByText('40.0 / 50.0')).toBeInTheDocument();
    expect(screen.getByText('90.0 / 100.0')).toBeInTheDocument();
    expect(screen.getByText('30.0 / 50.0')).toBeInTheDocument();
    expect(screen.getByText('80.0 / 100.0')).toBeInTheDocument();
  });

  it('renders win by only valid fix with invalid reason in plain words', () => {
    render(<DecisionPanel fight={knockoutFight} mode="replay" decisionRevealed={true} />);

    expect(
      screen.getByRole('heading', { name: 'Corner B (Sample Tool B) wins by only valid fix' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Hidden tests failed')).toBeInTheDocument();
    expect(screen.getByText('1 / 5 passed')).toBeInTheDocument();
    expect(screen.getAllByText('Not scored on points because only one fix passed.')).toHaveLength(2);
  });

  it('renders draw (within 3 points)', () => {
    const drawFight: Fight = {
      ...pointsFight,
      kind: 'official',
      corners: {
        a: { ...pointsFight.corners.a, score: { speed: 50, size: 42, total: 92 } },
        b: { ...pointsFight.corners.b, score: { speed: 45, size: 45, total: 90 } },
      },
      decision: {
        outcome: 'draw',
        winner: null,
        reason_code: 'within_three_points',
        reason: 'Both fixes work within 3 points. A scored 92.0 and B scored 90.0.',
      },
    };

    render(<DecisionPanel fight={drawFight} mode="replay" decisionRevealed={true} />);

    expect(screen.getByRole('heading', { name: 'Draw (within 3 points)' })).toBeInTheDocument();
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();
    expect(screen.getByText('92.0 / 100.0')).toBeInTheDocument();
    expect(screen.getByText('90.0 / 100.0')).toBeInTheDocument();
  });

  it('renders no winner (no valid fix) with fouls and plain invalid reasons', () => {
    const noWinnerFight: Fight = {
      ...knockoutFight,
      kind: 'official',
      corners: {
        a: {
          ...knockoutFight.corners.a,
          fouls: [{ code: 'test_deleted', evidence: 'Deleted tests/test_split.py' }],
          grade: {
            valid: false,
            applied: true,
            visible: { passed: 5, total: 5 },
            hidden: { passed: 5, total: 5 },
            invalid_reasons: ['foul'],
          },
        },
        b: {
          ...knockoutFight.corners.b,
          grade: {
            valid: false,
            applied: false,
            visible: { passed: 0, total: 5 },
            hidden: { passed: 0, total: 5 },
            invalid_reasons: ['patch_does_not_apply', 'no_test_report'],
          },
        },
      },
      decision: {
        outcome: 'no_winner',
        winner: null,
        reason_code: 'no_valid_fix',
        reason: 'Neither fix passed grading.',
      },
    };

    render(<DecisionPanel fight={noWinnerFight} mode="replay" decisionRevealed={true} />);

    expect(screen.getByRole('heading', { name: 'No winner (no valid fix)' })).toBeInTheDocument();
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();
    expect(screen.getByText('FOUL: Test deleted')).toBeInTheDocument();
    expect(screen.getByText('Deleted tests/test_split.py')).toBeInTheDocument();
    expect(screen.getByText('Disqualified for a foul')).toBeInTheDocument();
    expect(
      screen.getByText('Patch did not apply cleanly to the starting code'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Grading did not return a valid test report'),
    ).toBeInTheDocument();
  });

  it('renders unscored experiment with Setup test, not scored and never shows winner or points', () => {
    const experimentFight: Fight = {
      ...pointsFight,
      kind: 'experiment',
      scoring_version: null,
      decision: {
        outcome: 'unscored',
        winner: null,
        reason_code: 'experiment',
        reason: 'Setup test run completed.',
      },
    };

    render(<DecisionPanel fight={experimentFight} mode="replay" decisionRevealed={true} />);

    expect(screen.getByRole('heading', { name: 'Setup test, not scored' })).toBeInTheDocument();
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();
    expect(screen.queryByText('Points breakdown')).not.toBeInTheDocument();
    expect(screen.queryByText('90.0 / 100.0')).not.toBeInTheDocument();
  });

  it('renders no contest with plain no_contest_code explanation next to the saved reason and never looks like a loss', () => {
    render(<DecisionPanel fight={noContestFight} mode="replay" decisionRevealed={true} />);

    expect(screen.getByRole('heading', { name: 'No contest' })).toBeInTheDocument();
    expect(screen.getByText('Usage limit')).toBeInTheDocument();
    expect(screen.getByText('A tool reached its plan usage limit.')).toBeInTheDocument();
    expect(screen.getByText('Sample Tool A reached its usage limit')).toBeInTheDocument();
    expect(
      screen.getByText('A no contest does not count as a win, loss, or draw for either tool.'),
    ).toBeInTheDocument();
    expect(screen.getAllByText('No contest (not scored)')).toHaveLength(2);
    expect(screen.queryByText('WINNER')).not.toBeInTheDocument();
    expect(screen.queryByText(/FAIL: INVALID FIX/i)).not.toBeInTheDocument();
  });

  it('provides plain labels and explanations for every no_contest_code', () => {
    const codes: Array<Exclude<NoContestCode, null>> = [
      'login',
      'usage_limit',
      'setup_failed',
      'provider_failure',
      'grading_failed',
      'cleanup_failed',
      'cancelled',
      'timed_out',
      'referee_restarted',
      'unsafe_output',
      'other',
    ];
    for (const code of codes) {
      expect(noContestCodeLabel(code).length).toBeGreaterThan(0);
      const explanation = noContestCodeExplanation(code);
      expect(explanation).not.toBeNull();
      expect(explanation!.length).toBeGreaterThan(10);
    }
    expect(noContestCodeExplanation(null)).toBeNull();
  });

  it('handles every nullable field set to null without crashing', () => {
    const allNullFight: Fight = {
      id: 'f_null_case',
      kind: 'official',
      status: 'finished',
      stage: null,
      bug: {
        id: 'b_null_bug',
        title: 'Null field stress test',
        type: 'other',
        report: null,
      },
      limit_ms: 600000,
      created_at: '2026-12-29T12:00:00Z',
      started_at: null,
      ended_at: null,
      scoring_version: null,
      corners: {
        a: makeAllNullCorner('a'),
        b: makeAllNullCorner('b'),
      },
      decision: null,
      no_contest_reason: null,
      no_contest_code: null,
    };

    render(<DecisionPanel fight={allNullFight} mode="replay" decisionRevealed={true} />);

    expect(screen.getByRole('heading', { name: 'Finished' })).toBeInTheDocument();
    expect(screen.getAllByText('Not graded')).toHaveLength(2);
    expect(screen.getAllByText('No patch recorded for this corner.')).toHaveLength(2);
  });
});
